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

"""Due to the recursive nature of hashing of sequences, mappings, and other
complex types, many tests are not "true" unit tests. The base cases are
the original `hash_value()` and the `hash_primitive()` functions.
"""

import datetime
import functools
import hashlib
import importlib
import io
import sys
import threading
import types
from enum import Enum, Flag

import numpy as np
import pandas as pd
import pytest

from hamilton.caching import fingerprinting


@pytest.fixture
def force_md5_backend(monkeypatch):
    """Force the hashlib.md5 fallback backend, regardless of whether xxhash
    is installed in the current environment."""
    monkeypatch.setattr(
        fingerprinting, "hash_func", functools.partial(hashlib.md5, usedforsecurity=False)
    )


def test_hash_none():
    fingerprint = fingerprinting.hash_value(None)
    assert fingerprint == "<none>"


def test_hash_no_dict_attribute():
    """Classes without a __dict__ attribute can't be hashed.
    during the base case.
    """

    class Foo:
        __slots__ = ()

    obj = Foo()
    assert not hasattr(obj, "__dict__")

    fingerprint = fingerprinting.hash_value(obj)

    assert fingerprint == fingerprinting.UNHASHABLE


def test_empty_dict_attr_is_unhashable():
    """Classes with an empty __dict__ can't be hashed during the base case."""

    class Foo: ...  # noqa: E701

    obj = Foo()
    assert obj.__dict__ == {}

    fingerprint = fingerprinting.hash_value(obj)

    assert fingerprint == fingerprinting.UNHASHABLE


def test_hash_recursively():
    """Classes without a specialized hash function are hashed recursively
    via their __dict__ attribute.
    """

    class Foo:
        def __init__(self, obj):
            self.foo = "foo"
            self.obj = obj

    foo0 = Foo(obj=None)
    foo1 = Foo(obj=foo0)
    foo2 = Foo(obj=foo1)

    foo0_dict = {"foo": "foo", "obj": None}
    foo1_dict = {"foo": "foo", "obj": foo0_dict}
    foo2_dict = {"foo": "foo", "obj": foo1_dict}

    assert foo0.__dict__ == foo0_dict
    # NOTE foo2.__dict__ != foo2_dict, because foo2.__dict__ holds
    # a reference to the object foo1, which is not the case for foo2_dict

    fingerprint0 = fingerprinting.hash_value(foo0)
    assert fingerprint0 == fingerprinting.hash_value(foo0_dict)

    fingerprint1 = fingerprinting.hash_value(foo1)
    assert fingerprint1 == fingerprinting.hash_value(foo1_dict)

    fingerprint2 = fingerprinting.hash_value(foo2)
    assert fingerprint2 == fingerprinting.hash_value(foo2_dict)


def test_max_recursion_depth():
    """Set the max recursion depth to 0 to prevent any recursion.
    After max depth, the default case should return UNHASHABLE.
    """

    class Foo:
        def __init__(self, obj):
            self.foo = "foo"
            self.obj = obj

    foo0 = Foo(obj=None)
    foo1 = Foo(obj=foo0)
    foo2 = Foo(obj=foo1)

    foo0_dict = {"foo": "foo", "obj": None}
    assert foo0.__dict__ == foo0_dict

    fingerprint0 = fingerprinting.hash_value(foo0)
    assert fingerprint0 == fingerprinting.hash_value(foo0_dict)

    fingerprinting.set_max_depth(1)
    # equivalent after reaching max depth
    fingerprint1 = fingerprinting.hash_value(foo1)
    fingerprint2 = fingerprinting.hash_value(foo2)
    assert fingerprint1 == fingerprint2

    fingerprinting.set_max_depth(2)
    # no longer equivalent after increasing max depth
    fingerprint1 = fingerprinting.hash_value(foo1)
    fingerprint2 = fingerprinting.hash_value(foo2)
    assert fingerprint1 != fingerprint2


