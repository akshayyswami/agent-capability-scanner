from typer.testing import CliRunner

from agent_capability_scanner import __version__
from agent_capability_scanner.cli import app

runner = CliRunner()


def test_version_command() -> None:
    result = runner.invoke(app, ["version"])
    assert result.exit_code == 0
    assert result.stdout.strip() == __version__
