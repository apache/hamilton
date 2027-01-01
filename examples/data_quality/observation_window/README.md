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

# Compare snapshots at a decision time

Two desks each report an over price of 1.91 for the same game. An editor needs the first-half total. One desk quoted the full game. Its matching first-half quote has an earlier source timestamp but reaches the editor after the deadline.

This example represents the decision as three Hamilton nodes. You can request the intermediate results independently.

| Node | Question |
| --- | --- |
| `observed_by_cutoff` | Which snapshots had reached the editor by this second? |
| `matching_contract` | Which received snapshots match the requested event, period, outcome, line and settlement rule? |
| `price_report` | Which providers supplied one usable price within the allowed age? |

From this directory, install the dependency and run the example.

```sh
python -m pip install -r requirements.txt
python run.py
python -m unittest test_flow
```

At second 60, Desk A's quote is exactly 20 seconds old and qualifies. Desk B has no eligible price. At second 62, Desk B's matching quote becomes available at 1.95 and Desk A's quote exceeds the age limit.

Try requesting `matching_contract` alongside `price_report` in `run.py`, or change the cutoff in `example_inputs()`. Each row describes one fictional snapshot. The example expects at most one matching snapshot per provider at a decision and reports ambiguity if more than one qualifies. A revision history would need a separate ordering rule. All clocks share a time base. Running the example after installation uses only local data.
