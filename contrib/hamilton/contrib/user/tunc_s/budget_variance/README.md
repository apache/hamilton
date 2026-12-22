<!--
Licensed to the Apache Software Foundation (ASF) under one
or more contributor license agreements.  See the NOTICE file
distributed with this work for additional information
regarding copyright ownership.  The ASF licenses this file
to you under the Apache License, Version 2.0 (the
"License"); you may not use this file except in compliance
with the License.  You may obtain a copy of the License at

  http://www.apache.org/licenses/LICENSE-2.0

Unless required by applicable law or agreed to in writing,
software distributed under the License is distributed on an
"AS IS" BASIS, WITHOUT WARRANTIES OR CONDITIONS OF ANY
KIND, either express or implied.  See the License for the
specific language governing permissions and limitations
under the License.
-->

# Purpose of this module

This dataflow compares budgeted and actual expenditure across
cost centres using pandas and Apache Hamilton.

It validates financial records, aggregates expenditure by cost
centre and calculates absolute and percentage variances at both
cost centre and portfolio level.

The dataflow can be used as part of a financial reporting pipeline
or to prepare data for business intelligence dashboards.

## Input data

The dataflow accepts a pandas DataFrame named `finance_data`
containing the following columns.

| Column | Description |
| --- | --- |
| `cost_centre` | Identifier for the cost centre |
| `budget` | Budget allocated to the record |
| `actual` | Actual expenditure for the record |

Multiple records can belong to the same cost centre.
Budget and actual expenditure are aggregated before variances
are calculated.

## Example usage

```python
import pandas as pd

from hamilton import driver
from hamilton.contrib.user.tunc_s import budget_variance

finance_data = pd.DataFrame(
    {
        "cost_centre": [
            "Operations",
            "Finance",
            "Technology",
            "HR",
        ],
        "budget": [15000, 8000, 10000, 5000],
        "actual": [17000, 7200, 9500, 5500],
    }
)

dr = driver.Builder().with_modules(budget_variance).build()

results = dr.execute(
    ["variance_report", "portfolio_summary"],
    inputs={"finance_data": finance_data},
)

print(results["variance_report"])
print(results["portfolio_summary"])
```

## Example output

### Cost centre variance report

| Cost centre | Budget | Actual | Variance | Variance % |
| --- | ---: | ---: | ---: | ---: |
| Finance | 8000 | 7200 | -800 | -10.00 |
| HR | 5000 | 5500 | 500 | 10.00 |
| Operations | 15000 | 17000 | 2000 | 13.33 |
| Technology | 10000 | 9500 | -500 | -5.00 |

### Portfolio summary

| Metric | Value |
| --- | ---: |
| Total budget | 38000 |
| Total actual expenditure | 39200 |
| Total variance | 1200 |
| Percentage variance | 3.16% |

Percentage values are rounded for display.

## Calculation methodology

Absolute variance is calculated as:

```text
Actual expenditure - Budget
```

Percentage variance is calculated as:

```text
(Actual expenditure - Budget) / Budget * 100
```

For expenditure reporting with positive budgets, a positive
variance indicates overspending and a negative variance
indicates underspending.

Portfolio percentage variance is calculated from total expenditure
and total budget. This accounts for differences in budget size
between cost centres.

## Dataflow outputs

| Node | Output | Description |
| --- | --- | --- |
| `validated_data` | DataFrame | Validated financial records |
| `cost_centre_totals` | DataFrame | Aggregated budget and expenditure |
| `variance_report` | DataFrame | Cost centre variance calculations |
| `portfolio_summary` | Dictionary | Portfolio-level financial indicators |

## Data validation

The dataflow checks for the following conditions:

- Missing required columns.
- Missing values in required fields.
- Non-numeric budget or actual values.
- Infinite financial values.

Numeric strings are converted to numeric values where possible.

# Configuration Options

No configuration options are required.

The input DataFrame is supplied at execution time through
the `finance_data` input.

# Limitations

- Financial amounts must use a consistent currency and unit.
- Records must relate to comparable reporting periods.
- Repeated budget values are summed, so inputs should contain
  additive amounts rather than repeated full allocations.
- Percentage variance is undefined for zero budgets.
- Zero-budget percentages are returned as missing values in the
  cost centre report and `None` in the portfolio summary.
- Negative budgets may require a different interpretation of
  percentage variance.
- Calculations use standard pandas numeric types and do not
  provide fixed-point accounting precision.
- The dataflow does not perform currency conversion, forecasting
  or reporting period reconciliation.
