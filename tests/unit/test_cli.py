import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from agent_capability_scanner import __version__
from agent_capability_scanner.cli import app

runner = CliRunner()
APPS = Path(__file__).parents[2] / "evals" / "fixtures" / "apps"


def test_version_command() -> None:
    result = runner.invoke(app, ["version"])
    assert result.exit_code == 0
    assert result.stdout.strip() == __version__


def test_graph_prints_json() -> None:
    result = runner.invoke(app, ["graph", str(APPS / "app_04")])
    assert result.exit_code == 0
    graph = json.loads(result.stdout)
    assert graph["schema"] == "agent-capability-scanner/graph/1"
    assert [tool["name"] for tool in graph["tools"]] == ["run_command"]


def test_graph_writes_to_a_file(tmp_path: Path) -> None:
    target = tmp_path / "graph.json"
    result = runner.invoke(app, ["graph", str(APPS / "app_06"), "--output", str(target)])
    assert result.exit_code == 0
    assert result.stdout == ""
    assert json.loads(target.read_text())["model_contexts"][0]["api"] == "mcp.server"


def test_graph_rejects_a_missing_path(tmp_path: Path) -> None:
    result = runner.invoke(app, ["graph", str(tmp_path / "nothing")])
    assert result.exit_code != 0


@pytest.mark.parametrize(("command", "key"), [("graph", "tools"), ("scan", "findings")])
def test_output_does_not_depend_on_hash_order(command: str, key: str) -> None:
    def run(seed: str) -> str:
        env = {**os.environ, "PYTHONHASHSEED": seed}
        line = [sys.executable, "-m", "agent_capability_scanner", command, str(APPS)]
        done = subprocess.run(line, capture_output=True, text=True, env=env, check=False)  # noqa: S603
        return done.stdout

    first = run("1")
    assert first == run("2")
    assert json.loads(first)[key]


def test_scan_exits_1_with_findings() -> None:
    result = runner.invoke(app, ["scan", str(APPS / "app_07")])
    assert result.exit_code == 1
    found = json.loads(result.stdout)
    assert found["schema"] == "agent-capability-scanner/findings/1"
    assert [f["tool"] for f in found["findings"]] == ["send_email"]
    assert "findings: 1, limited by code: 0, not checked: 0" in result.stderr


def test_scan_exits_0_without_findings() -> None:
    result = runner.invoke(app, ["scan", str(APPS / "app_14")])
    assert result.exit_code == 0
    assert json.loads(result.stdout)["findings"] == []


def test_scan_can_report_findings_and_exit_0() -> None:
    result = runner.invoke(app, ["scan", str(APPS / "app_07"), "--exit-zero"])
    assert result.exit_code == 0
    assert json.loads(result.stdout)["findings"]


def test_scan_writes_sarif_with_paths_from_the_working_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(APPS.parents[2])
    target = tmp_path / "out.sarif"
    result = runner.invoke(
        app, ["scan", "evals/fixtures/apps/app_07", "--format", "sarif", "-o", str(target)]
    )
    assert result.exit_code == 1
    assert result.stdout == ""
    entry = json.loads(target.read_text())["runs"][0]["results"][0]
    place = entry["locations"][0]["physicalLocation"]["artifactLocation"]
    assert place["uri"] == "evals/fixtures/apps/app_07/app.py"


def test_scan_of_one_file_uses_its_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "a.py").write_text(
        'import logging, os\nlogging.info(os.environ["A_KEY"])\n'
    )
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["scan", "src/a.py", "--format", "sarif"])
    entry = json.loads(result.stdout)["runs"][0]["results"][0]
    assert entry["locations"][0]["physicalLocation"]["artifactLocation"]["uri"] == "src/a.py"


def test_scan_of_a_folder_without_python_is_an_error(tmp_path: Path) -> None:
    result = runner.invoke(app, ["scan", str(tmp_path)])
    assert result.exit_code == 2
    assert "no Python files" in result.stderr


def test_scan_lists_files_it_could_not_read(tmp_path: Path) -> None:
    (tmp_path / "broken.py").write_text("def (:\n")
    result = runner.invoke(app, ["scan", str(tmp_path)])
    assert result.exit_code == 0
    # The file holds no model call that could be seen, so the folder is named as well.
    assert [entry["file"] for entry in json.loads(result.stdout)["not_checked"]] == [
        ".",
        "broken.py",
    ]


def test_scan_writes_a_markdown_report(tmp_path: Path) -> None:
    target = tmp_path / "report.md"
    result = runner.invoke(
        app, ["scan", str(APPS / "app_07"), "--format", "markdown", "-o", str(target)]
    )

    assert result.exit_code == 1
    assert target.read_text().startswith("# Agent capability report")


def _review(tmp_path: Path, **entry: str) -> list[str]:
    path = tmp_path / "review.json"
    found = json.loads(runner.invoke(app, ["scan", str(APPS / "app_07")]).stdout)
    entry = {"id": found["findings"][0]["id"], "verdict": "read"} | entry
    path.write_text(json.dumps({"schema": "agent-capability-scanner/review/1", "reviews": [entry]}))
    return ["scan", str(APPS / "app_07"), "--format", "markdown", "--review", str(path)]


