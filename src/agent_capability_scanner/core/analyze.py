"""Entry point of the analyzer: source text in, capability graph out. No I/O."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from agent_capability_scanner.core import catalog
from agent_capability_scanner.core.graph import build
from agent_capability_scanner.core.interpreter import run_analysis
from agent_capability_scanner.core.project import Project, Skipped


def analyze(
    files: Mapping[str, str],
    skipped: Iterable[tuple[str, str]] = (),
    package: str | None = None,
) -> dict[str, Any]:
    """Build the capability graph of a project.

    `files` maps a path relative to the project root, with forward slashes, to the source
    text of that file. `skipped` lists files the caller could not read, with the reason:
    they are reported as not checked. `package` is the name of the root folder, which the
    project's own files import by when the folder holds an `__init__.py`.
    """
    project = Project(files, catalog.STAND_INS, package)
    interp = run_analysis(project)
    unread = [Skipped(path, 0, reason) for path, reason in skipped]
    return build(interp, [*project.skipped, *unread])