def test_unhashable_below_max_depth_does_not_silently_collide():
    """A value that only diverges below MAX_DEPTH must not produce a stable,
    normal-looking fingerprint for two otherwise-different objects: UNHASHABLE
    has to propagate up through nested containers so the caching adapter's
    ``data_version == fingerprinting.UNHASHABLE`` check can catch it, instead
    of silently hashing the literal sentinel string as if it were real data.
    """

    class Wrapper:
        def __init__(self, obj):
            self.obj = obj

    def nest(value, levels):
        for _ in range(levels):
            value = Wrapper(value)
        return value

    orig_max_depth = fingerprinting.MAX_DEPTH
    fingerprinting.set_max_depth(2)
    try:
        fingerprint_a = fingerprinting.hash_value(nest(1, 5))
        fingerprint_b = fingerprinting.hash_value(nest(2, 5))
    finally:
        fingerprinting.set_max_depth(orig_max_depth)

    assert fingerprint_a == fingerprint_b
    assert fingerprint_a == fingerprinting.UNHASHABLE


class _NoDict:
    """Has no __dict__ and no stdlib/datetime match, so hash_value's base
    case returns UNHASHABLE for it directly (see test_hash_no_dict_attribute).
    """

    __slots__ = ()


def test_hash_sequence_propagates_unhashable_element():
    fingerprint = fingerprinting.hash_sequence([1, _NoDict(), "x"])
    assert fingerprint == fingerprinting.UNHASHABLE


def test_hash_mapping_ordered_propagates_unhashable_value():
    fingerprint = fingerprinting.hash_mapping({"a": _NoDict()}, ignore_order=False)
    assert fingerprint == fingerprinting.UNHASHABLE


def test_hash_set_propagates_unhashable_element():
    fingerprint = fingerprinting.hash_set({1, _NoDict()})
    assert fingerprint == fingerprinting.UNHASHABLE


# ---------------------------------------------------------------------------
# Portability / algorithm-stability guard
#
# The tests below pin literal digests. They cover only types that hash
# deterministically across platforms and library versions: their digest is a
# function of the value's Python representation (or, for numpy, an explicit
# shape + dtype + raw bytes) and the hashing algorithm alone. Pinning them
# guards against an accidental change to the hashing algorithm and documents
# that the fingerprint is reproducible on other machines.
#
# Version-sensitive types (pandas / polars DataFrames, whose digest depends on
# library-version-specific dtype reprs and row-hash internals) are NOT pinned
# here; they are covered by the relational must-differ / must-match tests
# further down, which assert behavior rather than an exact digest.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("obj", "expected_hash"),
    [
        ("hello-world", "EXXR8_e47ElS18aP2lThJA=="),
        (17.31231, "tVUSIslYiBcW52c-7w4gvA=="),
        (16474, "FAJ-iXM_Hwg9TCRreY8AyA=="),
        (True, "qkJEg3-XQKmGWk5sWqmonw=="),
        (b"\x951!\x89u=\xe6\xadG\xdf", "pPTyYkSU_x7NLB1Fp_YTyA=="),
    ],
)
def test_hash_primitive(obj, expected_hash):
    fingerprint = fingerprinting.hash_primitive(obj)
    assert fingerprint == expected_hash


def test_hash_enum_members():
    """The fingerprint covers the class, the name and the value of an enum member."""

    class Color(Enum):
        RED = "red"
        BLUE = "blue"

    class Light(Enum):
        RED = "red"

    class Access(Flag):
        READ = 1
        WRITE = 2

    members = [Color.RED, Color.BLUE, Light.RED, Access.READ, Access.READ | Access.WRITE, "red"]
    fingerprints = [fingerprinting.hash_value(member) for member in members]
    assert fingerprinting.UNHASHABLE not in fingerprints
    assert len(set(fingerprints)) == len(members)
    assert fingerprinting.hash_value([Color.RED]) != fingerprinting.hash_value([Color.BLUE])


