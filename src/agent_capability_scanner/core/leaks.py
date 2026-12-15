"""Keys, hosts, addresses and personal data that reach a prompt or a log."""

from __future__ import annotations

from dataclasses import dataclass, field

from agent_capability_scanner.core.graph import GraphBuilder
from agent_capability_scanner.core.record import TOOL, LeakEvent
from agent_capability_scanner.core.values import LEAK_KINDS, Atom, Site

PROMPT, LOG = "prompt", "log"
REWRITERS = {"Filter", "Formatter", "JsonFormatter"}


@dataclass
class Leak:
    """One kind of value at one sink, with every place it comes from."""

    category: str
    site: Site
    api: str
    function: str
    origins: dict[str, LeakEvent] = field(default_factory=dict)
    # A log handler of the project may still take the value out.
    unclear: bool = False


def leaks(builder: GraphBuilder) -> list[Leak]:
    record = builder.record
    found: dict[tuple[str, Site], Leak] = {}

    def add(
        sink: str, site: Site, api: str, function: str, values: set[Atom], unclear: bool = False
    ) -> None:
        for mark in builder.deep(values):
            if mark.kind not in LEAK_KINDS:
                continue
            category = f"{mark.kind}-in-{sink}"
            leak = found.setdefault(
                (category, site), Leak(category, site, api, function, unclear=unclear)
            )
            leak.origins[mark.node] = record.leaks[mark.node]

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
    rewritten = _logs_are_rewritten(builder)
    for (site, key), event in sorted(record.logs.items(), key=repr):
        if builder.live(key):
            add(LOG, site, event.api, event.function, event.args, rewritten)
    return [found[key] for key in sorted(found)]


def _logs_are_rewritten(builder: GraphBuilder) -> bool:
    """Whether the project has its own log filter or formatter."""
    return any(
        base.startswith(("logging.", "pythonjsonlogger")) and base.rsplit(".", 1)[-1] in REWRITERS
        for bases in builder.interp.class_ext_bases.values()
        for base in bases
    )
