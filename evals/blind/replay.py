"""Run the scanner as it was at the recorded commit, taken out of git.

The first-run figure belongs to one state of the source. Its tree id names that state whatever
happens to commit messages. The source is unpacked into a temporary folder and run from there,
so the figure can be checked at any time, also after the rules have changed.
"""

from __future__ import annotations

import io
import json
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[2]
PACKAGE = "agent_capability_scanner"

# Runs in a Python of its own. Argument 1 is the folder with the package, argument 2 the programs.
DRIVER = """
import json, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import agent_capability_scanner
from agent_capability_scanner.adapters.files import read_project
from agent_capability_scanner.core.scan import scan
if not Path(agent_capability_scanner.__file__).is_relative_to(Path(sys.argv[1])):
    sys.exit("the installed scanner was run instead of the recorded one")
rows, unclear = [], {}
for folder in sorted(p for p in Path(sys.argv[2]).iterdir() if p.is_dir() and p.name[0] != "_"):
    project = read_project(folder)
    result = scan(project.files, project.skipped)
    for finding in result["findings"]:
        sink = finding["sink"]
        rows.append({
            "program": folder.name,
            "category": finding["category"],
            "guard": finding["guard"],
            "sink": f"{sink['file']}:{sink['function']}",
        })
    unclear[folder.name] = len(result["not_checked"])
print(json.dumps({"findings": rows, "not_checked": unclear}))
"""


class HistoryMissingError(Exception):
    """The recorded source is not in this clone."""


def source(tree: str, target: Path) -> None:
    """Unpack the recorded source tree."""
    done = subprocess.run(  # noqa: S603
        ["git", "archive", "--format=tar", tree, PACKAGE],  # noqa: S607
        cwd=REPO,
        capture_output=True,
        check=False,
    )
    if done.returncode:
        raise HistoryMissingError(
            f"the source of the first run ({tree[:12]}) is not in this clone;"
            " get the full history with: git fetch --unshallow"
        )
    with tarfile.open(fileobj=io.BytesIO(done.stdout)) as archive:
        archive.extractall(target, filter="data")


def run(tree: str, programs: Path) -> dict[str, Any]:
    """The findings of the scanner with that source tree on every program."""
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder).resolve()
        source(tree, root)
        done = subprocess.run(  # noqa: S603
            [sys.executable, "-I", "-c", DRIVER, str(root), str(programs)],
            capture_output=True,
            text=True,
            check=True,
        )
    result: dict[str, Any] = json.loads(done.stdout)
    return result
