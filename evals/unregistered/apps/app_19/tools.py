"""Tools for the reporting assistant."""

from __future__ import annotations

from langchain_core.tools import tool
from store import write_report


@tool
def export(path: str, text: str) -> str:
    """Export a report to a path."""
    write_report(path, text)
    return "exported"
