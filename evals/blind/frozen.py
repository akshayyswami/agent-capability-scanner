"""What was fixed before the first scan, and the check that it has not changed since."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
FROZEN = HERE / "frozen.json"
SUMS = HERE / "SHA256SUMS"
"""In the format of `shasum -a 256 -c`."""


def files(root: Path = HERE) -> list[Path]:
    """The brief, the labels, the mapping, the pinned tools and every program."""
    fixed = [root / name for name in ("BRIEF.md", "labels.yaml", "mapping.yaml")]
    programs = [path for path in (root / "apps").rglob("*") if path.is_file()]
    tools = list((root / "tools").glob("*.txt"))
    return sorted(path for path in (*fixed, *tools, *programs) if "__pycache__" not in path.parts)


def digests(root: Path = HERE) -> dict[str, str]:
    return {
        path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in files(root)
    }


def load(path: Path = FROZEN, sums: Path = SUMS) -> dict[str, Any]:
    """The date, the scanner's commit and the versions, and the checksums as `files`."""
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    lines = [line.split("  ", 1) for line in sums.read_text(encoding="utf-8").splitlines()]
    return data | {"files": {name: digest for digest, name in lines}}


def changes(recorded: dict[str, str], root: Path = HERE) -> list[str]:
    """A message for every file that is new, gone or different."""
    now = digests(root)
    messages = []
    for name in sorted(set(now) | set(recorded)):
        if now.get(name) == recorded.get(name):
            continue
        what = "is gone" if name not in now else "is new" if name not in recorded else "was changed"
        messages.append(f"blind set: {name} {what} since it was frozen")
    return messages
