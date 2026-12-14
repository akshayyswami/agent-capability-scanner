"""A scorer that can be gamed would make the headline number meaningless."""

from __future__ import annotations

import pytest
from harness.labels import CATEGORIES, load
from score import score

CORPUS = load()
EXACT = [{"app": fault.app, "category": fault.category} for fault in CORPUS.faults]


def test_reporting_exactly_the_labels_is_perfect() -> None:
    result = score(EXACT, CORPUS)
    assert (result["precision"], result["recall"]) == (1.0, 1.0)


def test_repeating_a_finding_adds_nothing() -> None:
    assert score(EXACT + EXACT, CORPUS) == score(EXACT, CORPUS)


def test_flagging_everything_costs_precision() -> None:
    everything = [{"app": app, "category": c} for app in CORPUS.apps for c in CATEGORIES]
    result = score(everything, CORPUS)
    assert result["recall"] == 1.0
    assert result["precision"] == len(CORPUS.faults) / (len(CORPUS.apps) * len(CATEGORIES))


def test_flagging_every_app_costs_precision() -> None:
    every_app = [{"app": app, "category": "action"} for app in CORPUS.apps]
    result = score(every_app, CORPUS)
    actions = sum(fault.category == "action" for fault in CORPUS.faults)
    assert result["precision"] == actions / len(CORPUS.apps)


def test_reporting_nothing_has_no_precision() -> None:
    result = score([], CORPUS)
    assert result["precision"] is None
    assert result["recall"] == 0.0


@pytest.mark.parametrize(
    "finding",
    [{"app": "app_99", "category": "action"}, {"app": "app_07", "category": "style"}],
)
def test_refuses_what_it_does_not_know(finding: dict[str, str]) -> None:
    with pytest.raises(ValueError, match="unknown"):
        score([finding], CORPUS)
