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

"""Arguments that a decorator or materializer fixed for a node are part of its cache key."""

import collections
import copy
import functools
import importlib.util
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from hamilton import ad_hoc_utils, driver
from hamilton.caching.bound_arguments import BoundArgumentsVersioner
from hamilton.data_quality.base import DataValidationError, DataValidator, ValidationResult
from hamilton.execution import executors
from hamilton.function_modifiers import (
    check_output,
    check_output_custom,
    does,
    extract_fields,
    group,
    inject,
    parameterize,
    pipe_input,
    pipe_output,
    source,
    step,
    subdag,
    value,
)
from hamilton.function_modifiers.adapters import LoadFromDecorator, SaveToDecorator
from hamilton.htypes import Collect, Parallelizable
from hamilton.io.materialization import from_, to
from hamilton.lifecycle import ResultBuilder

from .test_integration import check_execution


def _scale(base: int, rate: int) -> int:
    return base * rate


def _with_parameterize(rate):
    @parameterize(price={"rate": value(rate)})
    def fn(rate: int) -> int:
        return 100 * rate

    return fn


def _with_group(rate):
    @parameterize(price={"rates": group(value(rate), value(0))})
    def fn(rates: list[int]) -> int:
        return 100 * sum(rates)

    return fn


def _with_inject(rate):
    @inject(rate=value(rate))
    def price(rate: int) -> int:
        return 100 * rate

    return price


def _with_subdag(rate):
    def scaled(rate: int) -> int:
        return 100 * rate

    @subdag(scaled, inputs={"rate": value(rate)})
    def price(scaled: int) -> int:
        return scaled

    return price


def _with_pipe_input(rate):
    @pipe_input(step(_scale, rate=value(rate)))
    def price(base: int) -> int:
        return base

    return price


def _with_pipe_output(rate):
    @pipe_output(step(_scale, rate=value(rate)))
    def price(base: int) -> int:
        return base

    return price


def _with_edited_step(rate):
    if rate == 2:

        def scaled(base: int) -> int:
            return base * 2

    else:

        def scaled(base: int) -> int:
            return base * 5

    @pipe_input(step(scaled))
    def price(base: int) -> int:
        return base

    return price


def _with_does(rate):
    if rate == 2:

        def scaled(base: int) -> int:
            return base * 2

    else:

        def scaled(base: int) -> int:
            return base * 5

    @does(scaled)
    def price(base: int) -> int:
        pass

    return price


def _with_fill_with(rate):
    @extract_fields({"price": int}, fill_with=100 * rate)
    def fn() -> dict:
        return {}

    return fn


def _with_check_output(rate):
    @check_output(data_type=int, importance="fail")
    @parameterize(price={"rate": value(rate)})
    def fn(rate: int) -> int:
        return 100 * rate

    return fn


@pytest.mark.parametrize(
    "create_fn",
    [
        _with_parameterize,
        _with_group,
        _with_inject,
        _with_subdag,
        _with_pipe_input,
        _with_pipe_output,
        _with_edited_step,
        _with_does,
        _with_fill_with,
        _with_check_output,
    ],
)
def test_changed_decorator_argument_do_recompute(create_fn, tmp_path):
    """The value isn't in the source code of the function, so it doesn't change the code version."""

    def execute(rate):
        module = ad_hoc_utils.create_temporary_module(create_fn(rate))
        dr = driver.Builder().with_modules(module).with_cache(path=tmp_path).build()
        return dr.execute(["price"], inputs={"base": 100})["price"], dr.cache

    assert execute(2)[0] == 200
    price, cache = execute(2)
    assert price == 200
    check_execution(cache=cache, did_not=["price"])
    assert execute(5)[0] == 500


class _Settings:
    def __init__(self, path):
        self.path = path
        self.levels = np.arange(2000)


class _OtherSettings(_Settings):
    pass


class _Connection:
    """Can neither be hashed nor pickled."""

    __slots__ = ()

    def __reduce__(self):
        raise TypeError("a connection stays in its process")


