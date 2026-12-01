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

import unittest
from dataclasses import replace

import flow
from records import TARGET, example_inputs

from hamilton import driver


class ObservationWindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.graph = driver.Builder().with_modules(flow).build()

    def solve(self, **overrides):
        inputs = {**example_inputs(), **overrides}
        return self.graph.execute(
            ["observed_by_cutoff", "matching_contract", "price_report"], inputs=inputs
        )

    def test_each_stage_and_the_inclusive_boundary(self):
        first = self.solve()
        self.assertEqual(len(first["observed_by_cutoff"]), 2)
        self.assertEqual(len(first["matching_contract"]), 1)
        self.assertEqual(
            first["price_report"],
            {
                "Desk A": {"state": "usable", "price": 1.91},
                "Desk B": {"state": "missing", "price": None},
            },
        )
        second = self.solve(cutoff=62)["price_report"]
        self.assertEqual(second["Desk A"], {"state": "stale", "price": None})
        self.assertEqual(second["Desk B"], {"state": "usable", "price": 1.95})

    def test_every_contract_field_matters(self):
        quote = example_inputs()["observations"][0]
        for field in vars(TARGET):
            with self.subTest(field=field):
                other = replace(quote, contract=replace(TARGET, **{field: "other"}))
                self.assertEqual(self.solve(observations=[other])["matching_contract"], [])

    def test_ambiguous_missing_clock_and_invalid_price_stay_unknown(self):
        q = example_inputs()["observations"][0]
        for records, reason in [
            ([q, q], "ambiguous"),
            ([replace(q, updated=None)], "unknown_source_time"),
            ([replace(q, updated=52)], "inconsistent_clocks"),
            ([replace(q, price=float("nan"))], "invalid_decimal_price"),
        ]:
            with self.subTest(reason=reason):
                self.assertEqual(
                    self.solve(observations=records)["price_report"]["Desk A"],
                    {"state": reason, "price": None},
                )
