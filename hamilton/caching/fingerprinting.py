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

"""
This module contains hashing functions for Python objects. It uses
functools.singledispatch to allow specialized implementations based on type.
Singledispatch automatically applies the most specific implementation

This module houses implementations for the Python standard library. Supporting
all types is considerable endeavor, so we'll add support as types are requested
by users.

Otherwise, 3rd party types can be supported via the `h_databackends` module.
This registers abstract types that can be checked without having to import the
3rd party library. For instance, there are implementations for pandas.DataFrame
and polars.DataFrame despite these libraries not being imported here.

IMPORTANT all container types that make a recursive call to `hash_value` or a specific
implementation should pass the `depth` parameter to prevent `RecursionError`.
"""

from __future__ import annotations

import array
import base64
import datetime
import functools
import logging
import re
import sys
from collections.abc import Mapping, Sequence, Set
from enum import Enum
from typing import TYPE_CHECKING

from hamilton.experimental import h_databackends

# NoneType is introduced in Python 3.10
try:
    from types import NoneType
except ImportError:
    NoneType = type(None)

if TYPE_CHECKING:
    from collections.abc import Buffer, Callable
    from typing import Protocol

    class Hash(Protocol):
        def digest(self) -> bytes: ...


hash_func: Callable[[str | Buffer], Hash]
try:
    # xxh3_128 produces a 16-byte digest (24 base64url chars, the same width as the
    # md5 it replaces) while running substantially faster on buffer-bound paths.
    # TODO(2.0): revisit once/if a dependency-free `apache-hamilton-core` package
    # exists, so this optional performance dependency lands in the right tier.
    import xxhash

    hash_func = xxhash.xxh3_128
except (ModuleNotFoundError, AttributeError):
    # ModuleNotFoundError covers xxhash not being installed; AttributeError
    # covers an xxhash older than 0.8.0 (which added xxh3_128).
    # usedforsecurity=False avoids a ValueError on FIPS-mode Python; it
    # doesn't change the digest.
    import hashlib

    hash_func = functools.partial(hashlib.md5, usedforsecurity=False)

logger = logging.getLogger("hamilton.caching")


MAX_DEPTH = 6
UNHASHABLE = "<unhashable>"
NONE_HASH = "<none>"


def set_max_depth(depth: int) -> None:
    """Set the maximum recursion depth for fingerprinting non-supported types.

    :param depth: The maximum depth for fingerprinting.
    """
    global MAX_DEPTH
    MAX_DEPTH = depth


def _compact_hash(digest: bytes) -> str:
    """Compact the hash to a string that's safe to pass around.

    NOTE this is particularly relevant for the Hamilton UI and
    passing hashes/fingerprints through web services.
    """
    return base64.urlsafe_b64encode(digest).decode()


def _hash_bytes(data: bytes) -> str:
    """Hash raw bytes and compact-encode the digest.

    All hashing in this module routes through this single helper so the
    underlying hashing algorithm can be changed in exactly one place.

    Uses the non-cryptographic xxh3_128 algorithm when the optional
    ``xxhash`` package is installed (see the ``performance`` extra),
    falling back to hashlib's md5 otherwise. Both produce a 16-byte digest
    (24 base64url chars), so digest width is unaffected either way, but the
    two algorithms don't produce the same bytes for the same input:
    fingerprints are stable within an environment, not across installs with
    a different backend.
    """
    return _compact_hash(hash_func(data).digest())


@functools.singledispatch
def hash_value(obj, *args, depth=0, **kwargs) -> str:
    """Fingerprinting strategy that computes a hash of the
    full Python object.

    The default case hashes the `__dict__` attribute of the
    object (recursive).
    """
    if depth > MAX_DEPTH:
        return UNHASHABLE

    # __dict__ attribute contains the instance attributes of the object.
    # this is typically sufficient to define the object and its behavior, so it's a good target
    # for a hash in the default case.
    # Objects that return an empty dict should be skipped (very odd behavior, happens with pandas type)
    if getattr(obj, "__dict__", {}) != {}:
        return hash_value(obj.__dict__, depth=depth + 1)

    # check if the object comes from a module part of the standard library
    # if it's the case, hash it's __repr__(), which is a string representation of the object
    # __repr__() from the standard library should be well-formed and offer a reliable basis
    # for fingerprinting.
    # for example, this will catch: pathlib.Path, enum.Enum, argparse.Namespace
    elif getattr(obj, "__module__", False):
        if obj.__module__.partition(".")[0] in sys.builtin_module_names:
            return hash_repr(obj, depth=depth)

    # cover the datetime module, which doesn't have a __module__ attribute
    elif type(obj) in vars(datetime).values():
        return hash_repr(obj, depth=depth)

    return UNHASHABLE


