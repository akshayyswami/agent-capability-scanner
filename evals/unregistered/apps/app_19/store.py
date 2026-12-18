"""Where reports are kept."""

from __future__ import annotations

from pathlib import Path


def write_report(path: str, text: str) -> None:
    Path(path).write_text(text)