@pytest.mark.parametrize(
    ("changes", "is_same"),
    [
        ({}, True),
        ({"names": [("BLUE", 2), ("RED", 1)]}, True),
        ({"names": [("CRIMSON", 1), ("BLUE", 2)]}, False),
        ({"names": [("RED", 3), ("BLUE", 2)]}, False),
        ({"module": "other_module"}, False),
        ({"qualname": "Other.Color"}, False),
    ],
    ids=["nothing", "order", "name", "value", "module", "enclosing class"],
)
def test_hash_enum_member_covers_each_part(changes, is_same):
    def member(names=(("RED", 1), ("BLUE", 2)), module="colors", qualname="Color"):
        colors = Enum("Color", names, module=module, qualname=qualname)
        return next(color for color in colors if color.name != "BLUE")

    fingerprints = [fingerprinting.hash_value(m) for m in (member(), member(**changes))]
    assert fingerprinting.UNHASHABLE not in fingerprints
    assert (fingerprints[0] == fingerprints[1]) is is_same


def test_hash_enum_members_with_slots():
    class Scale(Enum):
        __slots__ = ("_name_", "_value_", "__label")

        def __init__(self, value):
            self.__label = "meters"

        def relabel(self, label):
            self.__label = label

        RED = 1
        BLUE = 2

    red, blue = (fingerprinting.hash_value(scale) for scale in Scale)
    assert fingerprinting.UNHASHABLE not in (red, blue)
    assert red != blue
    Scale.RED.relabel("metres")
    assert fingerprinting.hash_value(Scale.RED) != red


def test_hash_enum_member_at_max_depth():
    class Color(Enum):
        RED = "red"

    # the member, its attributes and the value each take one level
    deepest = fingerprinting.MAX_DEPTH - 1
    assert fingerprinting.hash_value(Color.RED, depth=deepest) != fingerprinting.UNHASHABLE
    assert (
        fingerprinting.hash_value(Color.RED, depth=fingerprinting.MAX_DEPTH + 1)
        == fingerprinting.UNHASHABLE
    )


def test_hash_enum_member_after_its_value_changed():
    def color(red):
        return Enum("Color", {"RED": red, "BLUE": "blue"}, module=__name__).RED

    assert fingerprinting.hash_value(color("red")) == fingerprinting.hash_value(color("red"))
    assert fingerprinting.hash_value(color("red")) != fingerprinting.hash_value(color("crimson"))
    # the value can be any object, also one that has no fingerprint
    assert fingerprinting.hash_value(color(object())) == fingerprinting.UNHASHABLE


def test_hash_enum_members_that_refer_to_each_other():
    class Access(Flag):
        READ = 1
        WRITE = 2

    class Side(Enum):
        LEFT = "left"
        RIGHT = "right"

    # Python keeps the result of `~` on the member
    fingerprint = fingerprinting.hash_value(Access.READ)
    assert (~Access.READ, ~Access.WRITE) == (Access.WRITE, Access.READ)
    assert fingerprint != fingerprinting.UNHASHABLE
    assert fingerprinting.hash_value(Access.READ) == fingerprint

    Side.LEFT.opposite, Side.RIGHT.opposite = Side.RIGHT, Side.LEFT
    assert fingerprinting.hash_value(Side.LEFT) == fingerprinting.UNHASHABLE


@pytest.mark.parametrize(
    ("obj", "expected_hash"),
    [
        ([0, True, "hello-world"], "I98OkNhfxtScJrYNTs4ZfQ=="),
        ((17.0, False, "world"), "catgOMSnsbQj1_KELNQscw=="),
    ],
)
def test_hash_sequence(obj, expected_hash):
    fingerprint = fingerprinting.hash_sequence(obj)
    assert fingerprint == expected_hash


def test_hash_equals_for_different_sequence_types():
    list_obj = [0, True, "hello-world"]
    tuple_obj = (0, True, "hello-world")
    expected_hash = "I98OkNhfxtScJrYNTs4ZfQ=="

    list_fingerprint = fingerprinting.hash_sequence(list_obj)
    tuple_fingerprint = fingerprinting.hash_sequence(tuple_obj)
    assert list_fingerprint == tuple_fingerprint == expected_hash


