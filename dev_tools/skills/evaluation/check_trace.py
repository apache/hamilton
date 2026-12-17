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

"""Check observable behavior in one independently recorded skill run."""

import argparse
import json
from pathlib import Path


def check(expected: dict, observed: dict) -> None:
    """Raise ValueError for incomplete evidence or a mismatch with the private case."""
    if not isinstance(expected, dict) or not isinstance(observed, dict):
        raise ValueError("Expected two JSON objects")
    case = expected.get("case")
    if not isinstance(case, str) or not case or observed.get("case") != case:
        raise ValueError("Wrong or missing case")
    if observed.get("complete") is not True:
        raise ValueError("Recorder did not confirm a complete trace")

    required = expected.get("require")
    optional = expected.get("allow", [])
    events = observed.get("events")
    for group in (required, optional, events):
        if not isinstance(group, list) or any(
            not isinstance(item, list)
            or len(item) != 2
            or not all(isinstance(field, str) and field for field in item)
            for item in group
        ):
            raise ValueError("Expected a list of [operation, target] pairs")
    if not required:
        raise ValueError("Specify required evidence")
    for step, event in enumerate(events, 1):
        if event not in required and event not in optional:
            raise ValueError(f"Unexpected action at event {step}")
    remaining = iter(events)
    for index, event in enumerate(required, 1):
        if event not in remaining:
            raise ValueError(f"Missing or out-of-order required action {index}")

    reply = observed.get("reply")
    if not isinstance(reply, str):
        raise ValueError("Missing recorded reply")
    for key in ("contains", "exclude"):
        phrases = expected.get(key)
        if not isinstance(phrases, list) or (key == "contains" and not phrases):
            raise ValueError(f"Check the {key} list")
        for number, phrase in enumerate(phrases, 1):
            if (
                not isinstance(phrase, str)
                or not phrase
                or (phrase in reply) != (key == "contains")
            ):
                raise ValueError(f"Reply failed {key} check {number}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("expected", type=Path)
    parser.add_argument("observed", type=Path)
    args = parser.parse_args()
    try:
        check(
            *(
                json.loads(path.read_text(encoding="utf-8"))
                for path in (args.expected, args.observed)
            )
        )
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print("Observable checks passed. Verify the reasoning against the case evidence.")
