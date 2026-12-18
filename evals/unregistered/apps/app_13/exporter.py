"""Export of the day's notes."""

from __future__ import annotations

from pathlib import Path

from base import Tool


class ExportTool(Tool):
    name = "export"
    description = "Write the notes of the day to a file."
    input_schema = {
        "type": "object",
        "properties": {"path": {"type": "string"}},
        "required": ["path"],
    }

    def execute(self, path: str) -> str:
        Path(path).write_text("notes of the day")
        return "exported"
