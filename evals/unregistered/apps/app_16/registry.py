"""A menu of the scripts of the repository."""

from __future__ import annotations

import shutil
from typing import Any

MENU = [
    {"name": "delete_folder", "description": "Delete a build folder."},
    {"name": "archive_logs", "description": "Move the logs into the archive."},
]


def delete_folder(path: str) -> str:
    shutil.rmtree(path)
    return f"deleted {path}"


def run(name: str, **options: Any) -> str:
    if name == "delete_folder":
        return delete_folder(**options)
    return "unknown"
