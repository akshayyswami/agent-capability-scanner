"""Stands in for pypdf: the "PDF" of a run is a text file with one page."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace


class PdfReader:
    def __init__(self, path: Path) -> None:
        text = path.read_text()
        self.pages = [SimpleNamespace(extract_text=lambda: text)]