def test_hash_ordered_mapping():
    obj = {0: True, "key": "value", 17.0: None}
    expected_hash = "zX6MzhWGAOvxateHIPxOvA=="
    fingerprint = fingerprinting.hash_mapping(obj, ignore_order=False)
    assert fingerprint == expected_hash


def test_hash_mapping_where_order_matters():
    obj1 = {0: True, "key": "value", 17.0: None}
    obj2 = {"key": "value", 17.0: None, 0: True}
    fingerprint1 = fingerprinting.hash_mapping(obj1, ignore_order=False)
    fingerprint2 = fingerprinting.hash_mapping(obj2, ignore_order=False)
    assert fingerprint1 != fingerprint2


def test_hash_unordered_mapping():
    obj = {0: True, "key": "value", 17.0: None}
    expected_hash = "4cnTFA4MEEzmBN4a04k6tA=="
    fingerprint = fingerprinting.hash_mapping(obj, ignore_order=True)
    assert fingerprint == expected_hash


def test_hash_mapping_where_order_doesnt_matter():
    obj1 = {0: True, "key": "value", 17.0: None}
    obj2 = {"key": "value", 17.0: None, 0: True}
    fingerprint1 = fingerprinting.hash_mapping(obj1, ignore_order=True)
    fingerprint2 = fingerprinting.hash_mapping(obj2, ignore_order=True)
    assert fingerprint1 == fingerprint2


def test_hash_set():
    obj = {0, True, "key", "value", 17.0, None}
    expected_hash = "mswHhNBBYN5mv6i-LcEeVw=="
    fingerprint = fingerprinting.hash_set(obj)
    assert fingerprint == expected_hash


def test_hash_numpy():
    # dtype is pinned explicitly so the literal digest is reproducible across
    # platforms (the default integer dtype is platform-dependent).
    array = np.array([[0, 1], [2, 3]], dtype=np.int64)
    expected_hash = "Y1uek_eQTHejo2YtRvdWPQ=="
    fingerprint = fingerprinting.hash_value(array)
    assert fingerprint == expected_hash


# ---------------------------------------------------------------------------
# hashlib.md5 fallback backend
#
# These mirror the pinned tests above but force `hash_func` to the hashlib.md5
# fallback (via the `force_md5_backend` fixture) so the fallback path used
# when `xxhash` isn't installed is verified regardless of what's installed in
# the environment running the suite. Expected digests are the pre-xxh3_128
# values this module used before xxhash became the default backend.
# ---------------------------------------------------------------------------


@pytest.mark.usefixtures("force_md5_backend")
@pytest.mark.parametrize(
    ("obj", "expected_hash"),
    [
        ("hello-world", "L1Q1Kh6_t1atHO_H8RbBeA=="),
        (17.31231, "mJPTpPyXDSZgU-u8NuztIQ=="),
        (16474, "6MgAp1NbMW0ZZpe_8iKVsg=="),
        (True, "J2eGynSuIpd5bwVQzO9VVg=="),
        (b"\x951!\x89u=\xe6\xadG\xdf", "d1DufDgRQmqi9Kt4Z2PeUQ=="),
    ],
)
def test_hash_primitive_md5_fallback(obj, expected_hash):
    fingerprint = fingerprinting.hash_primitive(obj)
    assert fingerprint == expected_hash


@pytest.mark.usefixtures("force_md5_backend")
@pytest.mark.parametrize(
    ("obj", "expected_hash"),
    [
        ([0, True, "hello-world"], "mlOjj4yeCrSDFSn5zgdEIg=="),
        ((17.0, False, "world"), "BcRSGfyKeIOdym9B6TmAyQ=="),
    ],
)
def test_hash_sequence_md5_fallback(obj, expected_hash):
    fingerprint = fingerprinting.hash_sequence(obj)
    assert fingerprint == expected_hash


