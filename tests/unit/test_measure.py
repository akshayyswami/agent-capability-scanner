"""The eval fails when the scanner misses a planted fault or flags a clean twin."""

from __future__ import annotations

import measure
import pytest
from harness.labels import load

CORPUS = load()
EXACT = [
    {
        "app": fault.app,
        "category": fault.category,
        "guard": fault.guard,
        "sink": f"{fault.sink_file}:{fault.sink_function}",
    }
    for fault in CORPUS.faults
]


def scored(
    monkeypatch: pytest.MonkeyPatch, rows: list[dict[str, str]]
) -> tuple[dict[str, object], list[str]]:
    monkeypatch.setattr(measure, "scan_corpus", lambda: (rows, {}))
    return measure.scanner(CORPUS)


def test_exact_findings_are_no_problem(monkeypatch: pytest.MonkeyPatch) -> None:
    figures, problems = scored(monkeypatch, EXACT)
    assert problems == []
    assert figures["guard_class_right"] == figures["function_right"] == len(EXACT)


def test_a_missed_fault_is_a_problem(monkeypatch: pytest.MonkeyPatch) -> None:
    figures, problems = scored(monkeypatch, EXACT[1:])
    assert len(problems) == 1
    assert "misses it" in problems[0]
    assert figures["false_negatives"] == 1


def test_a_finding_on_a_clean_twin_is_a_problem(monkeypatch: pytest.MonkeyPatch) -> None:
    extra = EXACT[0] | {"app": CORPUS.clean[0], "category": "action"}
    figures, problems = scored(monkeypatch, [*EXACT, extra])
    assert problems == [f"{CORPUS.clean[0]}: false action finding"]
    assert figures["false_positives"] == 1


def test_a_wrong_guard_class_is_a_problem(monkeypatch: pytest.MonkeyPatch) -> None:
    other = "unguarded" if EXACT[0]["guard"] == "prompt-only" else "prompt-only"
    figures, problems = scored(monkeypatch, [EXACT[0] | {"guard": other}, *EXACT[1:]])
    assert len(problems) == 1
    assert "wrong guard class" in problems[0]
    assert figures["guard_class_right"] == len(EXACT) - 1