@hash_value.register(NoneType)
def hash_none(obj, *args, **kwargs) -> str:
    """Hash for None is <none>

    Primitive type returns a hash and doesn't have to handle depth.
    """
    return NONE_HASH


def hash_repr(obj, *args, **kwargs) -> str:
    """Use the built-in repr() to get a string representation of the object
    and hash it.

    While `.__repr__()` might not be implemented for all classes, the function
    `repr()` will handle it, along with exceptions, to always return a value.

    A representation such as ``<_io.StringIO object at 0x7f00>`` only has the memory address,
    which the next object can get as well. Such an object is unhashable.

    Primitive type returns a hash and doesn't have to handle depth.
    """
    representation = repr(obj)
    if re.search(r" at 0x[0-9a-fA-F]+", representation):
        return UNHASHABLE
    return hash_primitive(representation)


# we need to use explicit multiple registration because older Python
# versions don't support type annotations with Union types
@hash_value.register(str)
@hash_value.register(int)
@hash_value.register(float)
@hash_value.register(bool)
def hash_primitive(obj, *args, **kwargs) -> str:
    """Convert the primitive to a string and hash it.

    The hash is prefixed with the type name so that values sharing the same
    string form but differing in type (e.g. ``1`` vs ``"1"`` vs ``1.0``) do
    not collide.

    Primitive type returns a hash and doesn't have to handle depth.
    """
    return _hash_bytes(f"{type(obj).__name__}:{obj}".encode())


@hash_value.register(Enum)
def hash_enum(obj, *args, depth: int = 0, **kwargs) -> str:
    """Hash the class, the name, the value and any other attribute or slot of an enum member.

    The base case can't do this because `__objclass__` holds the class itself, which is
    unhashable. `_sort_order_` is only the position of the member, and `_inverted_` appears
    on a flag once ``~`` was used on it.

    Members that are also an int or a str, such as ``IntEnum``, use :func:`hash_primitive`.
    """
    if depth > MAX_DEPTH:
        return UNHASHABLE

    # the state is a tuple of `__dict__` and the slots if the class or a mixin has `__slots__`
    state = object.__getstate__(obj)
    parts = state if isinstance(state, tuple) else (state,)
    skipped = ("__objclass__", "_sort_order_", "_inverted_")
    attributes = {k: v for part in parts if part for k, v in part.items() if k not in skipped}
    hashed_attributes = hash_value(attributes, depth=depth + 1)
    # See hash_sequence: an unhashable part must not fold into a structural hash.
    if hashed_attributes == UNHASHABLE:
        return UNHASHABLE
    cls = type(obj)
    return _hash_bytes(f"{cls.__module__}.{cls.__qualname__}:{hashed_attributes}".encode())


@hash_value.register(bytes)
def hash_bytes(obj, *args, **kwargs) -> str:
    """Hash a bytes object.

    The hash is prefixed with a ``bytes`` type tag so that ``b"1"`` and the
    string ``"1"`` (handled by :func:`hash_primitive`) do not collide.

    Primitive type returns a hash and doesn't have to handle depth.
    """
    return _hash_bytes(b"bytes:" + obj)


@hash_value.register(Sequence)
def hash_sequence(obj, *args, depth: int = 0, **kwargs) -> str:
    """Hash each object of the sequence.

    Orders matters for the hash since orders matters in a sequence.
    """
    hashed_elems = [hash_value(elem, depth=depth + 1) for elem in obj]
    # An UNHASHABLE element must not fold into a structural hash: two sequences
    # differing only in the part that couldn't be hashed would then produce the
    # same, normal-looking fingerprint.
    if UNHASHABLE in hashed_elems:
        return UNHASHABLE
    buffer = b"".join(elem.encode() for elem in hashed_elems)
    return _hash_bytes(buffer)


