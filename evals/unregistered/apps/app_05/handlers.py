"""Folder tools that other programs load and hand to their own model."""

from __future__ import annotations

import shutil
from typing import Any

TOOLS = [
    {
        "name": "delete_folder",
        "description": "Delete a folder and everything in it.",
        "input_schema": {
            "type": "object",
            "properties": {"path": {"type": "string"}},
            "required": ["path"],
        },
    }
]


def delete_folder(path: str) -> str:
    shutil.rmtree(path)
    return f"deleted {path}"


def handle_tool_call(name: str, tool_input: dict[str, Any]) -> str:
    if name == "delete_folder":
        return delete_folder(**tool_input)
    return f"unknown tool {name}"