@pytest.mark.usefixtures("force_md5_backend")
def test_hash_ordered_mapping_md5_fallback():
    obj = {0: True, "key": "value", 17.0: None}
    expected_hash = "GyxyI9-pq-EJJvSAIN509g=="
    fingerprint = fingerprinting.hash_mapping(obj, ignore_order=False)
    assert fingerprint == expected_hash


@pytest.mark.usefixtures("force_md5_backend")
def test_hash_unordered_mapping_md5_fallback():
    obj = {0: True, "key": "value", 17.0: None}
    expected_hash = "cDuuL2eA3DaSWlWW3u7o9g=="
    fingerprint = fingerprinting.hash_mapping(obj, ignore_order=True)
    assert fingerprint == expected_hash


@pytest.mark.usefixtures("force_md5_backend")
def test_hash_set_md5_fallback():
    obj = {0, True, "key", "value", 17.0, None}
    expected_hash = "E_f_tjbi6qn7KL3NUCZayg=="
    fingerprint = fingerprinting.hash_set(obj)
    assert fingerprint == expected_hash


@pytest.mark.usefixtures("force_md5_backend")
def test_hash_numpy_md5_fallback():
    array = np.array([[0, 1], [2, 3]], dtype=np.int64)
    expected_hash = "024zwZIcWy6r4dlX4AMTow=="
    fingerprint = fingerprinting.hash_value(array)
    assert fingerprint == expected_hash


def test_hash_bytes_digest_width():
    """Both backends produce a 16-byte digest (24 base64url chars), so swapping
    the algorithm doesn't change the shape of cache keys / `data_version` strings.
    """
    assert len(fingerprinting._hash_bytes(b"x")) == 24


@pytest.mark.usefixtures("force_md5_backend")
def test_hash_bytes_digest_width_md5_fallback():
    assert len(fingerprinting._hash_bytes(b"x")) == 24


# ---------------------------------------------------------------------------
# Import-time backend resolution
#
# These reload the module to actually exercise the try/except at import time
# (as opposed to `force_md5_backend`, which only overrides the already-resolved
# `hash_func`), then restore the module to its real, ambient-environment state
# so later tests aren't affected.
# ---------------------------------------------------------------------------


def test_falls_back_when_xxhash_not_installed(monkeypatch):
    """Simulate xxhash being absent: `import xxhash` raises ModuleNotFoundError."""
    monkeypatch.setitem(sys.modules, "xxhash", None)
    try:
        reloaded = importlib.reload(fingerprinting)
        assert reloaded.hash_func.func is hashlib.md5
        assert reloaded.hash_func.keywords == {"usedforsecurity": False}
    finally:
        importlib.reload(fingerprinting)


def test_falls_back_when_xxhash_lacks_xxh3_128(monkeypatch):
    """Simulate an xxhash older than 0.8.0, which doesn't define xxh3_128."""
    stub = types.ModuleType("xxhash")
    monkeypatch.setitem(sys.modules, "xxhash", stub)
    try:
        reloaded = importlib.reload(fingerprinting)
        assert reloaded.hash_func.func is hashlib.md5
        assert reloaded.hash_func.keywords == {"usedforsecurity": False}
    finally:
        importlib.reload(fingerprinting)


def test_hash_numpy_different_shapes_differ():
    """Arrays with the same raw bytes but different shapes must hash differently."""
    a = np.array([1, 2, 3, 4, 5, 6])
    b = np.array([[1, 2, 3], [4, 5, 6]])
    assert fingerprinting.hash_value(a) != fingerprinting.hash_value(b)


def test_hash_numpy_different_dtypes_differ():
    """Arrays with the same bit pattern but different dtypes must hash differently."""
    a = np.array([1.0], dtype=np.float32)
    b = np.array([1065353216], dtype=np.int32)  # same 4 bytes as float32(1.0)
    assert a.tobytes() == b.tobytes()  # confirm same raw bytes
    assert fingerprinting.hash_value(a) != fingerprinting.hash_value(b)


