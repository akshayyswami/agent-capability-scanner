"""Entry point of the scan: source text in, findings out. No I/O."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from agent_capability_scanner.core.findings import Report
from agent_capability_scanner.core.graph import GraphBuilder
from agent_capability_scanner.core.guards import Judge
from agent_capability_scanner.core.interpreter import Interpreter, run_analysis
from agent_capability_scanner.core.leaks import leaks
from agent_capability_scanner.core.paths import Paths
from agent_capability_scanner.core.project import Project, Skipped
from agent_capability_scanner.core.redact import redactions


def settle(project: Project) -> Interpreter:
    """Run the analysis, and once more if the code takes keys or personal data out of a text."""
    interp = run_analysis(project)
    known = redactions(interp)
    if known is not None:
        interp = run_analysis(
            project,
            known.calls,
            known.names,
            short_names=interp.names.short,
            follow_cls=interp.follow_cls,
        )
    return interp


def scan(files: Mapping[str, str], skipped: Iterable[tuple[str, str]] = ()) -> dict[str, Any]:
    """Find the risky paths and leaks of a project. The arguments are those of `analyze`."""
    project = Project(files)
    interp = settle(project)
    unread = [Skipped(path, 0, reason) for path, reason in skipped]
    builder = GraphBuilder(interp)
    graph = builder.run([*project.skipped, *unread])
    paths = Paths(builder, Judge(interp))
    report = Report(builder, paths, files)
    for action in paths.actions():
        report.add_action(action)
    for leak in leaks(builder):
        report.add_leak(leak)
    return report.output(graph["not_checked"])
