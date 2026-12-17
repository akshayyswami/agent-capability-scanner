"""Turn what the analysis recorded into the capability graph.

Nodes: model contexts, sources, tools, effects. Edges:

- flows-into: source (or another context's output) to the context that reads it
- offers: context to a tool its model can call
- does: tool to an effect its code reaches, with the arguments the model controls
- read-by and returns-to: a tool's result carries a source back to the context
- drives: model output reaches an effect outside any tool
"""

from __future__ import annotations

from collections import deque
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from agent_capability_scanner.core.project import Skipped
from agent_capability_scanner.core.record import ROOT, ROWS_OF, EffectEvent, SourceEvent
from agent_capability_scanner.core.tools import HOSTED_READERS, resolve
from agent_capability_scanner.core.values import Atom, Func, Site, Taint, model_taints
from agent_capability_scanner.core.watch import CtxKey

if TYPE_CHECKING:
    from agent_capability_scanner.core.interpreter import Interpreter

SCHEMA = "agent-capability-scanner/graph/1"


@dataclass
class ToolNode:
    name: str
    site: Site
    framework: str
    hosted: str | None = None
    impls: set[str] = field(default_factory=set)
    offered_by: set[str] = field(default_factory=set)
    inline: set[str] = field(default_factory=set)

    @property
    def node_id(self) -> str:
        return f"tool:{self.site.file}:{self.site.line}:{self.site.col}:{self.name}"