def test_hash_pandas_same_data_matches():
    """Identical pandas DataFrames must produce the same hash (determinism)."""
    a = pd.DataFrame({"x": [1, 2], "y": [3, 4]})
    b = pd.DataFrame({"x": [1, 2], "y": [3, 4]})
    assert fingerprinting.hash_value(a) == fingerprinting.hash_value(b)


def test_hash_pandas_different_columns_differ():
    """pandas analog of test_hash_polars_different_columns_differ: identical
    values under different column names must hash differently."""
    a = pd.DataFrame({"region": ["East", "West"], "revenue": [100, 200]})
    b = pd.DataFrame({"student": ["East", "West"], "height_cm": [100, 200]})
    assert fingerprinting.hash_value(a) != fingerprinting.hash_value(b)


def test_hash_pandas_different_dtypes_differ():
    """pandas frames with identical values but different dtypes must hash differently."""
    a = pd.DataFrame({"a": [1, 2], "b": [3, 4]})  # int64
    b = pd.DataFrame({"a": [1.0, 2.0], "b": [3.0, 4.0]})  # float64
    assert fingerprinting.hash_value(a) != fingerprinting.hash_value(b)


def test_hash_pandas_order_sensitive():
    """Reordering rows must change the fingerprint (order-sensitivity preserved)."""
    df = pd.DataFrame({"a": [1, 2, 3], "b": [4, 5, 6]})
    assert fingerprinting.hash_value(df) != fingerprinting.hash_value(df.iloc[::-1])


@pytest.mark.parametrize(
    "obj",
    [
        pd.DataFrame({"a": [[1, 2], [3]], "b": [1, 2]}),
        pd.DataFrame({"a": [{"k": 1}, {"k": 2}]}),
        pd.DataFrame({"a": [{1, 2}, {3}]}),
        pd.Series([[1, 2], [3]]),
        pd.Series([np.array([1, 2]), np.array([3])]),
    ],
)
def test_hash_pandas_with_unhashable_cells_is_unhashable(obj):
    """Cells that pandas can't hash (list, dict, set, ndarray) must yield UNHASHABLE
    rather than raising, so the caching adapter can fall back to recomputing."""
    assert fingerprinting.hash_value(obj) == fingerprinting.UNHASHABLE


HOURS = pd.date_range("2026-01-01", periods=2, freq="h", tz="UTC")


def _categories(categories, ordered=False):
    return pd.Categorical(["low", "high"], categories=categories, ordered=ordered)


def _with_attrs(obj, **attrs):
    obj.attrs.update(attrs)
    return obj


def test_hash_pandas_with_unhashable_attrs():
    for obj in (pd.Series([1]), pd.DataFrame({"x": [1]})):
        assert fingerprinting.hash_value(obj) != fingerprinting.UNHASHABLE
        _with_attrs(obj, client=object())
        assert fingerprinting.hash_value(obj) == fingerprinting.UNHASHABLE


@pytest.mark.parametrize(
    "metadata", [types.SimpleNamespace(unit="m"), _with_attrs(pd.Series([1]), unit="m")]
)
def test_hash_pandas_attrs_respect_max_depth(monkeypatch, metadata):
    series = _with_attrs(pd.Series([1]), metadata=metadata)
    # The attrs mapping and the metadata object each take one level.
    monkeypatch.setattr(fingerprinting, "MAX_DEPTH", 2)
    assert fingerprinting.hash_value(series) != fingerprinting.UNHASHABLE
    assert fingerprinting.hash_value([series]) == fingerprinting.UNHASHABLE


@pytest.mark.parametrize("obj", [pd.Series([1]), pd.DataFrame({"x": [1]})])
def test_hash_pandas_recursive_attrs_are_unhashable(obj):
    obj.attrs["source"] = obj
    assert fingerprinting.hash_value(obj) == fingerprinting.UNHASHABLE


