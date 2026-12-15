"""Run the three scanners on the blind set, once, and record what they said.

    uv run python evals/blind/benchmark.py --tools DIR --record    the first run; only once
    uv run python evals/blind/benchmark.py --tools DIR --compare   run again, compare with it

DIR holds one virtual environment per scanner, `agent-audit` and `orthosec`, made from the
pinned files in `tools/`. Each program is copied to a folder with a neutral name and scanned as
a project of its own. The scanners get an empty environment and home folder and, through the
macOS sandbox, no network. On other systems pass --no-sandbox and block the network yourself.
"""

from __future__ import annotations

import argparse
import json
import platform
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from blind import frozen, replay

APPS = frozen.HERE / "apps"
RECORD = frozen.HERE.parent / "baseline" / "blind-first-run.json"
SANDBOX = Path("/usr/bin/sandbox-exec")
OURS = "agent-capability-scanner"

COMMANDS = {
    "agent-audit": ["scan", ".", "--format", "json", "--output", "{out}"],
    "orthosec": ["scan", ".", "--no-exec", "--no-report", "--json", "{out}"],
}


def read_agent_audit(data: dict[str, Any]) -> list[dict[str, Any]]:
    """Its findings without the texts. Suppressed ones are left out, as in its own output."""
    return [
        {
            "rule": item["rule_id"],
            "severity": item["severity"].lower(),
            "tier": item["tier"],
            "file": item["location"]["file_path"],
            "line": item["location"]["start_line"],
        }
        for item in data["findings"]
        if not item["suppressed"]
    ]


def read_orthosec(data: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        {
            "rule": item["rule_id"],
            "severity": item["severity"].lower(),
            "file": item["file"],
            "line": item["line"],
        }
        for item in data["findings"]
    ]


READERS: dict[str, Callable[[dict[str, Any]], list[dict[str, Any]]]] = {
    "agent-audit": read_agent_audit,
    "orthosec": read_orthosec,
}


def version(tool: str, tools: Path) -> str:
    """The version that is installed in the environment of a tool."""
    name = tool.replace("-", "_")
    (info,) = (tools / tool).glob(f"lib/python*/site-packages/{name}-*.dist-info")
    return info.name.removeprefix(f"{name}-").removesuffix(".dist-info")


def boxed(command: list[str], work: Path, sandbox: bool) -> list[str]:
    """The command without network, and with writes limited to its own folder."""
    if not sandbox:
        return command
    rules = (
        "(version 1)(allow default)(deny network*)(deny file-write*)"
        f'(allow file-write* (subpath "{work}") (literal "/dev/null"))'
    )
    return [str(SANDBOX), "-p", rules, *command]


def scan(tool: str, tools: Path, program: Path, sandbox: bool) -> list[dict[str, Any]] | str:
    """One program, one tool: its findings, or why there are none to read."""
    with tempfile.TemporaryDirectory() as folder:
        work = Path(folder).resolve()
        project, home, out = work / "project", work / "home", work / "out.json"
        shutil.copytree(program, project, ignore=shutil.ignore_patterns("__pycache__"))
        home.mkdir()
        binary = (tools / tool / "bin" / tool).absolute()
        command = [str(binary), *(part.format(out=out) for part in COMMANDS[tool])]
        done = subprocess.run(  # noqa: S603
            boxed(command, work, sandbox),
            cwd=project,
            env={"PATH": "/usr/bin:/bin", "HOME": str(home), "TMPDIR": str(home)},
            capture_output=True,
            text=True,
            check=False,
        )
        if not out.is_file():
            return f"exit code {done.returncode}, no output file"
        rows = READERS[tool](json.loads(out.read_text(encoding="utf-8")))
    rows.sort(key=lambda row: (row["file"], row["line"], row["rule"]))
    return [{"program": program.name} | row for row in rows]


def run_all(tools: Path, sandbox: bool) -> dict[str, Any]:
    """Every tool on every program."""
    fixed = frozen.load()
    results: dict[str, Any] = {OURS: replay.run(fixed["scanner"]["tree"], APPS)}
    programs = sorted(p for p in APPS.iterdir() if p.is_dir() and not p.name.startswith("_"))
    for tool in COMMANDS:
        findings: list[dict[str, Any]] = []
        failed: dict[str, str] = {}
        for program in programs:
            said = scan(tool, tools, program, sandbox)
            if isinstance(said, str):
                failed[program.name] = said
            else:
                findings += said
        results[tool] = {"findings": findings, "failed": failed}
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--tools", type=Path, required=True, help="folder with the scanners")
    parser.add_argument("--no-sandbox", action="store_true", help="run without the macOS sandbox")
    what = parser.add_mutually_exclusive_group(required=True)
    what.add_argument("--record", action="store_true", help="write the first run")
    what.add_argument("--compare", action="store_true", help="compare with the first run")
    options = parser.parse_args()

    if options.record and RECORD.exists():
        print(f"{RECORD.name} exists. There is only one first run.", file=sys.stderr)
        return 2
    if not options.no_sandbox and not SANDBOX.exists():
        print("no sandbox-exec here: block the network, then pass --no-sandbox", file=sys.stderr)
        return 2
    fixed = frozen.load()
    if changed := frozen.changes(fixed["files"]):
        print("\n".join(changed), file=sys.stderr)
        return 2
    installed = {tool: version(tool, options.tools) for tool in COMMANDS}
    if installed != fixed["tools"]:
        print(f"expected {fixed['tools']}, found {installed}", file=sys.stderr)
        return 2
    results = run_all(options.tools, not options.no_sandbox)
    if options.compare:
        recorded = json.loads(RECORD.read_text(encoding="utf-8"))["results"]
        different = [tool for tool in results if results[tool] != recorded[tool]]
        print(f"different from the first run: {', '.join(different) or 'none'}")
        return 1 if different else 0
    record = {
        "date": datetime.now(UTC).date().isoformat(),
        "machine": f"{platform.system()} {platform.machine()}, Python {platform.python_version()}",
        "scanner": fixed["scanner"],
        "tools": installed,
        "commands": {tool: " ".join([tool, *COMMANDS[tool]]) for tool in COMMANDS},
        "network": "blocked" if not options.no_sandbox else "not blocked by this script",
        "results": results,
    }
    RECORD.write_text(json.dumps(record, indent=1) + "\n", encoding="utf-8")
    print(f"wrote {RECORD}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