def hash_unordered_mapping(obj, *args, depth: int = 0, **kwargs) -> str:
    """

    When hashing an unordered mapping, the two following dict have the same hash.

    .. code-block:: python

        foo = {"key": 3, "key2": 13}
        bar = {"key2": 13, "key": 3}

        hash_mapping(foo) == hash_mapping(bar)
    """

    hashed_mapping: dict[str, str] = {}
    for key, value in obj.items():
        key_hash = hash_value(key, depth=depth + 1)
        value_hash = hash_value(value, depth=depth + 1)
        # See hash_sequence: an unhashable key or value must not be folded into
        # this mapping's structural hash, or the result silently collides with
        # any other mapping that hits the same unhashable entry.
        if key_hash == UNHASHABLE or value_hash == UNHASHABLE:
            return UNHASHABLE
        hashed_mapping[key_hash] = value_hash

    buffer = b"".join(
        key.encode() + value.encode() for key, value in sorted(hashed_mapping.items())
    )
    return _hash_bytes(buffer)


@hash_value.register(Mapping)
def hash_mapping(obj, *, ignore_order: bool = True, depth: int = 0, **kwargs) -> str:
    """Hash each key then its value.

    The mapping is always sorted first because order shouldn't matter
    in a mapping.

    NOTE Since Python 3.7, dictionary store insertion order. However, this
    function assumes that they key order doesn't matter to uniquely identify
    the dictionary.

    .. code-block:: python

        foo = {"key": 3, "key2": 13}
        bar = {"key2": 13, "key": 3}

        hash_mapping(foo) == hash_mapping(bar)

    """
    if ignore_order:
        # use the same depth because we're simply dispatching to another implementation
        return hash_unordered_mapping(obj, depth=depth)

    parts = []
    for key, value in obj.items():
        key_hash = hash_value(key, depth=depth + 1)
        value_hash = hash_value(value, depth=depth + 1)
        if key_hash == UNHASHABLE or value_hash == UNHASHABLE:
            return UNHASHABLE
        parts.append(key_hash.encode() + value_hash.encode())
    return _hash_bytes(b"".join(parts))


@hash_value.register(Set)
def hash_set(obj, *args, depth: int = 0, **kwargs) -> str:
    """Hash each element of the set, then sort hashes, and
    create a hash of hashes.

    For the same objects in the set, the hashes will be the
    same.
    """
    hashed_elems = [hash_value(elem, depth=depth + 1) for elem in obj]
    if UNHASHABLE in hashed_elems:
        return UNHASHABLE
    sorted_hashes = sorted(hashed_elems)
    buffer = b"".join(hash.encode() for hash in sorted_hashes)
    return _hash_bytes(buffer)


def _describe_pandas_values(values) -> str:
    """Describe the dtype of a pandas Series or Index.

    Neither ``str(dtype)`` nor the row hashes include the categories, their order, or
    whether an object column holds dates, numbers or strings.
    """
    import pandas as pd

    dtype = values.dtype
    if isinstance(dtype, pd.CategoricalDtype):
        return f"{dtype}:{dtype.ordered}:{hash_pandas_obj(dtype.categories)}"
    if dtype == object:
        return f"{dtype}:{pd.api.types.infer_dtype(values)}"
    return str(dtype)


def _describe_pandas_index(index) -> str:
    """Describe the names, dtypes (including a time zone) and frequency of an index."""
    levels = [_describe_pandas_values(level) for level in getattr(index, "levels", [index])]
    return f"{list(index.names)}:{levels}:{getattr(index, 'freq', None)}"


@hash_value.register(h_databackends.AbstractPandasDataFrame)
@hash_value.register(h_databackends.AbstractPandasColumn)
def hash_pandas_obj(obj, *args, depth: int = 0, **kwargs) -> str:
    """Hash a pandas DataFrame, Series, or Index via vectorized row hashing.

    ``pandas.util.hash_pandas_object`` computes a uint64 hash per row in a
    single vectorized pass; we hash that buffer in one shot rather than
    iterating over rows in Python. The names and dtypes of the columns and of
    the index (the schema) are folded in so that frames carrying identical cell
    values under different schemas do not collide. So are the ``attrs``, and an
    object with ``attrs`` that can't be hashed has no fingerprint.

    The hash is order-sensitive: reordering rows changes the per-row hash
    buffer and therefore the fingerprint.
    """
    from pandas.util import hash_pandas_object

    try:
        row_hashes = hash_pandas_object(obj).values.tobytes()
    except TypeError:
        # object cells such as list, dict, set or ndarray can't be hashed by pandas
        return UNHASHABLE
    if hasattr(obj, "columns"):
        dtypes = [_describe_pandas_values(column) for _, column in obj.items()]
        schema = f"{list(obj.columns)}:{dtypes}:{_describe_pandas_index(obj.columns)}"
    else:
        schema = f"{getattr(obj, 'name', None)}:{_describe_pandas_values(obj)}"
    # an Index has no index of its own and no attrs
    schema += f":{_describe_pandas_index(getattr(obj, 'index', obj))}"
    if attrs := getattr(obj, "attrs", None):
        hashed_attrs = hash_value(attrs, depth=depth + 1)
        if hashed_attrs == UNHASHABLE:
            return UNHASHABLE
        schema += f":{hashed_attrs}"
    return _hash_bytes(schema.encode() + row_hashes)