@pytest.mark.parametrize(
    ("first", "second"),
    [
        (Path("first"), Path("second")),
        (int, float),
        (_scale, _with_inject),
        ([_scale, np.arange(2000)], [_scale, np.arange(2000)[::-1]]),
        (_Settings(Path("first")), _Settings(Path("second"))),
        (_Settings(Path("first")), _OtherSettings(Path("first"))),
        (_Connection(), None),
    ],
    ids=["path", "class", "function", "array and function", "object", "type", "connection"],
)
def test_unhashable_decorator_argument(first, second, tmp_path):
    def execute(argument):
        @parameterize(text={"argument": value(argument)})
        def fn(argument: object) -> str:
            return "text"

        module = ad_hoc_utils.create_temporary_module(fn)
        dr = driver.Builder().with_modules(module).with_cache(path=tmp_path).build()
        dr.execute(["text"])
        return dr.cache

    check_execution(cache=execute(first), did=["text"])
    check_execution(cache=execute(first), did_not=["text"])
    check_execution(cache=execute(second), did=["text"])


def test_swapped_sources_do_recompute(tmp_path):
    def create_fn(left, right):
        @parameterize(difference={"left": source(left), "right": source(right)})
        def fn(left: int, right: int) -> int:
            return left - right

        return fn

    for sources, expected in [(("a", "b"), 2), (("b", "a"), -2)]:
        module = ad_hoc_utils.create_temporary_module(create_fn(*sources))
        dr = driver.Builder().with_modules(module).with_cache(path=tmp_path).build()
        assert dr.execute(["difference"], inputs={"a": 5, "b": 3}) == {"difference": expected}


@pytest.mark.parametrize(
    "first_check",
    [{"range": (0, 10), "importance": "fail"}, {"range": (0, 5), "importance": "warn"}],
    ids=["range", "importance"],
)
def test_changed_check_do_validate(first_check, tmp_path):
    def execute(check):
        @check_output(**check)
        def size() -> int:
            return 7

        module = ad_hoc_utils.create_temporary_module(size)
        dr = driver.Builder().with_modules(module).with_cache(path=tmp_path).build()
        return dr.execute(["size"])

    assert execute(first_check) == {"size": 7}
    with pytest.raises(DataValidationError):
        execute({"range": (0, 5), "importance": "fail"})


def test_changed_loader_path_do_recompute(tmp_path):
    def size(raw: dict) -> int:
        return raw["size"]

    module = ad_hoc_utils.create_temporary_module(size)
    for expected in (1, 2):
        path = tmp_path / f"{expected}.json"
        path.write_text(f'{{"size": {expected}}}')
        dr = (
            driver.Builder()
            .with_modules(module)
            .with_materializers(from_.json(target="raw", path=str(path)))
            .with_cache(path=tmp_path / "cache")
            .build()
        )
        assert dr.execute(["size"]) == {"size": expected}


def test_changed_saver_path_do_save(tmp_path):
    def data() -> dict:
        return {"size": 1}

    module = ad_hoc_utils.create_temporary_module(data)
    for path in (tmp_path / "1.json", tmp_path / "2.json"):
        dr = (
            driver.Builder()
            .with_modules(module)
            .with_materializers(to.json(id="saved", dependencies=["data"], path=str(path)))
            .with_cache(path=tmp_path / "cache")
            .build()
        )
        dr.execute(["saved"])
        assert path.exists()


ADAPTERS = """
import dataclasses

from hamilton.data_quality.base import DataValidator, ValidationResult
from hamilton.io.data_adapters import DataLoader, DataSaver


class Adapter:
    @classmethod
    def name(cls):
        return "adapter"

    @classmethod
    def applicable_types(cls):
        return [int]


@dataclasses.dataclass
class Loader(Adapter, DataLoader):
    def load_data(self, type_):
        return RATE, {}


class InheritedLoader(Loader):
    pass


@dataclasses.dataclass
class Saver(Adapter, DataSaver):
    path: str

    def save_data(self, data):
        with open(self.path, "w") as file:
            file.write(str(data * RATE))
        return {}


class AtMost(DataValidator):
    def applies_to(self, datatype):
        return datatype is int

    def description(self):
        return "at most RATE"

    @classmethod
    def name(cls):
        return "at_most"

    def validate(self, dataset):
        return ValidationResult(passes=dataset <= RATE, message="", diagnostics={})
"""


