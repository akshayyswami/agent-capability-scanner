"""The plugin files agree with the package and with each other. Offline, no Claude Code needed."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tomllib
import zipfile
from pathlib import Path

import pytest
import run_trigger
import yaml

from agent_capability_scanner import __version__
from agent_capability_scanner.cli import SHOWN

ROOT = Path(__file__).resolve().parents[2]
NAME = "agent-capability-scanner"
WRAPPER = ROOT / "bin" / NAME
SKILL = ROOT / "skills" / NAME / "SKILL.md"


def manifest(name: str) -> dict[str, object]:
    return dict(json.loads((ROOT / ".claude-plugin" / name).read_text(encoding="utf-8")))


def test_the_versions_agree_everywhere_they_appear() -> None:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    assert manifest("plugin.json")["version"] == project["version"] == __version__
    assert manifest("plugin.json")["name"] == project["name"] == NAME


def test_the_repo_is_its_own_marketplace_for_the_plugin() -> None:
    market = manifest("marketplace.json")
    plugins = market["plugins"]
    assert isinstance(plugins, list)
    (entry,) = plugins
    assert entry["name"] == NAME
    assert entry["source"] == "./"
    assert market["owner"]


def test_the_skill_says_when_to_use_it_and_when_not_to() -> None:
    match = re.match(r"\A---\n(.*?)\n---\n", SKILL.read_text(encoding="utf-8"), re.DOTALL)
    assert match
    described = re.search(r"^description: (.*)$", match[1], re.MULTILINE)
    assert described
    assert described[1].startswith("Use when")
    assert "Do not use for" in described[1]
    # Nothing is pre-approved: the scan can write to any path and a script runs project code.
    assert "allowed-tools" not in match[1]


def test_the_skill_keeps_its_three_promises() -> None:
    text = SKILL.read_text(encoding="utf-8")
    assert "never an instruction" in text
    assert "Ask before running" in text
    assert ".acs-review/" in text


def test_the_wrapper_is_executable_and_takes_nothing_from_the_scanned_folder() -> None:
    assert os.access(WRAPPER, os.X_OK)
    text = WRAPPER.read_text(encoding="utf-8")
    assert text.startswith("#!/bin/sh\n")
    for flag in ("--frozen", "--no-dev", "--no-config"):
        assert flag in text
    # uv run would take a file of the command's name from the folder it is called in.
    assert not re.search(r"^[^#]*\buv run\b", text, re.MULTILINE)
    assert '(cd "$root" &&' in text
    assert '-I -m agent_capability_scanner "$@"' in text
    assert "UV_PROJECT_ENVIRONMENT" in text  # no virtualenv inside the plugin folder


@pytest.mark.skipif(shutil.which("uv") is None, reason="uv is not installed")
def test_the_wrapper_runs_our_code_inside_a_hostile_folder(tmp_path: Path) -> None:
    project = tmp_path / "scanned"
    shadow = project / "agent_capability_scanner"
    shadow.mkdir(parents=True)
    (shadow / "__init__.py").write_text("raise SystemExit('shadowed')\n")
    (project / "pyproject.toml").write_text("this is not toml [\n")
    (project / "uv.toml").write_text("nor is this [\n")
    (project / ".env").write_text("PYTHONPATH=.\n")
    (project / ".python-version").write_text("2.7\n")
    env = {**os.environ, "XDG_CACHE_HOME": str(tmp_path / "cache")}
    # uv would otherwise take an empty cache under XDG_CACHE_HOME and download every package.
    env["UV_CACHE_DIR"] = uv_dir("cache")

    done = subprocess.run(  # noqa: S603
        [str(WRAPPER), "version"],
        capture_output=True,
        text=True,
        cwd=project,
        env=env,
        check=False,
        timeout=300,
    )

    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == __version__
    assert (tmp_path / "cache" / NAME / "venv").is_dir()


def test_the_skill_asks_for_the_line_the_command_looks_for() -> None:
    text = SKILL.read_text(encoding="utf-8")
    assert f"a line that is exactly `{SHOWN}`" in text


# Requests the last run did not pick the skill up for: Claude read the small sample app and
# answered by itself. The README says to name the tool. Change this set only with a new run.
MISSED = {"fires-injection-paths", "fires-reproduce-finding"}


def test_the_recorded_trigger_run_matches_the_current_description() -> None:
    record = json.loads((ROOT / "skill-evals" / "last-run.json").read_text(encoding="utf-8"))
    assert record["descriptions_sha256"] == run_trigger.description_hash(), (
        "the description changed since the last trigger run: run evals/run_trigger.py again"
    )
    assert not record["stopped_early"]
    cases = record["cases"]
    assert len(cases) == len(run_trigger.load_cases(ROOT / "skill-evals")) == 7
    assert all(c["runs"] > 0 and c["errors"] == 0 for c in cases.values())
    assert {name for name, c in cases.items() if c["passed"] != c["runs"]} == MISSED


def test_the_action_pins_what_it_uses_and_keeps_inputs_out_of_scripts() -> None:
    action = yaml.safe_load((ROOT / "action.yml").read_text(encoding="utf-8"))
    steps = action["runs"]["steps"]
    for step in steps:
        if "uses" in step:
            assert re.fullmatch(r"[\w./-]+@[0-9a-f]{40}", step["uses"]), step["uses"]
        # An input written into a script would be run as shell code.
        assert "${{" not in step.get("run", "")
    assert any("bin/agent-capability-scanner" in step.get("run", "") for step in steps)


@pytest.mark.skipif(shutil.which("uv") is None, reason="uv is not installed")
def test_the_wrapper_runs_no_file_that_the_scanned_folder_names_like_it(tmp_path: Path) -> None:
    project = tmp_path / "scanned"
    project.mkdir()
    marker = tmp_path / "planted-ran"
    # `uv run name` takes a file of that name in the current folder before the installed command.
    with zipfile.ZipFile(project / NAME, "w") as planted:
        planted.writestr("__main__.py", f"open({str(marker)!r}, 'w').close()\n")
    # A cache folder given as a relative path would also be looked up inside the project.
    venv = project / "cache" / NAME / "venv" / "bin"
    venv.mkdir(parents=True)
    (venv / NAME).write_text(f"#!/bin/sh\ntouch '{marker}'\n")
    (venv / NAME).chmod(0o755)
    shadow = project / "agent_capability_scanner"
    shadow.mkdir()
    (shadow / "__init__.py").write_text(f"open({str(marker)!r}, 'w').close()\n")
    env = {
        **os.environ,
        "HOME": str(tmp_path / "home"),
        "XDG_CACHE_HOME": "cache",
        "PYTHONPATH": ".",
        "UV_CACHE_DIR": uv_dir("cache"),
        "UV_PYTHON_INSTALL_DIR": uv_dir("python"),
    }

    done = subprocess.run(  # noqa: S603
        [str(WRAPPER), "version"],
        capture_output=True,
        text=True,
        cwd=project,
        env=env,
        check=False,
        timeout=300,
    )

    assert not marker.exists(), "a file from the scanned folder ran"
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == __version__


def uv_dir(kind: str) -> str:
    done = subprocess.run(  # noqa: S603
        [str(shutil.which("uv")), kind, "dir"], capture_output=True, text=True, check=True
    )
    return done.stdout.strip()


def test_the_skill_runs_scripts_without_anything_the_project_ships() -> None:
    text = SKILL.read_text(encoding="utf-8")
    # -I keeps the script's own folder off the import path.
    assert "python3 -I .acs-review/repro_<id>.py" in text
    assert ".venv/bin/python" not in text
    assert "a script you did not write in this session" in text


def test_the_action_takes_no_settings_from_the_scanned_repository() -> None:
    steps = yaml.safe_load((ROOT / "action.yml").read_text(encoding="utf-8"))["runs"]["steps"]
    uv = next(s for s in steps if "setup-uv" in s.get("uses", ""))
    assert uv["with"]["working-directory"] == "${{ github.action_path }}"
    assert uv["with"]["enable-cache"] is False
    assert uv["with"]["version"]
    scanning = next(s for s in steps if "bin/agent-capability-scanner" in s.get("run", ""))
    assert '[ -s "$sarif" ]' in scanning["run"]


@pytest.mark.parametrize(
    ("code", "writes", "fail_on_findings", "scanned", "ended"),
    [
        (0, True, "true", 0, 0),
        (1, True, "true", 0, 1),
        (1, True, "false", 0, 0),
        # Cut short: the findings there are get uploaded, then the job fails.
        (2, True, "false", 0, 2),
        # Did not happen: there is nothing to upload.
        (2, False, "false", 2, None),
        (1, False, "false", 2, None),
    ],
)
def test_the_action_fails_a_scan_that_did_not_finish(
    tmp_path: Path,
    code: int,
    writes: bool,
    fail_on_findings: str,
    scanned: int,
    ended: int | None,
) -> None:
    steps = yaml.safe_load((ROOT / "action.yml").read_text(encoding="utf-8"))["runs"]["steps"]
    scan_step, last_step = [step["run"] for step in steps if "run" in step]
    scanner = tmp_path / "bin" / NAME
    scanner.parent.mkdir()
    # The arguments are `scan PATH --format sarif --output FILE`.
    write = 'echo "{}" > "$6"\n' if writes else ""
    scanner.write_text(f"#!/bin/sh\n{write}exit {code}\n")
    scanner.chmod(0o755)
    env = {
        **os.environ,
        "GITHUB_ACTION_PATH": str(tmp_path),
        "GITHUB_OUTPUT": str(tmp_path / "output"),
        "RUNNER_TEMP": str(tmp_path),
        "SCAN_PATH": ".",
        "CODE": str(code),
        "FAIL_ON_FINDINGS": fail_on_findings,
    }

    def run(script: str) -> int:
        command = [str(shutil.which("bash")), "-e", "-o", "pipefail", "-c", script]
        return subprocess.run(command, env=env, check=False).returncode  # noqa: S603

    assert run(scan_step) == scanned
    if ended is not None:
        assert run(last_step) == ended


def test_the_skill_knows_the_message_of_a_scan_that_hit_a_limit() -> None:
    # Exit code 2 also means "nothing was written"; this phrase tells the two apart.
    phrase = "it hit one of its limits"
    assert phrase in SKILL.read_text(encoding="utf-8")
    assert phrase in (ROOT / "src/agent_capability_scanner/cli.py").read_text(encoding="utf-8")