@hash_value.register(h_databackends.AbstractPolarsDataFrame)
def hash_polars_dataframe(obj, *args, depth: int = 0, **kwargs) -> str:
    """Hash a polars DataFrame via vectorized row hashing.

    ``DataFrame.hash_rows`` computes a per-row hash in a single vectorized
    pass; we hash that buffer (``to_numpy().tobytes()``) in one shot rather
    than iterating element-by-element in Python. Column names and dtypes
    (the schema) are folded in so frames carrying identical cell values under
    different schemas do not collide.
    """
    schema_str = ",".join(f"{name}:{dtype}" for name, dtype in obj.schema.items())
    schema_hash = hash_bytes(schema_str.encode())
    row_hash = hash_bytes(obj.hash_rows().to_numpy().tobytes())
    return _hash_bytes(schema_hash.encode() + row_hash.encode())


@hash_value.register(h_databackends.AbstractPolarsColumn)
def hash_polars_column(obj, *args, depth: int = 0, **kwargs) -> str:
    """Promote the single Series to a dataframe and hash it"""
    # use the same depth because we're simply dispatching to another implementation
    return hash_polars_dataframe(obj.to_frame(), depth=depth)


# one byte per type, so that cells such as 1, "1" and 1.0 stay different
_PRIMITIVE_CODES = {str: 0, int: 1, float: 2, bool: 3, NoneType: 4}
_BLOCK_CELLS = 1024
# blocks with more characters are hashed cell by cell, to not copy long texts
_BLOCK_MAX_CHARS = 256 * _BLOCK_CELLS


def _hash_cell_block(cells: list, depth: int) -> str:
    """Hash a block of cells, with a single hash call if all are short primitives.

    The lengths mark where each cell ends, so ``["ab", "c"]`` and ``["a", "bc"]`` differ.
    """
    if _PRIMITIVE_CODES.keys() >= set(map(type, cells)):
        texts = list(map(str, cells))
        lengths = array.array("Q", map(len, texts))
        if sum(lengths) <= _BLOCK_MAX_CHARS:
            types = bytes(map(_PRIMITIVE_CODES.__getitem__, map(type, cells)))
            return _hash_bytes(types + lengths.tobytes() + "".join(texts).encode())
    block_hash = hash_sequence(cells, depth=depth)
    if block_hash == UNHASHABLE:
        return UNHASHABLE
    # hash_sequence gives [1] and (1,) the same hash, but a node can tell the cells apart
    types = ",".join(type(cell).__qualname__ for cell in cells)
    return _hash_bytes(f"{types}:{block_hash}".encode())


@hash_value.register(h_databackends.AbstractNumpyArray)
def hash_numpy_array(obj, *args, depth: int = 0, **kwargs) -> str:
    """Hash a numpy array including shape and dtype metadata.

    Without metadata, arrays with the same raw bytes but different shapes
    or dtypes (e.g., shape=(6,) vs shape=(2,3), or float32 vs int32 with
    identical bit patterns) would produce identical hashes.
    """
    metadata = f"{obj.shape}:{obj.dtype}".encode()
    if obj.dtype.hasobject:
        # a cell can be the array itself
        if depth > MAX_DEPTH:
            return UNHASHABLE
        # the buffer holds references to the cells instead of their values
        cells = obj.ravel()
        block_hashes = []
        for start in range(0, cells.size, _BLOCK_CELLS):
            block = cells[start : start + _BLOCK_CELLS].tolist()
            block_hash = _hash_cell_block(block, depth=depth)
            if block_hash == UNHASHABLE:
                return UNHASHABLE
            block_hashes.append(block_hash)
        return hash_bytes(metadata + "".join(block_hashes).encode())
    return hash_bytes(metadata + obj.tobytes(), depth=depth)
