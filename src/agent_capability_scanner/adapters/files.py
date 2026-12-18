"""Read the Python files of a project from disk."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from importlib.util import decode_source
from pathlib import Path

from agent_capability_scanner.core.project import MAX_FILE_BYTES, TOO_LARGE

# Folders that hold installed third-party code or caches, never the project's own code.
SKIP_DIRS = {"__pycache__", "node_modules", "site-packages"}
LINKED = "a symbolic link to a folder, which is not followed"
INSTALLED = "installed packages or a virtual environment, not read"
CACHED = "a cache folder that holds Python files, which is not read"
HIDDEN = "a hidden folder that holds Python files, which is not read"
COMPILED = "compiled code, which is not read"
UNDECODED = "file is not UTF-8 text, or not in the encoding it declares"


@dataclass
class ProjectFiles:
    """Source text by path relative to the root, and the files that could not be read."""

    files: dict[str, str] = field(default_factory=dict)
    skipped: list[tuple[str, str]] = field(default_factory=list)
    # The name of the root folder when it holds an `__init__.py`, which its files import it by.
    package: str | None = None


def read_project(root: Path) -> ProjectFiles:
    """Read every `.py` file under `root`, or `root` itself if it is a file.

    Hidden folders, caches, virtual environments (a folder with a `pyvenv.cfg`), installed
    packages, links to folders and compiled code are not read. Python can load code from each of
    them, so they are named in `skipped`; hidden and cache folders only when they hold `.py`
    files. A link to a file outside `root` is not followed.
    """
    found = ProjectFiles()
    root = root.resolve()
    if root.is_file():
        _read(root, root.name, found)
        return found
    if (root / "__init__.py").is_file():
        found.package = root.name
    for folder, dirs, names in os.walk(root, followlinks=False):
        kept = []
        for name in sorted(dirs):
            path = Path(folder) / name
            reason = _not_read(path)
            if reason is None:
                kept.append(name)
            elif reason:
                found.skipped.append((path.relative_to(root).as_posix(), reason))
        dirs[:] = kept
        for name in sorted(names):
            path = Path(folder) / name
            relative = path.relative_to(root).as_posix()
            if _is_compiled(path):
                found.skipped.append((relative, COMPILED))
            if not name.endswith(".py"):
                continue
            if path.is_symlink() and not path.resolve().is_relative_to(root):
                found.skipped.append((relative, "a symbolic link that leads outside the folder"))
                continue
            _read(path, relative, found)
    return found


def _not_read(folder: Path) -> str | None:
    """Why a folder is left out: None to read it, an empty string to leave it out silently."""
    if folder.is_symlink():
        return LINKED
    if folder.name == "__pycache__":
        # Normally only compiled files. A source file in it can still be imported.
        return CACHED if _holds_source(folder) else ""
    if folder.name in SKIP_DIRS or (folder / "pyvenv.cfg").exists():
        return INSTALLED
    if folder.name.startswith("."):
        return HIDDEN if _holds_source(folder) else ""
    return None


def _holds_source(folder: Path) -> bool:
    return any(folder.rglob("*.py"))


def _is_compiled(path: Path) -> bool:
    # Python loads an extension module before a source file of the same name, and a `.pyc`
    # outside `__pycache__` when there is no source.
    if path.suffix in {".so", ".pyd"}:
        return True
    return path.suffix == ".pyc" and not path.with_suffix(".py").exists()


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
            found.skipped.append((relative, TOO_LARGE))
            return
        # The same decoding as an import: a byte order mark and a `coding:` line count.
        found.files[relative] = decode_source(path.read_bytes())
    except (SyntaxError, LookupError, ValueError):
        # No such codec, one that does not give text, or bytes it cannot read.
        found.skipped.append((relative, UNDECODED))
    except OSError as error:
        found.skipped.append((relative, f"could not read the file ({error.strerror or 'error'})"))
