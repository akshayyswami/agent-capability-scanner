"""What a reviewer may say about the findings of a scan.

A reviewer, a person or an agent that read the code, can say how far each finding was
checked. A review cannot remove a finding, change its class or change the exit code: the code
being reviewed may try to talk the reviewer out of a finding.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping
from dataclasses import dataclass
from typing import Any

SCHEMA = "agent-capability-scanner/review/1"
REPRODUCED = "reproduced"
READ = "read"
NOT_CONFIRMED = "not_confirmed"
VERDICTS = (REPRODUCED, READ, NOT_CONFIRMED)
FIELDS = ("id", "verdict", "reason", "script", "output")


class ReviewError(ValueError):
    """The review file does not fit this scan."""


@dataclass(frozen=True)
class Review:
    verdict: str
    reason: str = ""
    # The reproduction and what it printed, as paths next to the review file.
    script: str = ""
    output: str = ""


def parse(data: object, known: Collection[str]) -> dict[str, Review]:
    """The reviews by finding id. `known` are the ids of the scan the report is made from."""
    if not isinstance(data, Mapping):
        raise ReviewError("a review file holds an object")
    if data.get("schema") != SCHEMA:
        raise ReviewError(f"the schema of a review file is {SCHEMA}")
    entries = data.get("reviews")
    if not isinstance(entries, list):
        raise ReviewError("`reviews` is a list")
    found: dict[str, Review] = {}
    for entry in entries:
        key, review = _entry(entry, known)
        if key in found:
            raise ReviewError(f"{key} is reviewed twice")
        found[key] = review
    return found


def _entry(entry: Any, known: Collection[str]) -> tuple[str, Review]:
    if not isinstance(entry, Mapping):
        raise ReviewError("each entry of `reviews` is an object")
    for name, value in entry.items():
        if name not in FIELDS:
            raise ReviewError(f"`{name}` is not a field of a review")
        if not isinstance(value, str):
            raise ReviewError(f"`{name}` is text")
    values = {name: entry.get(name, "").strip() for name in FIELDS}
    key, verdict = values["id"], values["verdict"]
    if key not in known:
        raise ReviewError(f"{key} is not a finding of this scan; scan again and review that")
    if verdict not in VERDICTS:
        raise ReviewError(f"{key}: the verdict is one of {', '.join(VERDICTS)}")
    if verdict == NOT_CONFIRMED and not values["reason"]:
        raise ReviewError(f"{key}: {NOT_CONFIRMED} needs a reason")
    if verdict == REPRODUCED:
        for name in ("script", "output"):
            if not values[name]:
                raise ReviewError(f"{key}: {REPRODUCED} needs the {name} of the reproduction")
    return key, Review(verdict, values["reason"], values["script"], values["output"])
