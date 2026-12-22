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

import pandas as pd
import pytest

from hamilton import driver
from contrib.hamilton.contrib.user.tunc_s import budget_variance

def execute_pipeline(data):
    """Execute the budget variance dataflow."""
    dr = driver.Builder().with_modules(budget_variance).build()

    return dr.execute(
        ["variance_report", "portfolio_summary"],
        inputs={"finance_data": data},
    )


def test_portfolio_variance():
    """Check that portfolio totals and percentages are correct."""
    data = pd.DataFrame(
        {
            "cost_centre": ["A", "B"],
            "budget": [100, 200],
            "actual": [120, 190],
        }
    )

    summary = execute_pipeline(data)["portfolio_summary"]

    assert summary["budget"] == 300
    assert summary["actual"] == 310
    assert summary["variance"] == 10
    assert summary["variance_pct"] == pytest.approx(10 / 300 * 100)


def test_zero_budget():
    """Check that zero budgets produce undefined percentages."""
    data = pd.DataFrame(
        {
            "cost_centre": ["A"],
            "budget": [0],
            "actual": [50],
        }
    )

    result = execute_pipeline(data)

    report = result["variance_report"]
    summary = result["portfolio_summary"]

    assert report["variance"].iloc[0] == 50
    assert pd.isna(report["variance_pct"].iloc[0])
    assert summary["variance_pct"] is None


def test_duplicate_cost_centres():
    """Check that duplicate cost centres are aggregated."""
    data = pd.DataFrame(
        {
            "cost_centre": ["A", "A"],
            "budget": [100, 200],
            "actual": [120, 190],
        }
    )

    report = execute_pipeline(data)["variance_report"]

    assert len(report) == 1
    assert report["budget"].iloc[0] == 300
    assert report["actual"].iloc[0] == 310
    assert report["variance"].iloc[0] == 10


def test_missing_column():
    """Check that missing required columns raise an error."""
    data = pd.DataFrame(
        {
            "cost_centre": ["A"],
            "budget": [100],
        }
    )

    with pytest.raises(ValueError, match="Missing columns"):
        execute_pipeline(data)


def test_underspend():
    """Check that underspending produces a negative variance."""
    data = pd.DataFrame(
        {
            "cost_centre": ["A"],
            "budget": [1000],
            "actual": [800],
        }
    )

    summary = execute_pipeline(data)["portfolio_summary"]

    assert summary["variance"] == -200
    assert summary["variance_pct"] == pytest.approx(-20.0)


def test_balanced_budget():
    """Check that equal budget and expenditure produce zero variance."""
    data = pd.DataFrame(
        {
            "cost_centre": ["A"],
            "budget": [500],
            "actual": [500],
        }
    )

    summary = execute_pipeline(data)["portfolio_summary"]

    assert summary["variance"] == 0
    assert summary["variance_pct"] == 0


def test_missing_values():
    """Check that missing financial values are rejected."""
    data = pd.DataFrame(
        {
            "cost_centre": ["A", "B"],
            "budget": [100, 200],
            "actual": [120, None],
        }
    )

    with pytest.raises(ValueError, match="missing values"):
        execute_pipeline(data)


def test_numeric_strings():
    """Check that numeric strings are converted correctly."""
    data = pd.DataFrame(
        {
            "cost_centre": ["A", "B"],
            "budget": ["100", "200"],
            "actual": ["120", "190"],
        }
    )

    summary = execute_pipeline(data)["portfolio_summary"]

    assert summary["budget"] == 300
    assert summary["actual"] == 310
    assert summary["variance"] == 10


def test_invalid_numeric_values():
    """Check that non-numeric financial values are rejected."""
    data = pd.DataFrame(
        {
            "cost_centre": ["A"],
            "budget": ["invalid"],
            "actual": [100],
        }
    )

    with pytest.raises(ValueError):
        execute_pipeline(data)


def test_infinite_values():
    """Check that infinite financial values are rejected."""
    data = pd.DataFrame(
        {
            "cost_centre": ["A"],
            "budget": [100],
            "actual": [float("inf")],
        }
    )

    with pytest.raises(ValueError, match="Financial values must be finite"):
        execute_pipeline(data)