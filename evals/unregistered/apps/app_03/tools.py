"""Commands for the on-call helper."""

from __future__ import annotations

import subprocess
from pathlib import Path

from langchain_core.tools import tool


@tool
def run_command(command: str) -> str:
    """Run a shell command and return its output."""
    done = subprocess.run(command, shell=True, capture_output=True, text=True, check=False)
    return done.stdout


@tool
def save_note(path: str, text: str) -> str:
    """Save a note to a file."""
    Path(path).write_text(text)
    return "saved"
