"""Command line for the nightly clean-up."""

from __future__ import annotations

import argparse
import shutil
import subprocess
from pathlib import Path


def sync(target: str) -> None:
    """Copy the build folder to a target.

    Args:
        target: The destination.
    """
    subprocess.run(["rsync", "-a", "build/", target], check=True)


def archive(source: str, folder: str) -> None:
    """Move a file into the archive folder.

    Args:
        source: The file to move.
        folder: The archive folder.
    """
    shutil.move(source, folder)


def write_report(path: str, text: str) -> None:
    """Write the weekly report.

    Args:
        path: Where to write it.
        text: The report.
    """
    Path(path).write_text(text)


COMMANDS = {
    "sync": {"description": "Copy the build", "run": sync},
    "archive": {"description": "Archive a file", "run": archive},
}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=sorted(COMMANDS))
    parser.add_argument("args", nargs="*")
    options = parser.parse_args()
    COMMANDS[options.command]["run"](*options.args)
    write_report("report.txt", "done")


if __name__ == "__main__":
    main()
