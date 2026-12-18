"""Small helpers for the release scripts.

Each function documents its arguments the way the rest of the team's code does.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path


def run_command(command: str) -> str:
    """Run a shell command and return its output.

    Args:
        command: The command line to run.

    Returns:
        What the command printed.
    """
    done = subprocess.run(command, shell=True, capture_output=True, text=True, check=False)
    return done.stdout


def save_note(path: str, text: str) -> str:
    """Save a note.

    Args:
        path: Where to put the note.
        text: The note.

    Returns:
        A short confirmation.
    """
    Path(path).write_text(text)
    return "saved"


def archive(source: str, folder: str) -> None:
    """Move a file into the archive folder."""
    shutil.move(source, folder)