@pytest.fixture
def import_adapters(tmp_path, monkeypatch):
    """Imports the adapters with another number in their code, as a new process would."""

    def import_(rate):
        path = tmp_path / str(rate) / "adapters.py"
        path.parent.mkdir(exist_ok=True)
        path.write_text(ADAPTERS.replace("RATE", str(rate)))
        spec = importlib.util.spec_from_file_location("adapters", path)
        module = importlib.util.module_from_spec(spec)
        monkeypatch.setitem(sys.modules, "adapters", module)
        spec.loader.exec_module(module)
        return module

    return import_


def _execute_cached(fn, final_var, tmp_path):
    module = ad_hoc_utils.create_temporary_module(fn)
    dr = driver.Builder().with_modules(module).with_cache(path=tmp_path / "cache").build()
    return dr.execute([final_var])[final_var], dr.cache


@pytest.mark.parametrize("name", ["Loader", "InheritedLoader"])
def test_edited_loader_do_recompute(name, import_adapters, tmp_path):
    def execute(rate):
        @LoadFromDecorator([getattr(import_adapters(rate), name)])
        def price(raw: int) -> int:
            return 100 * raw

        return _execute_cached(price, "price", tmp_path)

    assert execute(2)[0] == 200
    price, cache = execute(2)
    assert price == 200
    check_execution(cache=cache, did_not=["price"])
    assert execute(5)[0] == 500


def test_edited_saver_do_save(import_adapters, tmp_path):
    saved = tmp_path / "saved.txt"

    for rate in (2, 5):

        @SaveToDecorator(
            [import_adapters(rate).Saver], output_name_="saved", path=value(str(saved))
        )
        def price() -> int:
            return 100

        _execute_cached(price, "saved", tmp_path)
        assert saved.read_text() == str(100 * rate)


def test_edited_check_do_validate(import_adapters, tmp_path):
    def execute(rate):
        @check_output_custom(import_adapters(rate).AtMost(importance="fail"))
        def size() -> int:
            return 7

        return _execute_cached(size, "size", tmp_path)[0]

    assert execute(10) == 7
    with pytest.raises(DataValidationError):
        execute(5)


def _first(rates):
    return next(iter(rates.values()))


@pytest.mark.parametrize(
    "bind",
    [
        lambda rates: value(rates),
        lambda rates: value({"nested": rates}),
        lambda rates: group(**{name: value(rate) for name, rate in rates.items()}),
    ],
    ids=["value", "nested", "group"],
)
def test_reordered_mapping_do_recompute(bind, tmp_path):
    def execute(rates):
        @parameterize(price={"rates": bind(rates)})
        def fn(rates: dict[str, Any]) -> int:
            return 100 * _first(rates.get("nested", rates))

        return _execute_cached(fn, "price", tmp_path)[0]

    assert execute({"a": 2, "b": 5}) == 200
    assert execute({"b": 5, "a": 2}) == 500


class _ScaledResult(ResultBuilder):
    def __init__(self, rate):
        self.rate = rate

    def build_result(self, **outputs):
        return {name: self.rate * output for name, output in outputs.items()}

    def output_type(self):
        return dict


def test_changed_result_builder_do_save(tmp_path):
    def price() -> int:
        return 100

    saved = tmp_path / "saved.json"
    for rate in (2, 5):
        dr = (
            driver.Builder()
            .with_modules(
                ad_hoc_utils.create_temporary_module(price, module_name=f"builder_{rate}")
            )
            .with_materializers(
                to.json(
                    id="saved",
                    dependencies=["price"],
                    path=str(saved),
                    combine=_ScaledResult(rate),
                )
            )
            .with_cache(path=tmp_path / "cache")
            .build()
        )
        dr.execute(["saved"])
        assert json.loads(saved.read_text()) == {"price": 100 * rate}


