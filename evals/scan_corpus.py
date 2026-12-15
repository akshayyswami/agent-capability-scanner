"""Scan every sample app on its own and print what this scanner reports.

    uv run python evals/scan_corpus.py > findings.json
    uv run python evals/score.py findings.json

Each app is read as a project of its own, the way the other scanners are run, so nothing one
app does can help with another. This file does not read the labels; `score.py` does.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from agent_capability_scanner.adapters.files import read_project
from agent_capability_scanner.core.scan import scan

APPS = Path(__file__).resolve().parent / "fixtures" / "apps"


def scan_corpus(apps: Path = APPS) -> tuple[list[dict[str, str]], dict[str, int]]:
    """The findings, each with its app, and for each app what could not be checked."""
    findings: list[dict[str, str]] = []
    not_checked: dict[str, int] = {}
    for folder in sorted(p for p in apps.iterdir() if p.is_dir() and not p.name.startswith("_")):
        project = read_project(folder)
        result = scan(project.files, project.skipped)
        findings += [_row(folder.name, finding) for finding in result["findings"]]
        not_checked[folder.name] = len(result["not_checked"])
    return findings, not_checked


def _row(app: str, finding: dict[str, Any]) -> dict[str, str]:
    sink = finding["sink"]
    return {
        "app": app,
        "category": finding["category"],
        "guard": finding["guard"],
        "sink": f"{sink['file']}:{sink['function']}",
    }


def main() -> int:
    findings, _ = scan_corpus()
    print(json.dumps(findings, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
