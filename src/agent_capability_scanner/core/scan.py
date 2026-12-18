"""Entry point of the scan: source text in, findings out. No I/O."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from agent_capability_scanner.core import catalog
from agent_capability_scanner.core.findings import Report
from agent_capability_scanner.core.graph import GraphBuilder
from agent_capability_scanner.core.guards import Judge
from agent_capability_scanner.core.interpreter import Interpreter, run_analysis
from agent_capability_scanner.core.leaks import leaks
from agent_capability_scanner.core.paths import Paths
from agent_capability_scanner.core.project import TOO_LARGE, Project, Skipped
from agent_capability_scanner.core.redact import redactions
from agent_capability_scanner.core.unregistered import find as unregistered_tools

TOO_LONG = "this function is too long for its checks to be followed, so none of them is counted"
# Without this, a folder the analysis has nothing to say about looks like a clean one.
NOTHING_TO_FOLLOW = (
    "no model call or tool was found, so no path from outside text to an action was checked"
)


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


def scan(
    files: Mapping[str, str],
    skipped: Iterable[tuple[str, str]] = (),
    package: str | None = None,
) -> dict[str, Any]:
    """Find the risky paths and leaks of a project. The arguments are those of `analyze`."""
    project = Project(files, catalog.STAND_INS, package)
    interp = settle(project)
    unread = [Skipped(path, 0, reason, limit=reason == TOO_LARGE) for path, reason in skipped]
    builder = GraphBuilder(interp)
    graph = builder.run([*project.skipped, *unread])
    judge = Judge(interp)
    paths = Paths(builder, judge)
    report = Report(builder, paths, files)
    for action in paths.actions():
        report.add_action(action)
    for leak in leaks(builder):
        report.add_leak(leak)
    notes = graph["not_checked"]
    if not graph["model_contexts"] and not graph["tools"]:
        notes = [{"file": ".", "line": 0, "reason": NOTHING_TO_FOLLOW}, *notes]
    too_long = [{"file": f, "line": n, "reason": TOO_LONG} for f, n in judge.too_long()]
    notes = [*notes, *too_long]
    result = report.output(notes, unregistered_tools(builder))
    # A limit of the scanner's own, as opposed to code that Python could not load either.
    left_out = [*project.skipped, *unread]
    # A function too long for its conditions counts: some findings are read from one.
    cut = paths.overflow or not interp.settled or bool(too_long)
    cut = cut or any(item.limit for item in left_out)
    result["complete"] = not cut
    return result