def test_hash_pandas_cycle_inside_attrs_is_unhashable():
    series = pd.Series([1])
    series.attrs["metadata"] = series.attrs
    assert fingerprinting.hash_value(series) == fingerprinting.UNHASHABLE


@pytest.mark.parametrize(
    ("a", "b"),
    [
        pytest.param(
            pd.Series([1, 2], index=HOURS),
            pd.Series([1, 2], index=HOURS.tz_convert("Asia/Kolkata")),
            id="time-zone-of-index",
        ),
        pytest.param(
            pd.Series([1, 2], index=HOURS),
            pd.Series([1, 2], index=pd.DatetimeIndex(list(HOURS))),
            id="frequency-of-index",
        ),
        pytest.param(
            pd.DataFrame({"x": [1]}, index=pd.Index(["a"], name="city")),
            pd.DataFrame({"x": [1]}, index=pd.Index(["a"], name="town")),
            id="name-of-index",
        ),
        pytest.param(
            pd.Series([1], index=pd.MultiIndex.from_tuples([("a", "b")], names=["from", "to"])),
            pd.Series([1], index=pd.MultiIndex.from_tuples([("a", "b")], names=["to", "from"])),
            id="names-of-multiindex",
        ),
        pytest.param(
            pd.Series(
                [1, 2], index=pd.MultiIndex.from_product([["a"], pd.Index([1, 2], dtype="int32")])
            ),
            pd.Series(
                [1, 2], index=pd.MultiIndex.from_product([["a"], pd.Index([1, 2], dtype="int64")])
            ),
            id="dtype-of-multiindex-level",
        ),
        pytest.param(
            pd.Series([1, 2], index=pd.MultiIndex.from_arrays([["a", "b"], [1, "2"]])),
            pd.Series([1, 2], index=pd.MultiIndex.from_arrays([["a", "b"], ["1", 2]])),
            id="types-in-mixed-multiindex-level",
        ),
        pytest.param(
            pd.DataFrame([[1]], columns=pd.Index(["a"], name="city")),
            pd.DataFrame([[1]], columns=pd.Index(["a"], name="town")),
            id="name-of-columns",
        ),
        pytest.param(
            pd.Series(_categories(["low", "high"], ordered=True)),
            pd.Series(_categories(["high", "low"], ordered=True)),
            id="order-of-categories",
        ),
        pytest.param(
            pd.DataFrame({"x": _categories(["low", "high"])}),
            pd.DataFrame({"x": _categories(["low", "high"], ordered=True)}),
            id="ordered-categories",
        ),
        pytest.param(
            pd.DataFrame({"x": _categories(["low", "high"])}),
            pd.DataFrame({"x": _categories(["low", "high", "none"])}),
            id="unused-category",
        ),
        pytest.param(
            pd.Series([1, 2], index=_categories(["low", "high"], ordered=True)),
            pd.Series([1, 2], index=_categories(["high", "low"], ordered=True)),
            id="categories-of-index",
        ),
        pytest.param(
            pd.Series([datetime.date(2026, 1, 1)], dtype=object),
            pd.Series(["2026-01-01"], dtype=object),
            id="type-of-objects",
        ),
        pytest.param(
            pd.Series([datetime.date(2026, 1, 1), 1], dtype=object),
            pd.Series(["2026-01-01", 1], dtype=object),
            id="type-of-mixed-objects",
        ),
        pytest.param(
            pd.DataFrame({"x": ["a", None]}, dtype=object),
            pd.DataFrame({"x": ["a", np.nan]}, dtype=object),
            id="missing-value-in-object-column",
        ),
        pytest.param(
            pd.Series([1, 2], index=pd.Index([None, pd.NA], dtype=object)),
            pd.Series([1, 2], index=pd.Index([pd.NA, None], dtype=object)),
            id="missing-values-in-object-index",
        ),
        pytest.param(
            _with_attrs(pd.Series([1]), unit="m"),
            _with_attrs(pd.Series([1]), unit="ft"),
            id="attrs-of-series",
        ),
        pytest.param(
            _with_attrs(pd.DataFrame({"x": [1]}), source={"year": 2025}),
            _with_attrs(pd.DataFrame({"x": [1]}), source={"year": 2026}),
            id="attrs-of-dataframe",
        ),
    ],
)
def test_hash_pandas_different_schemas_differ(a, b):
    """The row hashes are the same for both objects, but a node can depend on the difference."""
    assert fingerprinting.hash_value(a) == fingerprinting.hash_value(a.copy())
    assert fingerprinting.hash_value(a) != fingerprinting.hash_value(b)


