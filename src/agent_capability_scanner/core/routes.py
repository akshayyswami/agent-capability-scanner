"""LangGraph: can a tool run without passing a person?

A graph runs its tools in a node of their own, so the check that protects them can sit in
another node or on an edge. This follows the edges from the node that calls the model to the
node that runs the tool, and judges what each conditional edge depends on. The same goes for a
node that acts on the model's answer itself, without a tool.
"""

from __future__ import annotations

import ast
from collections import deque
from dataclasses import dataclass, field

from agent_capability_scanner.core.catalog.providers import COMMAND, SEND, TOOL_NODE, node_label
from agent_capability_scanner.core.conditions import Conds, Test
from agent_capability_scanner.core.guards import MAX_DEPTH, Judge, Scope
from agent_capability_scanner.core.record import CtxKey, GraphFlow
from agent_capability_scanner.core.values import (
    ELEMENTS,
    Atom,
    Ext,
    Func,
    Inst,
    ListV,
    Site,
    Str,
    unmarked,
)
from agent_capability_scanner.core.verdicts import (
    ASKED,
    NOTHING,
    WHOLE,
    Note,
    Question,
    Verdict,
    every,
    strong,
    unclear,
)

TOOLS_CONDITIONS = (
    "langgraph.prebuilt.tools_condition",
    "langgraph.prebuilt.tool_node.tools_condition",
)
EVERY_NODE = "*"
Arm = tuple[ast.expr, Conds]
START = "__start__"
END = "__end__"


@dataclass(frozen=True)
class Edge:
    end: str
    verdict: Verdict
    site: Site


@dataclass
class Route:
    """The way from a model node to a tool node, and what stands in it."""

    nodes: tuple[str, ...]
    verdict: Verdict
    sites: tuple[Site, ...] = ()


@dataclass
class _Answers:
    """The nodes a function can send the graph to, and the answers that could not be read."""

    known: list[tuple[str, Verdict, Site]] = field(default_factory=list)
    unread: list[Site] = field(default_factory=list)

    def add(self, name: str, verdict: Verdict, site: Site) -> None:
        self.known.append((name, verdict, site))