class GraphBuilder:
    """Builds the graph once. `paths.py` reads the tools, effects and edges it found."""

    def __init__(self, interp: Interpreter) -> None:
        self.interp = interp
        self.record = interp.record
        self.project = interp.project
        self.edges: dict[tuple[str, str, str], dict[str, Any]] = {}
        self.not_checked: set[tuple[str, int, str]] = set()
        self.sources: dict[str, SourceEvent] = dict(self.record.sources)
        self.hosted_inputs: dict[str, set[str]] = {}
        self.tool_nodes: list[ToolNode] = []
        self.effect_nodes: list[EffectEvent] = []

    def deep(self, values: Iterable[Atom]) -> frozenset[Taint]:
        return self.interp.deep(frozenset(values))

    def edge(self, kind: str, start: str, end: str, **extra: Any) -> None:
        self.edges.setdefault((kind, start, end), {"kind": kind, "from": start, "to": end} | extra)

    def flag(self, site: Site, reason: str) -> None:
        self.not_checked.add((site.file, site.line, reason))

    # Steps ------------------------------------------------------------------------------

    def tools(self) -> dict[tuple[Site, str], ToolNode]:
        tools: dict[tuple[Site, str], ToolNode] = {}
        for context in sorted(self.record.contexts.values(), key=lambda c: c.node_id):
            found = resolve(self.interp, frozenset(context.tools))
            for tool in found.tools:
                node = tools.setdefault(
                    (tool.site, tool.name),
                    ToolNode(tool.name, tool.site, tool.framework, tool.hosted),
                )
                node.offered_by.add(context.node_id)
                node.impls |= {impl.qual for impl in tool.impls}
                if tool.hosted and tool.hosted.startswith(HOSTED_READERS):
                    source_id = tool.site.node_id("source")
                    self.sources.setdefault(
                        source_id,
                        SourceEvent(
                            source_id, tool.site, "hosted-tool", tool.hosted, context.function
                        ),
                    )
                    self.hosted_inputs.setdefault(context.node_id, set()).add(source_id)
            if found.unresolved:
                self.flag(context.site, "could not read every entry of the tool list")
            if found.remote_mcp:
                self.flag(context.site, "tools of a remote MCP server are not analyzed")
            if context.tools_given and not context.tools:
                self.flag(context.site, "could not read the tool list")
        for registered in self.record.registered.values():
            node = tools.setdefault(
                (registered.site, registered.name),
                ToolNode(registered.name, registered.site, registered.framework),
            )
            node.offered_by |= registered.offered_by
            node.impls.add(registered.impl)
        return tools

    def link(self, tools: dict[tuple[Site, str], ToolNode], effects: list[EffectEvent]) -> None:
        """Find the code behind tools the model SDK only names (dict tools)."""
        tables: dict[str, set[str]] = {}
        for cells in self.interp.heap.cells.values():
            for entry, values in cells.items():
                if entry.startswith("k:"):
                    funcs = {a.qual for a in values if isinstance(a, Func)}
                    if funcs:
                        tables.setdefault(entry[2:], set()).update(funcs)
        for tool in tools.values():
            if tool.hosted:
                continue
            for call in self.record.calls.values():
                common = model_taints(self.deep(call.args | call.control)) & tool.offered_by
                if not common:
                    continue
                callee = self.project.functions[call.callee]
                if (
                    callee.name == tool.name
                    or any((c, tool.name) in call.guards for c in common)
                    or call.callee in tables.get(tool.name, set())
                ):
                    tool.impls.add(call.callee)
            for effect in effects:
                if any((c, tool.name) in effect.guards for c in tool.offered_by):
                    tool.inline.add(effect.node_id)
        self.link_single(tools, effects)

    def link_single(
        self, tools: dict[tuple[Site, str], ToolNode], effects: list[EffectEvent]
    ) -> None:
        """A model with one tool needs no check of the name before its arguments are used."""
        offered: dict[str, list[ToolNode]] = {}
        for tool in tools.values():
            for context in tool.offered_by:
                offered.setdefault(context, []).append(tool)
        for context, theirs in offered.items():
            if len(theirs) != 1 or theirs[0].impls or theirs[0].inline or theirs[0].hosted:
                continue
            for effect in effects:
                given = self.deep(a for values in effect.arguments.values() for a in values)
                # A bare name is an argument of a tool call. `.x` and `[x]` are other fields.
                if any(
                    mark.kind == "model" and mark.node == context and mark.part[:1] not in ".["
                    for mark in given
                    if mark.part
                ):
                    theirs[0].inline.add(effect.node_id)

    def effects(self) -> list[EffectEvent]:
        found = []
        for effect in self.record.effects.values():
            if effect.requires_model:
                watched: set[Atom] = set()
                for name in effect.requires_model:
                    watched |= effect.arguments.get(name, set())
                if not model_taints(self.deep(watched)):
                    continue
            found.append(effect)
        return sorted(found, key=lambda e: e.node_id)

    def reach(self, start: Iterable[str]) -> dict[str, list[str]]:
        """Functions reachable from `start` through project calls, with one shortest path."""
        callees: dict[str, set[str]] = {}
        for call in self.record.calls.values():
            callees.setdefault(call.caller, set()).add(call.callee)
        paths = {qual: [qual] for qual in sorted(start)}
        todo = deque(sorted(start))
        while todo:
            current = todo.popleft()
            for callee in sorted(callees.get(current, ())):
                if callee not in paths:
                    paths[callee] = [*paths[current], callee]
                    todo.append(callee)
        return paths

    def controlled(self, effect: EffectEvent, contexts: set[str]) -> list[str]:
        return sorted(
            name
            for name, values in effect.arguments.items()
            if model_taints(self.deep(values)) & contexts
        )

    def display(self, qual: str) -> str:
        info = self.project.functions.get(qual)
        return f"{info.file}:{info.display}" if info else qual

    def run(self, skipped: list[Skipped]) -> dict[str, Any]:
        effects = self.effects()
        tools = self.tools()
        self.link(tools, effects)
        self.tool_nodes = sorted(tools.values(), key=lambda t: t.node_id)
        self.effect_nodes = effects
        covered: dict[str, set[str]] = {}
        reachable: set[str] = set()
        for tool in sorted(tools.values(), key=lambda t: t.node_id):
            for offering in sorted(tool.offered_by):
                self.edge("offers", offering, tool.node_id)
            paths = self.reach(tool.impls)
            reachable |= set(paths)
            for effect in effects:
                if effect.func_qual not in paths and effect.node_id not in tool.inline:
                    continue
                via = [self.display(q) for q in paths.get(effect.func_qual, [effect.func_qual])]
                controlled = self.controlled(effect, tool.offered_by)
                self.edge(
                    "does", tool.node_id, effect.node_id, model_controlled=controlled, via=via
                )
                covered.setdefault(effect.node_id, set()).update(tool.offered_by)
            returned: set[Atom] = set()
            for impl in tool.impls:
                returned |= self.interp.returns_of(impl)
            sources = sorted({t.node for t in self.deep(returned) if t.kind == "source"})
            for source in sources:
                self.edge("read-by", source, tool.node_id)
            if sources:
                for offering in sorted(tool.offered_by):
                    self.edge("returns-to", tool.node_id, offering)
            handled = any((c, tool.name) in self.record.handled for c in tool.offered_by)
            if not (tool.impls or tool.inline or tool.hosted or handled):
                self.flag(tool.site, f"no code found that runs the tool '{tool.name}'")

        for context in sorted(self.record.contexts.values(), key=lambda c: c.node_id):
            inputs: set[Atom] = set(context.inputs)
            for qual in context.input_functions:
                inputs |= self.interp.returns_of(qual)
            reaching = {t.node for t in self.deep(inputs) if t.kind in ("source", "model")}
            for node in sorted(reaching - {context.node_id}):
                self.edge("flows-into", node, context.node_id)
            for source in sorted(self.hosted_inputs.get(context.node_id, ())):
                self.edge("flows-into", source, context.node_id)

        for effect in effects:
            from_args = model_taints(
                self.deep(a for values in effect.arguments.values() for a in values)
            )
            decides = model_taints(self.deep(effect.control))
            for ctx_id in sorted(from_args | decides):
                if ctx_id in covered.get(effect.node_id, set()):
                    continue
                controlled = self.controlled(effect, {ctx_id})
                self.edge(
                    "drives",
                    ctx_id,
                    effect.node_id,
                    model_controlled=controlled,
                    model_decides=ctx_id in decides,
                )

        for (site, reason), keys in self.record.not_checked.items():
            if any(self.live(key) for key in keys):
                self.flag(site, reason)
        for (site, label, key), reason in self.record.open_points.items():
            if reason and self.live(key) and (label == ROWS_OF or key[0] in reachable):
                self.flag(site, reason)
        for (site, key), contexts in self.record.kept_reads.items():
            kept = [atom for c in contexts for atom in self.interp.kept_by_server(c)]
            if self.live(key) and all(isinstance(a, Taint) and a.kind == "outside" for a in kept):
                packages = sorted({atom.node for atom in kept if isinstance(atom, Taint)})
                origin = f"it comes from {', '.join(packages)}, which is" if packages else "that is"
                self.flag(
                    site,
                    "a tool uses what its MCP server sets up (lifespan_context);"
                    f" {origin} not analyzed",
                )
        for (qual, site), (package, args) in self.record.unknown_calls.items():
            if qual in reachable:
                self.flag(site, f"a tool calls {package}, which is not analyzed")
            elif model_taints(self.deep(args)):
                self.flag(site, f"model output is passed to {package}, which is not analyzed")
        for item in skipped:
            self.not_checked.add((item.file, item.line, item.reason))
        if not self.interp.settled:
            self.not_checked.add(
                ("", 0, "the analysis did not settle; the graph may be incomplete")
            )
        return self.output(tools, effects)

    def live(self, key: CtxKey) -> bool:
        return not (key[2] == ROOT and key[0] in self.interp.called)

    def output(
        self, tools: dict[tuple[Site, str], ToolNode], effects: list[EffectEvent]
    ) -> dict[str, Any]:
        contexts = [
            {
                "id": c.node_id,
                "api": c.api,
                "provider": c.provider,
                "file": c.site.file,
                "line": c.site.line,
                "function": c.function,
            }
            for c in sorted(self.record.contexts.values(), key=lambda c: c.node_id)
        ]
        sources = [
            {
                "id": s.node_id,
                "kind": s.kind,
                "api": s.api,
                "file": s.site.file,
                "line": s.site.line,
                "function": s.function,
            }
            for s in sorted(self.sources.values(), key=lambda s: s.node_id)
        ]
        tool_nodes = []
        for tool in sorted(tools.values(), key=lambda t: t.node_id):
            impls = [
                self.project.functions[q] for q in sorted(tool.impls) if q in self.project.functions
            ]
            tool_nodes.append(
                {
                    "id": tool.node_id,
                    "name": tool.name,
                    "framework": tool.framework,
                    "hosted": tool.hosted,
                    "file": tool.site.file,
                    "line": tool.site.line,
                    "implementation": [
                        {"function": info.display, "file": info.file, "line": info.node.lineno}
                        for info in impls
                    ],
                }
            )
        effect_nodes = [
            {
                "id": e.node_id,
                "kind": e.kind,
                "api": e.api,
                "file": e.site.file,
                "line": e.site.line,
                "function": e.function,
                "detail": dict(sorted(e.detail.items())),
            }
            for e in effects
        ]
        return {
            "schema": SCHEMA,
            "model_contexts": contexts,
            "sources": sources,
            "tools": tool_nodes,
            "effects": effect_nodes,
            "edges": [self.edges[key] for key in sorted(self.edges)],
            "not_checked": [
                {"file": file, "line": line, "reason": reason}
                for file, line, reason in sorted(self.not_checked)
            ],
        }


def build(interp: Interpreter, skipped: list[Skipped]) -> dict[str, Any]:
    return GraphBuilder(interp).run(skipped)
