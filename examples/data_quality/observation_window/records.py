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

"""Fictional inputs. Times are whole seconds after 18:00 UTC on one day."""

from dataclasses import dataclass, replace


@dataclass(frozen=True)
class Contract:
    event: str
    period: str
    outcome: str
    line: str
    settlement: str


@dataclass(frozen=True)
class Quote:
    provider: str
    contract: Contract
    received: int
    updated: int | None
    price: float


TARGET = Contract("game-17", "first_half", "total_over", "82.5", "first_half_score")


def example_inputs() -> dict:
    """Return two providers' snapshots and the editor's decision at second 60."""
    return {
        "observations": [
            Quote("Desk A", TARGET, received=51, updated=40, price=1.91),
            Quote("Desk B", replace(TARGET, period="full_game"), 53, 50, 1.91),
            Quote("Desk B", TARGET, received=62, updated=54, price=1.95),
        ],
        "required": TARGET,
        "providers": ["Desk A", "Desk B"],
        "cutoff": 60,
        "max_age": 20,
    }
