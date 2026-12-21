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

"""Nodes for a decision based on a single snapshot from each provider."""

from math import isfinite

from records import Contract, Quote


def observed_by_cutoff(observations: list[Quote], cutoff: int) -> list[Quote]:
    """Return only observations the analyst received by the inclusive cutoff."""
    return [quote for quote in observations if quote.received <= cutoff]


def matching_contract(observed_by_cutoff: list[Quote], required: Contract) -> list[Quote]:
    """Select received observations matching every field of the requested contract."""
    if not all(vars(required).values()):
        raise ValueError("Specify every field of the requested contract.")
    return [quote for quote in observed_by_cutoff if quote.contract == required]


def price_report(
    matching_contract: list[Quote], providers: list[str], cutoff: int, max_age: int
) -> dict:
    """Return one status per requested provider and a price only for usable snapshots."""
    if max_age < 0:
        raise ValueError("Choose a nonnegative maximum age.")
    report = {}
    for provider in providers:
        matches = [quote for quote in matching_contract if quote.provider == provider]
        if not matches:
            reason = "missing"
        elif len(matches) > 1:
            reason = "ambiguous"
        else:
            quote = matches[0]
            if quote.updated is None:
                reason = "unknown_source_time"
            elif quote.updated > quote.received:
                reason = "inconsistent_clocks"
            elif cutoff - quote.updated > max_age:
                reason = "stale"
            elif not isfinite(quote.price) or quote.price <= 1:
                reason = "invalid_decimal_price"
            else:
                report[provider] = {"state": "usable", "price": quote.price}
                continue
        report[provider] = {"state": reason, "price": None}
    return report
