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

# --- START NOTICES (optional)
# --- END NOTICES
# --- START IMPORT SECTION
import logging

logger = logging.getLogger(__name__)

from hamilton import contrib

with contrib.catch_import_errors(__name__, __file__, logger):
    import pandas as pd

# hamilton imports go here; check for required version if need be.

# --- END IMPORT SECTION

# --- START HAMILTON DATAFLOW


def validated_data(finance_data: pd.DataFrame) -> pd.DataFrame:
    """Validate the input financial dataset."""
    required = ["cost_centre", "budget", "actual"]
    missing = set(required) - set(finance_data.columns)

    if missing:
        raise ValueError(f"Missing columns: {sorted(missing)}")

    data = finance_data[required].copy()

    if data.isna().any().any():
        raise ValueError("Required fields contain missing values.")

    for column in ["budget", "actual"]:
        data[column] = pd.to_numeric(data[column], errors="raise")

    if data[["budget", "actual"]].isin(
        [float("inf"), float("-inf")]
    ).any().any():
        raise ValueError("Financial values must be finite.")

    return data


def cost_centre_totals(
    validated_data: pd.DataFrame,
) -> pd.DataFrame:
    """Aggregate expenditure and budget by cost centre."""
    return (
        validated_data.groupby(
            "cost_centre", as_index=False
        )[["budget", "actual"]]
        .sum()
    )


def variance_report(
    cost_centre_totals: pd.DataFrame,
) -> pd.DataFrame:
    """Calculate overspend and underspend."""
    report = cost_centre_totals.copy()

    report["variance"] = report["actual"] - report["budget"]

    denominator = report["budget"].where(
        report["budget"] != 0
    )

    report["variance_pct"] = (
        report["variance"] / denominator * 100
    )

    return report


def portfolio_summary(
    variance_report: pd.DataFrame,
) -> dict:
    """Calculate portfolio-level financial indicators."""
    budget = float(variance_report["budget"].sum())
    actual = float(variance_report["actual"].sum())
    variance = actual - budget

    return {
        "budget": budget,
        "actual": actual,
        "variance": variance,
        "variance_pct": (
            variance / budget * 100 if budget else None
        ),
    }

# --- END HAMILTON DATAFLOW
# --- START MAIN CODE
if __name__ == "__main__":
    # Code to create an imaging showing on DAG workflow.
    # run as a script to test Hamilton's execution
    import __init__ as MODULE_NAME

    from hamilton import base, driver

    dr = driver.Driver(
        {},  # CONFIG: fill as appropriate
        MODULE_NAME,
        adapter=base.DefaultAdapter(),
    )
    # saves to current working directory creating dag.png.
    dr.display_all_functions("dag", {"format": "png", "view": False})
# --- END MAIN CODE
