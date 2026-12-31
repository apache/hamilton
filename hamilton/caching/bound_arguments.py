# Licensed to the Apache Software Foundation (ASF) under one
# or more contributor license agreements.  See the NOTICE file
# distributed with this work for additional information
# regarding copyright ownership.  The ASF licenses this file
# to you under the Apache License, Version 2.0 (the
# "License"); you may not use this file except in compliance
# with the License.  You may obtain a copy of the License at
#
#   http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing,
# software distributed under the License is distributed on an
# "AS IS" BASIS, WITHOUT WARRANTIES OR CONDITIONS OF ANY
# KIND, either express or implied.  See the License for the
# specific language governing permissions and limitations
# under the License.

"""Version the arguments that decorators and materializers fixed for a node."""

import copyreg
import inspect
import sys
from collections.abc import Mapping, Sequence, Set
from typing import Any

import hamilton.node
from hamilton import graph_types
from hamilton.caching import fingerprinting

_PRIMITIVES = (type(None), bool, int, float, complex, str, bytes)

# `hash_value` ignores the order of a mapping, the type of a container and most objects with slots
_IMPRECISE_HASHES = {
    fingerprinting.hash_value.dispatch(type_) for type_ in (object, Sequence, Mapping, Set)
}


def _name(obj: Any) -> str:
    return f"{getattr(obj, '__module__', None)}.{getattr(obj, '__qualname__', None)}"


def _is_from_standard_library(obj: Any) -> bool:
    return (getattr(obj, "__module__", None) or "").partition(".")[0] in sys.stdlib_module_names


class BoundArgumentsVersioner:
    """Versions ``Node.bound_arguments`` during a single run.

    The arguments can't change within a run, so each node is versioned only once, also if it's
    executed for every item of a ``Parallelizable``. Don't use an instance for several runs,
    because tools such as IPython's autoreload change classes in place.
    """

    def __init__(self) -> None:
        self._node_versions: dict[str, str] = {}
        self._class_versions: dict[type, str] = {}

    def version(self, node: hamilton.node.Node) -> str:
        """Version the bound arguments of a node.

        :param node: A node with ``bound_arguments``.
        :return: The version, which is the same in every process.
        """
        if node.name not in self._node_versions:
            self._node_versions[node.name] = fingerprinting.hash_value(
                [self.version_argument(argument) for argument in node.bound_arguments]
            )
        return self._node_versions[node.name]

    def version_argument(self, argument: Any) -> str:
        """Version a single argument by its structure.

        - Functions and classes count with their source code, classes also with that of their bases.
        - Mappings keep their order, because a function can depend on it. Sets have none.
        - Other objects are taken apart like ``pickle`` does. Their pickle itself isn't used,
          because the order of a set in it is different in each process.

        Only the type counts for a part that can't be taken apart, such as a connection. With a
        random version, as for unhashable results, the node would run every time.

        :param argument: The argument.
        :return: The version.
        """
        try:
            return self._describe(argument, {})
        except Exception:  # e.g. nested too deeply
            return _name(type(argument))

    def _describe(self, obj: Any, seen: dict[int, tuple[Any, str]]) -> str:
        """Describe an object. ``seen`` also keeps the objects alive, so that no id is reused."""
        if type(obj) in _PRIMITIVES:
            return f"{type(obj).__name__}:{obj!r}"
        if id(obj) not in seen:
            seen[id(obj)] = (obj, "<cycle>")
            seen[id(obj)] = (obj, f"{_name(type(obj))}:{self._describe_parts(obj, seen)}")
        return seen[id(obj)][1]

    def _describe_parts(self, obj: Any, seen: dict[int, tuple[Any, str]]) -> str:
        if inspect.isclass(obj):
            return self._version_class(obj)
        if inspect.isfunction(obj):
            return self._version_function(obj)
        if inspect.ismethod(obj):
            return self._combine([obj.__func__, obj.__self__], seen)
        if type(obj) in (list, tuple):
            return self._combine(obj, seen)
        if type(obj) is dict:
            return self._combine((part for item in obj.items() for part in item), seen)
        if type(obj) in (set, frozenset):
            return fingerprinting.hash_value(sorted(self._describe(part, seen) for part in obj))

        if fingerprinting.hash_value.dispatch(type(obj)) not in _IMPRECISE_HASHES:
            try:
                version = fingerprinting.hash_value(obj)
            except Exception:  # each library has its own errors
                version = fingerprinting.UNHASHABLE
            if version != fingerprinting.UNHASHABLE:
                return version

        try:
            reduce = copyreg.dispatch_table.get(type(obj))
            reduced = reduce(obj) if reduce else obj.__reduce_ex__(4)
        except Exception:  # each library has its own errors for what it can't pickle
            return fingerprinting.UNHASHABLE
        if isinstance(reduced, str):  # the name of a global object
            return reduced
        function, args, state, items, pairs = (*reduced, None, None, None)[:5]
        return self._combine(
            [
                # the type is already in the description
                *(part for part in (function, *args) if part is not type(obj)),
                state,
                None if items is None else list(items),
                None if pairs is None else [part for pair in pairs for part in pair],
            ],
            seen,
        )

    def _combine(self, parts: Any, seen: dict[int, tuple[Any, str]]) -> str:
        # each part ends with a hash or a quoted value, so a comma can't be ambiguous
        return fingerprinting.hash_value(",".join(self._describe(part, seen) for part in parts))

    @staticmethod
    def _version_function(function: Any) -> str:
        if _is_from_standard_library(function):
            return _name(function)
        try:
            return graph_types.hash_function_source(function)
        except (OSError, TypeError):  # without a source file
            return _name(function)

    def _version_class(self, cls: type) -> str:
        """Version a class, e.g. a data loader, by its own source code and that of its bases."""
        if cls not in self._class_versions:
            versions = []
            for base in inspect.getmro(cls):
                source = None
                if not _is_from_standard_library(base):
                    try:
                        source = graph_types.hash_source_code(base)
                    except (OSError, TypeError):  # without a source file
                        pass
                versions.append([_name(base), source])
            self._class_versions[cls] = fingerprinting.hash_value(versions)
        return self._class_versions[cls]
