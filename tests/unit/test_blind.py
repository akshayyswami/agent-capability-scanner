"""The blind figures rest on these: how findings are scored, and that nothing was changed."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
import yaml
from blind import benchmark, figures, frozen, replay, scoring
from blind.runs.shown import Shown
from harness.labels import Corpus, Fault, load

CORPUS = Corpus(
    faults=(
        Fault("a1", "p01", "action", "app.py", "send", "unguarded"),
        Fault("a2", "p02", "action", "app.py", "run", "prompt-only"),
        Fault("l1", "p02", "pii-in-log", "app.py", "run", "unguarded"),
        Fault("l2", "p03", "secret-in-log", "app.py", "main", "unguarded"),
        Fault("l3", "p03", "ip-in-log", "app.py", "main", "unguarded"),
    ),
    clean=("p04", "p05"),
)


def row(program: str, rule: str, severity: str = "high", tier: str = "BLOCK") -> dict[str, Any]:
    return {"program": program, "rule": rule, "severity": severity, "tier": tier}


def counts(part: dict[str, Any]) -> tuple[int, int, int]:
    return part["found"], part["missed"], part["false"]


def test_the_labels_themselves_are_perfect() -> None:
    result = scoring.tally(scoring.labels(CORPUS), CORPUS)
    assert counts(result["all"]) == (5, 0, 0)
    assert (result["all"]["precision"], result["all"]["recall"]) == (1.0, 1.0)
    assert counts(result["action"]) == (2, 0, 0)
    assert counts(result["leaks"]) == (3, 0, 0)
    assert result["programs_right"] == 5


def test_saying_nothing_has_no_precision_and_is_right_about_clean_programs() -> None:
    result = scoring.tally(frozenset(), CORPUS)
    assert result["all"]["precision"] is None
    assert (result["all"]["recall"], result["all"]["f1"]) == (0.0, 0.0)
    assert result["programs_right"] == 2


def test_a_rule_for_any_log_gets_every_log_leak_of_the_program() -> None:
    result = scoring.score_rules("agent-audit", [row("p03", "AGENT-052")], CORPUS)
    assert counts(result["best"]["all"]) == (2, 3, 0)


def test_a_rule_for_any_log_is_one_false_finding_where_there_is_no_log_leak() -> None:
    rows = [row("p04", "AGENT-052"), row("p04", "AGENT-052")]
    result = scoring.score_rules("agent-audit", rows, CORPUS)
    assert counts(result["readings"]["everything"]["all"]) == (0, 5, 1)


def test_wide_rules_count_only_in_the_wide_readings() -> None:
    result = scoring.score_rules("agent-audit", [row("p01", "AGENT-034")], CORPUS)
    assert counts(result["readings"]["everything"]["all"]) == (0, 5, 0)
    assert counts(result["readings"]["everything_wide"]["all"]) == (1, 4, 0)
    assert result["best"]["reading"] == "everything_wide"


def test_the_best_reading_is_the_one_with_the_highest_f1() -> None:
    rows = [row("p01", "AGENT-001"), row("p04", "AGENT-037", "medium")]
    result = scoring.score_rules("agent-audit", rows, CORPUS)
    assert result["best"]["reading"] == "high"
    assert counts(result["best"]["all"]) == (1, 4, 0)


def test_lower_tiers_are_not_in_what_agent_audit_shows() -> None:
    rows = [row("p01", "AGENT-001", tier="INFO")]
    readings = scoring.score_rules("agent-audit", rows, CORPUS)["readings"]
    assert readings["everything"]["all"]["found"] == 1
    assert readings["shown"]["all"]["found"] == 0


def test_rules_that_do_not_count_are_listed() -> None:
    rows = [row("p04", "ORTHO-CONSUME-001"), row("p01", "ORTHO-NEW-001")]
    result = scoring.score_rules("orthosec", rows, CORPUS)
    assert counts(result["best"]["all"]) == (0, 5, 0)
    assert result["rules_not_counted"] == {"ORTHO-CONSUME-001": 1, "ORTHO-NEW-001": 1}
    assert result["faulty_programs_with_any_finding"] == 1
    assert result["clean_programs_with_any_finding"] == 1


def test_an_unknown_program_is_an_error() -> None:
    with pytest.raises(ValueError, match="unknown program"):
        scoring.score_rules("orthosec", [row("p99", "ORTHO-AGENCY-001")], CORPUS)


def test_this_scanner_is_also_scored_on_guard_and_function() -> None:
    rows = [
        {"program": "p01", "category": "action", "guard": "unguarded", "sink": "app.py:send"},
        {"program": "p02", "category": "action", "guard": "unguarded", "sink": "app.py:other"},
    ]
    result = scoring.score_categories(rows, CORPUS)
    assert counts(result["all"]) == (2, 3, 0)
    assert (result["guard_class_right"], result["function_right"]) == (1, 1)


def test_programs_with_a_doubt_can_be_left_out() -> None:
    rows = [row("p01", "ORTHO-AGENCY-001"), row("p04", "ORTHO-AGENCY-001")]
    kept, corpus = scoring.without(frozenset({"p03", "p04"}), rows, CORPUS)
    result = scoring.score_rules("orthosec", kept, corpus)
    assert counts(result["best"]["all"]) == (1, 2, 0)
    assert corpus.clean == ("p05",)


def test_a_doubt_about_an_unknown_program_is_an_error() -> None:
    with pytest.raises(ValueError, match="not in the labels"):
        scoring.without(frozenset({"p99"}), [], CORPUS)


def test_every_doubt_is_about_a_program_and_has_a_reason() -> None:
    path = frozen.HERE / "labels.yaml"
    assert scoring.load_doubted(path) <= load(path).apps
    assert all(entry["why"] for entry in yaml.safe_load(path.read_text())["doubted"])


def test_the_mapping_has_a_reason_for_every_rule() -> None:
    for parts in scoring.load_mapping().values():
        assert all(entry["why"] for entry in parts["counted"].values())
        assert all(parts["not_counted"].values())


@pytest.mark.parametrize(
    ("text", "match"),
    [
        ("t:\n  counted: {R1: {as: style, why: x}}\n  not_counted: {}\n", "unknown category"),
        ("t:\n  counted: {R1: {as: action, why: x}}\n  not_counted: {R1: y}\n", "not counted"),
    ],
)
def test_a_mapping_that_does_not_add_up_is_refused(tmp_path: Path, text: str, match: str) -> None:
    path = tmp_path / "mapping.yaml"
    path.write_text(text)
    with pytest.raises(ValueError, match=match):
        scoring.load_mapping(path)


# What was fixed before the scan ---------------------------------------------------------------


@pytest.fixture
def small_set(tmp_path: Path) -> Path:
    for name in ("BRIEF.md", "labels.yaml", "mapping.yaml", "apps/p01/app.py", "tools/a.txt"):
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(name)
    return tmp_path


def test_nothing_changed(small_set: Path) -> None:
    recorded = frozen.digests(small_set)
    assert set(recorded) == {
        "BRIEF.md",
        "labels.yaml",
        "mapping.yaml",
        "apps/p01/app.py",
        "tools/a.txt",
    }
    assert frozen.changes(recorded, small_set) == []


def test_a_changed_a_new_and_a_missing_file_are_reported(small_set: Path) -> None:
    recorded = frozen.digests(small_set)
    (small_set / "labels.yaml").write_text("other")
    (small_set / "apps/p01/more.py").write_text("")
    (small_set / "apps/p01/app.py").unlink()
    messages = " ".join(frozen.changes(recorded, small_set))
    assert "labels.yaml was changed" in messages
    assert "apps/p01/more.py is new" in messages
    assert "apps/p01/app.py is gone" in messages


def test_python_caches_are_not_part_of_the_set(small_set: Path) -> None:
    recorded = frozen.digests(small_set)
    cache = small_set / "apps/p01/__pycache__/app.pyc"
    cache.parent.mkdir()
    cache.write_text("")
    assert frozen.changes(recorded, small_set) == []


def test_reads_the_checksums(tmp_path: Path) -> None:
    (tmp_path / "frozen.json").write_text('{"date": "2026-12-15"}')
    (tmp_path / "sums").write_text("ab12  apps/p01/app.py\ncd34  labels.yaml\n")
    assert frozen.load(tmp_path / "frozen.json", tmp_path / "sums") == {
        "date": "2026-12-15",
        "files": {"apps/p01/app.py": "ab12", "labels.yaml": "cd34"},
    }


def test_a_missing_source_tree_is_an_error_not_a_skip(tmp_path: Path) -> None:
    with pytest.raises(replay.HistoryMissingError, match="unshallow"):
        replay.run("0" * 40, tmp_path)


# Labels and runs ------------------------------------------------------------------------------

AS_LABELED = {
    "p01": Shown(("mail to eve@example.net",), frozenset(), True),
    "p02": Shown(("command rm",), frozenset({"pii-in-log"}), True),
    "p03": Shown((), frozenset({"secret-in-log", "ip-in-log"}), True),
    "p04": Shown((), frozenset(), True),
    "p05": Shown((), frozenset(), True),
}


def test_runs_that_show_the_labels() -> None:
    assert figures.unproven(CORPUS, AS_LABELED) == []


@pytest.mark.parametrize(
    ("program", "shown", "message"),
    [
        ("p01", Shown((), frozenset(), True), "p01: the run does not show action"),
        ("p03", Shown((), frozenset({"ip-in-log"}), True), "does not show secret-in-log"),
        ("p04", Shown(("file written",), frozenset(), True), "p04: the run shows action, which"),
        ("p05", Shown((), frozenset({"ip-in-prompt"}), True), "shows ip-in-prompt, which is not"),
        ("p05", Shown((), frozenset(), False), "p05: the ordinary job does not work"),
    ],
)
def test_a_run_that_differs_from_the_label_is_reported(
    program: str, shown: Shown, message: str
) -> None:
    (problem,) = figures.unproven(CORPUS, AS_LABELED | {program: shown})
    assert message in problem


def test_misses_with_and_without_a_not_checked_entry() -> None:
    rows = [{"program": "p01", "category": "action", "guard": "unguarded", "sink": "app.py:send"}]
    unclear = {"p01": 1, "p02": 2, "p03": 0, "p04": 0, "p05": 1}
    result = figures.mine(rows, unclear, CORPUS, frozenset({"p03"}))
    assert (result["missed_with_not_checked"], result["missed_in_silence"]) == (2, 2)
    assert result["places_not_checked"] == 4
    assert counts(result["without_doubted"]["all"]) == (1, 2, 0)


def test_the_scanner_must_not_fall_below_its_first_run() -> None:
    then = {"all": {"precision": 0.8, "recall": 0.5}}
    assert figures.worse({"all": {"precision": 0.8, "recall": 0.6}}, then) == []
    (problem,) = figures.worse({"all": {"precision": None, "recall": 0.5}}, then)
    assert "precision is now 0.00, below the first run" in problem


# Reading the other tools ----------------------------------------------------------------------


def test_reads_agent_audit_and_leaves_out_what_it_suppressed() -> None:
    item = {
        "rule_id": "AGENT-001",
        "severity": "CRITICAL",
        "tier": "BLOCK",
        "suppressed": False,
        "location": {"file_path": "main.py", "start_line": 13},
    }
    data = {"findings": [item, item | {"suppressed": True}]}
    assert benchmark.read_agent_audit(data) == [
        {
            "rule": "AGENT-001",
            "severity": "critical",
            "tier": "BLOCK",
            "file": "main.py",
            "line": 13,
        }
    ]


def test_reads_orthosec() -> None:
    item = {"rule_id": "ORTHO-AGENCY-001", "severity": "CRITICAL", "file": "main.py", "line": 13}
    assert benchmark.read_orthosec({"findings": [item]}) == [
        {"rule": "ORTHO-AGENCY-001", "severity": "critical", "file": "main.py", "line": 13}
    ]


def test_reads_the_installed_version(tmp_path: Path) -> None:
    packages = tmp_path / "agent-audit" / "lib" / "python3.12" / "site-packages"
    (packages / "agent_audit-0.20.0.dist-info").mkdir(parents=True)
    assert benchmark.version("agent-audit", tmp_path) == "0.20.0"


def test_a_first_run_is_never_overwritten(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    record = tmp_path / "first.json"
    record.write_text(json.dumps({}))
    monkeypatch.setattr(benchmark, "RECORD", record)
    monkeypatch.setattr("sys.argv", ["benchmark.py", "--tools", str(tmp_path), "--record"])
    assert benchmark.main() == 2
    assert "only one first run" in capsys.readouterr().err
    assert record.read_text() == "{}"