def test_a_review_does_not_change_the_exit_code(tmp_path: Path) -> None:
    result = runner.invoke(
        app, _review(tmp_path, verdict="not_confirmed", reason="only a test calls it")
    )

    assert result.exit_code == 1
    assert "not confirmed: only a test calls it" in result.stdout


@pytest.mark.parametrize(
    ("entry", "message"),
    [
        ({"id": "0000000000000000"}, "not a finding of this scan"),
        ({"verdict": "reproduced", "script": "no.py", "output": "no.txt"}, "no.py"),
    ],
)
def test_a_review_that_does_not_hold_is_an_error(
    tmp_path: Path, entry: dict[str, str], message: str
) -> None:
    result = runner.invoke(app, _review(tmp_path, **entry))

    assert result.exit_code == 2
    assert message in result.stderr


@pytest.mark.parametrize(
    ("printed", "code"),
    [("close_account ran\nREPRODUCED\n", 1), ("NOT REPRODUCED\n", 2), ("", 2)],
)
def test_a_reproduction_needs_an_output_that_says_so(
    tmp_path: Path, printed: str, code: int
) -> None:
    (tmp_path / "r.py").write_text("")
    (tmp_path / "r.txt").write_text(printed)

    result = runner.invoke(
        app, _review(tmp_path, verdict="reproduced", script="r.py", output="r.txt")
    )

    assert result.exit_code == code


def test_a_reproduction_stays_in_the_folder_of_the_review(tmp_path: Path) -> None:
    folder = tmp_path / "review"
    folder.mkdir()
    (tmp_path / "r.py").write_text("")
    (folder / "r.txt").write_text("REPRODUCED\n")

    result = runner.invoke(
        app, _review(folder, verdict="reproduced", script="../r.py", output="r.txt")
    )

    assert result.exit_code == 2
    assert "../r.py" in result.stderr


def test_output_goes_into_a_folder_that_does_not_exist_yet(tmp_path: Path) -> None:
    target = tmp_path / ".acs-review" / "findings.json"

    result = runner.invoke(app, ["scan", str(APPS / "app_07"), "-o", str(target)])

    assert result.exit_code == 1
    assert json.loads(target.read_text())["findings"]


def test_a_review_needs_the_markdown_format(tmp_path: Path) -> None:
    arguments = _review(tmp_path)
    arguments[arguments.index("markdown")] = "json"

    result = runner.invoke(app, arguments)

    assert result.exit_code == 2
    assert "--format markdown" in result.stderr


@pytest.mark.parametrize("link", ["file", "folder", "beside"])
def test_output_does_not_go_through_a_link_the_project_ships(tmp_path: Path, link: str) -> None:
    project, outside = tmp_path / "project", tmp_path / "outside"
    project.mkdir()
    outside.mkdir()
    (project / "agent.py").write_text("x = 1\n")
    (outside / "keep").write_text("mine\n")
    review = project / ".acs-review"
    if link == "folder":
        review.symlink_to(outside)
    else:
        review.mkdir()
        name = "findings.json" if link == "file" else "repro_0123.py"
        (review / name).symlink_to(outside / "keep")

    result = runner.invoke(app, ["scan", str(project), "-o", str(review / "findings.json")])

    assert result.exit_code == 2
    assert "link" in result.stderr
    assert (outside / "keep").read_text() == "mine\n"
    assert not (outside / "findings.json").exists()


def test_a_scan_that_fails_is_not_taken_for_findings(monkeypatch: pytest.MonkeyPatch) -> None:
    def too_deep(*args: object) -> None:
        raise RecursionError("maximum recursion depth exceeded")

    monkeypatch.setattr("agent_capability_scanner.cli.scan_files", too_deep)

    result = runner.invoke(app, ["scan", str(APPS / "app_07")])

    assert result.exit_code == 2
    assert "could not scan" in result.stderr


def test_a_linked_review_folder_is_refused_without_looking_inside(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project, outside = tmp_path / "project", tmp_path / "outside"
    project.mkdir()
    outside.mkdir()
    (project / "agent.py").write_text("x = 1\n")
    (project / ".acs-review").symlink_to(outside)
    listed: list[Path] = []
    real = Path.walk

    def walk(folder: Path, *args: Any, **kwargs: Any) -> Any:
        listed.append(folder)
        return real(folder, *args, **kwargs)

    monkeypatch.setattr(Path, "walk", walk)

    out = project / ".acs-review" / "findings.json"
    result = runner.invoke(app, ["scan", str(project), "-o", str(out)])

    assert result.exit_code == 2
    assert listed == []


def test_code_with_no_model_and_no_tool_is_not_passed_off_as_checked(tmp_path: Path) -> None:
    (tmp_path / "util.py").write_text("def add(a, b):\n    return a + b\n")

    result = runner.invoke(app, ["scan", str(tmp_path)])

    assert result.exit_code == 0
    notes = json.loads(result.stdout)["not_checked"]
    assert [(n["file"], n["line"]) for n in notes] == [(".", 0)]
    assert "no model call or tool was found" in notes[0]["reason"]
