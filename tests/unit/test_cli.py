import json
import os
import subprocess
import sys
from pathlib import Path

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
    assert [entry["file"] for entry in json.loads(result.stdout)["not_checked"]] == ["broken.py"]
