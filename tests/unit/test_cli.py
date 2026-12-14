import json
import os
import subprocess
import sys
from pathlib import Path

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


def test_the_graph_does_not_depend_on_hash_order() -> None:
    def run(seed: str) -> str:
        env = {**os.environ, "PYTHONHASHSEED": seed}
        command = [sys.executable, "-m", "agent_capability_scanner", "graph", str(APPS)]
        done = subprocess.run(command, capture_output=True, text=True, env=env, check=True)  # noqa: S603
        return done.stdout

    first = run("1")
    assert first == run("2")
    assert json.loads(first)["tools"]
