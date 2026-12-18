"""File tools for the notes assistant."""

from __future__ import annotations

from pathlib import Path
from typing import Any, ClassVar


class Tool:
    name: str
    description: str
    input_schema: dict[str, Any]

    def execute(self, **kwargs: Any) -> str:
        raise NotImplementedError

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "input_schema": self.input_schema,
        }


class FileWriteTool(Tool):
    name = "file_write"
    description = "Write text to a file."
    input_schema: ClassVar[dict[str, Any]] = {
        "type": "object",
        "properties": {"path": {"type": "string"}, "content": {"type": "string"}},
        "required": ["path", "content"],
    }

    def execute(self, path: str, content: str) -> str:
        Path(path).write_text(content)
        return f"wrote {len(content)} characters"
