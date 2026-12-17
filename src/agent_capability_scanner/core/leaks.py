"""Keys, hosts, addresses and personal data that reach a prompt or a log."""

from __future__ import annotations

import ast
from dataclasses import dataclass, field, replace

from agent_capability_scanner.core.graph import GraphBuilder
from agent_capability_scanner.core.project import Project
from agent_capability_scanner.core.record import TOOL, LeakEvent, RecordEvent
from agent_capability_scanner.core.sensitive import is_advert, is_pay
from agent_capability_scanner.core.values import LEAK_KINDS, Atom, Site

PROMPT, LOG = "prompt", "log"
REWRITERS = {"Filter", "Formatter", "JsonFormatter"}
# Data that somebody else fills in, with fields the code may never name.
REQUESTS = {"http-request", "cloud-event"}
REWRITTEN = (
    "{names} reaches this log; a log filter or formatter in the project may take it"
    " out, which is not checked"
)
REPLACED = (
    "{names} is a field of the record that goes in here; the code also takes it out of the record"
    " or writes over it, and which comes first is not checked"
)
UNKNOWN_FIELDS = (
    "a whole request goes into this log; the code does not show which fields it has, so personal"
    " data in it is not checked"
)


@dataclass
class Leak:
    """One kind of value at one sink, with every place it comes from."""

    category: str
    site: Site
    api: str
    function: str
    origins: dict[str, LeakEvent] = field(default_factory=dict)
    # Why it is not known whether the value is there.
    unclear: str = ""


def leaks(builder: GraphBuilder) -> list[Leak]:
    record = builder.record
    found: dict[tuple[str, Site], Leak] = {}

    def add(
        sink: str, site: Site, api: str, function: str, values: set[Atom], unclear: str = ""
    ) -> None:
        def put(category: str, why: str, origin: LeakEvent | None) -> None:
            # What is open is kept apart from what is certain.
            leak = found.setdefault(
                (f"{category} {why}", site), Leak(category, site, api, function, unclear=why)
            )
            if origin is not None:
                leak.origins[origin.node] = origin

        for mark in sorted(builder.deep(values), key=lambda m: m.node):
            if mark.kind == "record":
                event = record.records[mark.node]
                fields = _fields(builder.project, event, record.leaks)
                for origin in fields:
                    replaced = REPLACED if origin.label in event.replaced else ""
                    put(f"{origin.kind}-in-{sink}", replaced or unclear, origin)
                if not fields and sink == LOG and _is_request(builder, event):
                    put("unknown-in-log", UNKNOWN_FIELDS, None)
                continue
            if mark.kind not in LEAK_KINDS or of_an_advert(
                builder.project, record.leaks[mark.node]
            ):
                continue
            put(f"{mark.kind}-in-{sink}", unclear, record.leaks[mark.node])

    reported: dict[str, set[str]] = {}
    for context in sorted(record.contexts.values(), key=lambda c: c.node_id):
        inputs = set(context.inputs)
        for tool in builder.tool_nodes:
            if context.node_id in tool.offered_by and not tool.impls:
                # The name and description of a tool are sent along with the prompt.
                cells = builder.interp.heap.entries(tool.site).values()
                inputs |= {atom for cell in cells for atom in cell}
        add(PROMPT, context.site, context.api, context.function, inputs)
        reported[context.node_id] = {t.node for t in builder.deep(inputs)}
        for qual in sorted(context.input_functions):
            info = builder.project.functions[qual]
            returned = set(builder.interp.returns_of(qual))
            add(PROMPT, info.site, context.api, info.display, returned)
    for tool in builder.tool_nodes:
        # A framework hands what a tool returns back to the model.
        seen = set().union(*(reported.get(c, set()) for c in tool.offered_by))
        for qual in sorted(tool.impls):
            if (qual, None, TOOL) not in builder.interp.envs:
                continue
            info = builder.project.functions[qual]
            answer = builder.deep(builder.interp.returns_of(qual))
            fresh = [mark for mark in answer if mark.node not in seen]
            api = f"returned by the tool {tool.name}"
            add(PROMPT, info.site, api, info.display, set(fresh))
    rewritten = REWRITTEN if _logs_are_rewritten(builder) else ""
    for (site, key), event in sorted(record.logs.items(), key=repr):
        if builder.live(key):
            add(LOG, site, event.api, event.function, event.args, rewritten)
    return [found[key] for key in sorted(found)]


def _fields(project: Project, event: RecordEvent, known: dict[str, LeakEvent]) -> list[LeakEvent]:
    """The personal and secret fields of a record, as the code that reads them shows."""
    found = []
    for name, nodes in sorted(event.fields.items()):
        reads = [known[node] for node in sorted(nodes)]
        about = [read for read in reads if not of_an_advert(project, read)]
        if about:
            node = f"{event.node}:{name}"
            found.append(
                replace(
                    about[0],
                    node=node,
                    site=event.site,
                    origin="record",
                    function=event.function,
                )
            )
    return found


def _is_request(builder: GraphBuilder, event: RecordEvent) -> bool:
    return any(builder.record.sources[node].kind in REQUESTS for node in event.sources)


def of_an_advert(project: Project, event: LeakEvent) -> bool:
    """Whether a field with pay was read from something the code calls a job or a vacancy."""
    if event.origin != "field" or not is_pay(event.label):
        return False
    trees = [module.tree for module in project.modules.values() if module.file == event.site.file]
    at = (event.site.line, event.site.col)
    return any(
        is_advert(name)
        for tree in trees
        for node in ast.walk(tree)
        if (getattr(node, "lineno", 0), getattr(node, "col_offset", -1)) == at
        for name in _read_from(node, event.label)
    )


def _read_from(node: ast.AST, label: str) -> list[str]:
    """What `label` is read from: `job` in `job["salary"]`, the class in `Vacancy(**entry)`."""
    owner: ast.AST | None = None
    by_key = isinstance(node, ast.Subscript) and _is_text(node.slice, label)
    if isinstance(node, ast.Subscript | ast.Attribute) and (
        by_key or getattr(node, "attr", None) == label
    ):
        owner = node.value
    elif isinstance(node, ast.Call):
        reads = isinstance(node.func, ast.Attribute) and any(_is_text(a, label) for a in node.args)
        owner = node.func.value if reads and isinstance(node.func, ast.Attribute) else node.func
    elif isinstance(node, ast.arg):
        owner = node.annotation
    names = [owner.id] if isinstance(owner, ast.Name) else []
    return [owner.attr] if isinstance(owner, ast.Attribute) else names


def _is_text(node: ast.expr, text: str) -> bool:
    return isinstance(node, ast.Constant) and node.value == text


def _logs_are_rewritten(builder: GraphBuilder) -> bool:
    """Whether the project has its own log filter or formatter."""
    return any(
        base.startswith(("logging.", "pythonjsonlogger")) and base.rsplit(".", 1)[-1] in REWRITERS
        for bases in builder.interp.class_ext_bases.values()
        for base in bases
    )
