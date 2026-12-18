"""The eval fails when a planted tool is not listed or a clean twin is."""

from __future__ import annotations

from pathlib import Path

import pytest
from unregistered import figures


def test_every_planted_tool_is_listed_and_no_twin_is() -> None:
    measured, problems = figures.measure_unregistered()

    assert problems == []
    assert measured["labels"] == measured["listed"] == measured["shape_right"]
    assert measured["missed"] == measured["false_listings"] == measured["twins_listed"] == 0
    assert measured["apps"] == int(str(measured["planted_apps"])) + int(str(measured["twin_apps"]))


def test_a_tool_that_is_not_listed_is_a_problem(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(figures, "listed", lambda folder: set())

    measured, problems = figures.measure_unregistered()

    assert measured["missed"] == measured["labels"]
    assert len(problems) == measured["labels"]
    assert all("is not listed" in problem for problem in problems)


def test_a_twin_that_is_listed_is_a_problem(monkeypatch: pytest.MonkeyPatch) -> None:
    _, twins = figures.load()
    real = figures.listed

    def with_noise(folder: Path) -> set[tuple[str, str]]:
        found = real(folder)
        return found | {("Invented", "class")} if folder.name in twins else found

    monkeypatch.setattr(figures, "listed", with_noise)

    measured, problems = figures.measure_unregistered()

    assert measured["twins_listed"] == len(twins)
    assert len(problems) == len(twins)
    assert all("which is not labeled" in problem for problem in problems)


def test_a_tool_listed_as_another_shape_is_not_counted_as_right(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    real = figures.listed
    monkeypatch.setattr(
        figures, "listed", lambda folder: {(name, "schema") for name, _ in real(folder)}
    )

    measured, problems = figures.measure_unregistered()

    tools, _ = figures.load()
    assert measured["shape_right"] == sum(1 for tool in tools if tool.shape == "schema")
    assert measured["listed"] == measured["labels"]
    assert any("listed as another shape" in problem for problem in problems)


def test_the_labels_must_name_every_app_folder(tmp_path: Path) -> None:
    (tmp_path / "app_99").mkdir()

    measured, problems = figures.measure_unregistered(tmp_path)

    assert measured == {}
    assert problems == ["unregistered: app folders and labels do not list the same apps"]
