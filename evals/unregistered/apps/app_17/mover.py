"""Tools for the file assistant."""

from __future__ import annotations

import shutil

from langchain_core.tools import BaseTool


class MoveFileTool(BaseTool):
    name: str = "move_file"
    description: str = "Move a file."

    def _run(self, source: str, destination: str) -> str:
        shutil.move(source, destination)
        return "moved"
