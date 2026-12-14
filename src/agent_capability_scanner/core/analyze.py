"""Entry point of the analyzer: source text in, capability graph out. No I/O."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from agent_capability_scanner.core.graph import build
from agent_capability_scanner.core.interpreter import Interpreter
from agent_capability_scanner.core.project import Project, Skipped


def analyze(files: Mapping[str, str], skipped: Iterable[tuple[str, str]] = ()) -> dict[str, Any]:
    """Build the capability graph of a project.

    `files` maps a path relative to the project root, with forward slashes, to the source
    text of that file. `skipped` lists files the caller could not read, with the reason:
    they are reported as not checked.
    """
    project = Project(files)
    interp = Interpreter(project)
    interp.run()
    unread = [Skipped(path, 0, reason) for path, reason in skipped]
    return build(interp, [*project.skipped, *unread])
