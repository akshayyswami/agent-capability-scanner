"""The review file: what a reviewer may say about a finding, and what is refused."""

from __future__ import annotations

from typing import Any

import pytest

from agent_capability_scanner.core.review import SCHEMA, Review, ReviewError, parse

KNOWN = {"aaaa", "bbbb"}


def file(*entries: dict[str, Any]) -> dict[str, Any]:
    return {"schema": SCHEMA, "reviews": list(entries)}


def test_the_three_verdicts_are_read() -> None:
    reviews = parse(
        file(
            {"id": "aaaa", "verdict": "read"},
            {"id": "bbbb", "verdict": "not_confirmed", "reason": "the branch cannot be reached"},
        ),
        KNOWN,
    )

    assert reviews == {
        "aaaa": Review("read"),
        "bbbb": Review("not_confirmed", reason="the branch cannot be reached"),
    }


def test_a_reproduction_names_its_script_and_output() -> None:
    entry = {"id": "aaaa", "verdict": "reproduced", "script": "r.py", "output": "r.txt"}

    assert parse(file(entry), KNOWN)["aaaa"] == Review("reproduced", script="r.py", output="r.txt")


@pytest.mark.parametrize(
    ("data", "message"),
    [
        ([], "an object"),
        ({"schema": "other/1", "reviews": []}, "schema"),
        ({"schema": SCHEMA}, "reviews"),
        (file({"id": "cccc", "verdict": "read"}), "cccc is not a finding of this scan"),
        (file({"id": "aaaa", "verdict": "false_positive"}), "verdict"),
        (file({"id": "aaaa", "verdict": "not_confirmed"}), "reason"),
        (file({"id": "aaaa", "verdict": "not_confirmed", "reason": "  "}), "reason"),
        (file({"id": "aaaa", "verdict": "reproduced", "script": "r.py"}), "output"),
        (file({"id": "aaaa", "verdict": "read", "guard": "guarded"}), "guard"),
        (file({"id": "aaaa", "verdict": "read"}, {"id": "aaaa", "verdict": "read"}), "twice"),
        (file({"id": "aaaa", "verdict": "read", "reason": 3}), "text"),
    ],
)
def test_what_does_not_fit_is_refused(data: Any, message: str) -> None:
    with pytest.raises(ReviewError, match=message):
        parse(data, KNOWN)