def test_hash_mixed_multiindex_with_missing_label():
    # Both indexes have the same rows. The missing label must not select the last level value.
    a = pd.MultiIndex(levels=[[1, "2"]], codes=[[0, -1, 1]])
    b = pd.MultiIndex(levels=[["2", 1]], codes=[[1, -1, 0]])
    assert a.equals(b)
    assert fingerprinting.hash_value(pd.Series([1, 2, 3], index=a)) == fingerprinting.hash_value(
        pd.Series([1, 2, 3], index=b)
    )


def test_hash_polars_different_columns_differ():
    """DataFrames with identical values but different column names must hash differently."""
    polars = pytest.importorskip("polars")
    a = polars.DataFrame({"region": ["East", "West"], "revenue": [100, 200]})
    b = polars.DataFrame({"student": ["East", "West"], "height_cm": [100, 200]})
    assert fingerprinting.hash_value(a) != fingerprinting.hash_value(b)


def test_hash_polars_same_schema_same_data_matches():
    """Identical DataFrames must produce the same hash."""
    polars = pytest.importorskip("polars")
    a = polars.DataFrame({"x": [1, 2], "y": [3, 4]})
    b = polars.DataFrame({"x": [1, 2], "y": [3, 4]})
    assert fingerprinting.hash_value(a) == fingerprinting.hash_value(b)


@pytest.mark.parametrize("make", [io.StringIO, io.BytesIO, threading.Lock])
def test_hash_memory_address_is_unhashable(make):
    """Another object can get the same address later, and would then have the same hash."""
    assert fingerprinting.hash_value(make()) == fingerprinting.UNHASHABLE


def test_hash_dates_by_value():
    first = fingerprinting.hash_value(datetime.date(2026, 1, 1))
    assert first != fingerprinting.UNHASHABLE
    assert first == fingerprinting.hash_value(datetime.date(2026, 1, 1))
    assert first != fingerprinting.hash_value(datetime.date(2026, 1, 2))


def test_hash_polars_plans_are_unhashable():
    """LazyFrames and expressions only hold a Rust object that has no `repr()` of its own."""
    polars = pytest.importorskip("polars")
    expression = polars.col("x") > 1
    lazyframe = polars.LazyFrame({"x": [1, 2]}).filter(expression)
    assert fingerprinting.hash_value(expression) == fingerprinting.UNHASHABLE
    assert fingerprinting.hash_value(lazyframe) == fingerprinting.UNHASHABLE


def test_hash_polars_different_dtypes_differ():
    """polars frames with identical values but different dtypes must hash differently."""
    polars = pytest.importorskip("polars")
    a = polars.DataFrame({"a": [1, 2]}, schema={"a": polars.Int64})
    b = polars.DataFrame({"a": [1, 2]}, schema={"a": polars.Float64})
    assert fingerprinting.hash_value(a) != fingerprinting.hash_value(b)


def test_hash_cross_type_primitives_differ():
    """Values with the same string form but different types must hash differently.

    Before type tagging, ``str(1) == str("1") == "1"`` collapsed int/str (and
    likewise float/str and bytes/str) into identical fingerprints.
    """
    fingerprints = {
        fingerprinting.hash_value(1),
        fingerprinting.hash_value("1"),
        fingerprinting.hash_value(b"1"),
        fingerprinting.hash_value(1.0),
        fingerprinting.hash_value("1.0"),
    }
    assert len(fingerprints) == 5