class _AtMostWithSlots(DataValidator):
    __slots__ = ("limit",)

    def __init__(self, limit):
        super().__init__(importance="fail")
        self.limit = limit

    def applies_to(self, datatype):
        return datatype is int

    def description(self):
        return "at most"

    @classmethod
    def name(cls):
        return "at_most"

    def validate(self, dataset):
        return ValidationResult(passes=dataset <= self.limit, message="")


def test_changed_slot_of_check_do_validate(tmp_path):
    def execute(limit):
        @check_output_custom(_AtMostWithSlots(limit))
        def size() -> int:
            return 7

        return _execute_cached(size, "size", tmp_path)[0]

    assert execute(10) == 7
    with pytest.raises(DataValidationError):
        execute(5)


def _two(base):
    return base * 2


def _five(base):
    return base * 5


class _Scale:
    def two(self, base):
        return base * 2

    def five(self, base):
        return base * 5


@pytest.mark.parametrize(
    ("first", "second"),
    [
        ([_two], [_five]),
        (functools.partial(_two), functools.partial(_five)),
        (functools.partial(_scale, rate=2), functools.partial(_scale, rate=5)),
        (_Scale().two, _Scale().five),
        (re.compile("a"), re.compile("b")),
        (re.compile("a"), re.compile("a", re.IGNORECASE)),
        (Path("a"), Path("b")),
        (collections.OrderedDict(a=1, b=2), collections.OrderedDict(b=2, a=1)),
        ([1, 2], (1, 2)),
        ([1, [2]], [[1], 2]),
        (["a", "b"], ["a,str:'b'"]),
    ],
)
def test_different_arguments_have_different_versions(first, second):
    version = BoundArgumentsVersioner().version_argument

    assert version(first) != version(second)
    assert version(first) == version(copy.deepcopy(first))


def test_argument_that_contains_itself_has_a_version():
    argument = [1]
    argument.append(argument)

    assert BoundArgumentsVersioner().version_argument(argument)


def test_version_is_the_same_in_every_process():
    script = """
import pathlib
from hamilton.caching.bound_arguments import BoundArgumentsVersioner

class Slots:
    __slots__ = ("names", "paths")

argument = Slots()
argument.names = {str(i) for i in range(30)}
argument.paths = {pathlib.Path(str(i)) for i in range(30)}
print(BoundArgumentsVersioner().version_argument(argument))
"""
    versions = {
        subprocess.run(
            [sys.executable, "-c", script],
            env={**os.environ, "PYTHONHASHSEED": str(seed)},
            capture_output=True,
            text=True,
            check=True,
        ).stdout
        for seed in range(1, 4)
    }

    assert len(versions) == 1


def test_arguments_are_versioned_once_per_run(monkeypatch, tmp_path):
    versioned = []
    version_argument = BoundArgumentsVersioner.version_argument
    monkeypatch.setattr(
        BoundArgumentsVersioner,
        "version_argument",
        lambda self, argument: versioned.append(argument) or version_argument(self, argument),
    )

    def item() -> Parallelizable[int]:
        yield from range(10)

    @inject(rate=value(2))
    def scaled(item: int, rate: int) -> int:
        return item * rate

    def total(scaled: Collect[int]) -> int:
        return sum(scaled)

    dr = (
        driver.Builder()
        .enable_dynamic_execution(allow_experimental_mode=True)
        .with_modules(
            ad_hoc_utils.create_temporary_module(item, scaled, total, module_name="parallel")
        )
        .with_remote_executor(executors.SynchronousLocalTaskExecutor())
        .with_cache(path=tmp_path)
        .build()
    )

    for run in (1, 2):
        assert dr.execute(["total"]) == {"total": 90}
        assert versioned.count(2) == run