class Routes:
    def __init__(self, judge: Judge) -> None:
        self.judge = judge
        self.interp = judge.interp
        self.record = judge.interp.record

    def tool_nodes(self, impl: str) -> list[tuple[GraphFlow, str, Site]]:
        """The graph nodes that run this tool, with the place of the `ToolNode`."""
        found = []
        for site in sorted(self.record.graphs):
            flow = self.record.graphs[site]
            for name, node in sorted(flow.nodes.items()):
                for atom in sorted(node.values, key=repr):
                    if (
                        isinstance(atom, Inst)
                        and atom.kind == TOOL_NODE
                        and impl in self._impls(atom)
                    ):
                        found.append((flow, name, atom.site))
        return found

    def _impls(self, node: Inst) -> set[str]:
        heap = self.interp.heap
        found = set()
        for tool in heap.get(node.site, "tools"):
            held = heap.get(tool.site, "impl") if isinstance(tool, Inst) else frozenset({tool})
            found |= {a.qual for a in held if isinstance(a, Func)}
        return found

    def to_function(self, key: CtxKey, q: Question) -> list[Route]:
        """The least protected route to a function the graph runs as a node.

        Empty if no graph runs it, or if the node calls the model itself.
        """
        found = []
        for site in sorted(self.record.graphs):
            flow = self.record.graphs[site]
            for name, node in sorted(flow.nodes.items()):
                mine = any(isinstance(a, Func) and a.qual == key[0] for a in node.values)
                if not mine or node.site != key[1] or self._runs_model(flow, name, q.context):
                    continue
                route = self.to_tool(flow, name, q) or self._search(flow, START, name, q)
                if route is None:
                    why = "no way from the model to this node of the graph was found"
                    doubt = unclear({WHOLE}, Note(node.site.file, node.site.line, "unread", why))
                    route = Route((name,), doubt)
                found.append(route)
        return sorted(found, key=_openness, reverse=True)[:1]

    def to_tool(self, flow: GraphFlow, target: str, q: Question) -> Route | None:
        """The least protected route from the model of `q` to the node `target`."""
        starts = [n for n in sorted(flow.nodes) if self._runs_model(flow, n, q.context)]
        if not starts:
            return None
        best: Route | None = None
        for start in starts:
            found = self._search(flow, start, target, q)
            if found is not None and (best is None or _openness(found) > _openness(best)):
                best = found
        return best

    def _search(self, flow: GraphFlow, start: str, target: str, q: Question) -> Route | None:
        """Shortest route per level: first with open edges only, then with unclear ones too."""
        levels = (0, 1, 2)
        for level in levels:
            todo: deque[tuple[str, Route]] = deque([(start, Route((start,), NOTHING))])
            seen = {start}
            while todo:
                name, route = todo.popleft()
                for edge in self.edges(flow, name, q):
                    if edge.verdict.impossible or _closed(edge.verdict) > level:
                        continue
                    onward = Route(
                        (*route.nodes, edge.end),
                        every([route.verdict, edge.verdict]),
                        (*route.sites, edge.site),
                    )
                    if edge.end == target:
                        return onward
                    if edge.end not in seen:
                        seen.add(edge.end)
                        todo.append((edge.end, onward))
        return None

    def _runs_model(self, flow: GraphFlow, name: str, context: str) -> bool:
        call = self.record.contexts.get(context)
        if call is None:
            return False
        started = {a.qual for a in flow.nodes[name].values if isinstance(a, Func)}
        seen = set(started)
        while started:
            started = {
                step.callee[0] for step in self.record.steps.values() if step.caller[0] in started
            } - seen
            seen |= started
        return bool(seen & call.functions)

    # Edges ------------------------------------------------------------------------------

    def edges(self, flow: GraphFlow, name: str, q: Question) -> list[Edge]:
        found: list[Edge] = []
        unread: list[Site] = []
        for start, end in sorted(flow.edges):
            if start == name and (name in flow.nodes or name == START):
                place = flow.nodes.get(name) or flow.nodes.get(end)
                if place is not None:
                    found.append(Edge(end, NOTHING, place.site))
        for start, site in sorted(flow.branches):
            if start != name:
                continue
            branch = flow.branches[start, site]
            answers = self._answers(branch.path, site, q)
            names = branch.mapping or {}
            found += [Edge(names.get(a, a), verdict, where) for a, verdict, where in answers.known]
            if answers.unread and names:
                found += [Edge(end, _unknown(site), site) for end in sorted(set(names.values()))]
            else:
                unread += answers.unread
        node = flow.nodes.get(name)
        if node is not None:
            answers = self._commands(node.values, node.site, q)
            found += [Edge(end, verdict, where) for end, verdict, where in answers.known]
            unread += answers.unread
        for site in [*unread, *sorted(flow.unread)]:
            # Somewhere the next node is not known: it may be any of them.
            found += [Edge(end, _unknown(site), site) for end in sorted(flow.nodes)]
        return [self._paused(flow, name, edge) for edge in found if edge.end != END]

    def _paused(self, flow: GraphFlow, start: str, edge: Edge) -> Edge:
        for held, name in ((flow.paused_before, edge.end), (flow.paused_after, start)):
            site = held.get(name) or held.get(EVERY_NODE)
            if site is not None:
                note = Note(site.file, site.line, "interrupt", "the graph stops for a person first")
                return Edge(edge.end, every([edge.verdict, strong({WHOLE}, note)]), edge.site)
        return edge

    def _answers(self, path: set[Atom], site: Site, q: Question) -> _Answers:
        """Which nodes a path function can pick, and what each answer depends on."""
        out = _Answers()
        for atom in sorted(path, key=repr):
            if isinstance(atom, Ext) and atom.path in TOOLS_CONDITIONS:
                out.add("tools", NOTHING, site)
                out.add(END, NOTHING, site)
            elif isinstance(atom, Func):
                self._function(atom, site, q, out, command=False)
            else:
                out.unread.append(site)
        return out

    def _commands(self, values: set[Atom], site: Site, q: Question) -> _Answers:
        """Where a node function sends the graph itself, with `Command(goto=...)`."""
        out = _Answers()
        for atom in sorted(values, key=repr):
            if isinstance(atom, Func):
                self._function(atom, site, q, out, command=True)
        return out

    def _function(
        self, atom: Func, site: Site, q: Question, out: _Answers, *, command: bool
    ) -> None:
        key: CtxKey = (atom.qual, site, "")
        if key not in self.interp.envs:
            out.unread.append(site)
            return
        scope = self.judge.scope(key)
        for way in scope.flow.exits:
            if way.value is None:
                continue
            for value, conds in self._arms(scope, way.value, way.conds):
                goto = self._goto(scope, value) if command else None
                arms = [(value, conds)] if goto is None else self._arms(scope, goto, conds)
                for arm, needed in arms:
                    names = self._targets(scope, arm, command=command and goto is None)
                    if names is None:
                        out.unread.append(scope.walker.site(arm))
                        continue
                    verdict = self.judge.all_of(scope, needed, q, 0) if names else NOTHING
                    for name in names:
                        out.add(name, verdict, scope.walker.site(arm))

    def _goto(self, scope: Scope, value: ast.expr) -> ast.expr | None:
        """What `Command(goto=...)` is given, if the call is written right here."""
        made = scope.walker.ev(value)
        if not isinstance(value, ast.Call) or not any(
            isinstance(a, Inst) and a.kind == COMMAND for a in made
        ):
            return None
        return next((k.value for k in value.keywords if k.arg == "goto"), None)

    def _arms(self, scope: Scope, value: ast.expr, conds: Conds, depth: int = 0) -> list[Arm]:
        """`"tools" if ok else END` as two answers, also through names set in each branch."""
        if isinstance(value, ast.IfExp):
            return [
                *self._arms(scope, value.body, (*conds, Test(value.test, True)), depth),
                *self._arms(scope, value.orelse, (*conds, Test(value.test, False)), depth),
            ]
        if isinstance(value, ast.Name) and value.id not in scope.params and depth < MAX_DEPTH:
            set_at = scope.flow.names.get(value.id, [])
            if set_at and all(d.value is not None for d in set_at):
                return [
                    arm
                    for d in set_at
                    if d.value is not None
                    for arm in self._arms(scope, d.value, (*conds, *d.conds), depth + 1)
                ]
        return [(value, conds)]

    def _targets(self, scope: Scope, value: ast.expr, *, command: bool) -> list[str] | None:
        """The nodes an expression names. An empty list if it is not a `Command` at all."""
        values = unmarked(scope.walker.ev(value))
        if command:
            made = [a for a in values if isinstance(a, Inst) and a.kind == COMMAND]
            if not made:
                return []
            values = frozenset(v for a in made for v in self.interp.heap.get(a.site, "kw:goto"))
            if not values:
                return []
        found: set[str] = set()
        todo = list(values)
        while todo:
            atom = todo.pop()
            label = node_label(atom)
            if label is not None:
                found.add(label)
            elif isinstance(atom, ListV):
                todo += self.interp.heap.get(atom.site, ELEMENTS)
            elif isinstance(atom, Inst) and atom.kind == SEND:
                names = [
                    a.value for a in self.interp.heap.get(atom.site, "node") if isinstance(a, Str)
                ]
                if not names:
                    return None
                found |= set(names)
            else:
                return None
        return sorted(found) if found else None


def _unknown(site: Site) -> Verdict:
    note = Note(site.file, site.line, "unread", "the next node of the graph is not known")
    return unclear({WHOLE}, note)


def _closed(verdict: Verdict) -> int:
    """0: nothing stops the graph here. 1: not known. 2: a person has to agree."""
    if any(note.kind in ASKED for note in verdict.limits) and verdict.covered(WHOLE):
        return 2
    return 1 if WHOLE in verdict.unclear else 0


def _openness(route: Route) -> int:
    return 2 - _closed(route.verdict)
