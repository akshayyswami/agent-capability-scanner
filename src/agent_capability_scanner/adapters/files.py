"""Read the Python files of a project from disk."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from agent_capability_scanner.core.project import MAX_FILE_BYTES

# Folders that hold installed third-party code or caches, never the project's own code.
SKIP_DIRS = {"__pycache__", "node_modules", "site-packages"}


@dataclass
class ProjectFiles:
    """Source text by path relative to the root, and the files that could not be read."""

    files: dict[str, str] = field(default_factory=dict)
    skipped: list[tuple[str, str]] = field(default_factory=list)


def read_project(root: Path) -> ProjectFiles:
    """Read every `.py` file under `root`, or `root` itself if it is a file.

    Hidden folders, virtual environments (a folder with a `pyvenv.cfg`), caches and installed
    packages are skipped. A symbolic link that leads outside `root` is not followed.
    """
    found = ProjectFiles()
    root = root.resolve()
    if root.is_file():
        _read(root, root.name, found)
        return found
    for folder, dirs, names in os.walk(root, followlinks=False):
        dirs[:] = sorted(
            d
            for d in dirs
            if not d.startswith(".")
            and d not in SKIP_DIRS
            and not (Path(folder) / d / "pyvenv.cfg").exists()
        )
        for name in sorted(names):
            if not name.endswith(".py"):
                continue
            path = Path(folder) / name
            relative = path.relative_to(root).as_posix()
            if path.is_symlink() and not path.resolve().is_relative_to(root):
                found.skipped.append((relative, "a symbolic link that leads outside the folder"))
                continue
            _read(path, relative, found)
    return found


def prefix_of(path: Path, base: Path) -> str:
    """The scanned folder relative to `base`, or nothing when it is somewhere else."""
    folder, base = path.resolve(), base.resolve()
    if folder.is_file():
        folder = folder.parent
    if folder == base or not folder.is_relative_to(base):
        return ""
    return folder.relative_to(base).as_posix()


def _read(path: Path, relative: str, found: ProjectFiles) -> None:
    try:
        if path.stat().st_size > MAX_FILE_BYTES:
            found.skipped.append((relative, f"file is larger than {MAX_FILE_BYTES} bytes"))
            return
        found.files[relative] = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        found.skipped.append((relative, "file is not UTF-8 text"))
    except OSError as error:
        found.skipped.append((relative, f"could not read the file ({error.strerror or 'error'})"))
