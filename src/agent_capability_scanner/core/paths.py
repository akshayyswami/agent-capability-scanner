"""From untrusted text to a side effect: find each way and say what stands in it.

A path has three parts. A source reaches a model (edges of the graph). The model's output
reaches a side effect (calls in the code, followed backwards from the effect, one caller at a
time). And on each of those calls there may be a check. Each way through the code is judged on
its own: a confirmation in one caller does not protect another.
"""

from __future__ import annotations

import ast
from collections import deque
from collections.abc import Iterable
from dataclasses import dataclass, field, replace

from agent_capability_scanner.core.conditions import AllOf, AnyOf, Cond, Test
from agent_capability_scanner.core.graph import GraphBuilder, ToolNode
from agent_capability_scanner.core.guards import APPROVAL, Judge, Scope
from agent_capability_scanner.core.record import (
    TOOL,
    EffectEvent,
    Occurrence,
    SourceEvent,
    Step,
)
from agent_capability_scanner.core.routes import Routes
from agent_capability_scanner.core.targets import STATE_CHANGES, chosen_by, targets
from agent_capability_scanner.core.values import Atom, Site, model_taints, strings
from agent_capability_scanner.core.verdicts import (
    IDENTITY,
    WHOLE,
    Note,
    Question,
    Verdict,
    every,
    strong,
    unclear,
)
from agent_capability_scanner.core.watch import CtxKey

# Routes looked at from one effect to one model, those cut for length among them.
MAX_CHAINS = 1000
MAX_LINKS = 40
# Model calls that run the tools themselves.
RUNS_TOOLS = ("langgraph.create_react_agent", "langchain.create_agent", "mcp.server")
OPEN, UNCLEAR, LIMITED = "open", "unclear", "limited"
UNTRUSTED_EXCEPT = ("user-input",)


@dataclass(frozen=True)
class Link:
    """One function on the way, and the place in it where the next step is taken."""

    key: CtxKey
    site: Site


Chain = tuple[Link, ...]


@dataclass(frozen=True)
class Hop:
    """One step of the path as it is reported."""

    file: str
    line: int
    what: str


@dataclass
class Way:
    """One way from a model to an effect, judged."""

    context: str
    chain: Chain
    state: str
    verdict: Verdict
    controls: dict[str, tuple[str, ...]]
    # What limits it, when the model has no say in the target at all.
    fixed: str = ""
    decides: tuple[Note, ...] = ()
    nodes: tuple[str, ...] = ()
    orphan: bool = False

    @property
    def length(self) -> int:
        return len(self.chain)


@dataclass
class Action:
    """Everything known about one tool (or none) and one effect."""

    tool: ToolNode | None
    effect: EffectEvent
    ways: list[Way] = field(default_factory=list)

    @property
    def state(self) -> str:
        states = {way.state for way in self.ways}
        return next(s for s in (OPEN, UNCLEAR, LIMITED) if s in states)

    def best(self) -> Way:
        """The way to show: the least protected one, and the shortest of those."""
        mine = [way for way in self.ways if way.state == self.state]
        return min(mine, key=lambda w: (w.length, repr(w.chain), w.context))


class Paths:
    def __init__(self, builder: GraphBuilder, judge: Judge) -> None:
        self.builder = builder
        self.judge = judge
        self.interp = builder.interp
        self.record = builder.record
        self.routes = Routes(judge)
        self.overflow: set[str] = set()
        self.callers: dict[CtxKey, list[Step]] = {}
        for step in self.record.steps.values():
            if builder.live(step.caller):
                self.callers.setdefault(step.callee, []).append(step)
        for steps in self.callers.values():
            steps.sort(key=lambda s: (s.site, repr(s.caller)))
        self.upstream: dict[str, list[str]] = {}
        for kind, start, end in sorted(builder.edges):
            if kind in ("flows-into", "read-by", "returns-to"):
                self.upstream.setdefault(end, []).append(start)
        self._sources: dict[str, dict[str, list[str]]] = {}

    # Sources ----------------------------------------------------------------------------

    def sources(self, context: str) -> dict[str, list[str]]:
        """Sources whose text reaches this model, each with the graph nodes on the way."""
        if context not in self._sources:
            paths = {context: [context]}
            todo = deque([context])
            while todo:
                node = todo.popleft()
                for start in self.upstream.get(node, ()):
                    if start not in paths:
                        paths[start] = [start, *paths[node]]
                        todo.append(start)
            self._sources[context] = {n: p for n, p in paths.items() if n in self.builder.sources}
        return self._sources[context]

    def untrusted(self, context: str) -> dict[str, list[str]]:
        kinds = self.builder.sources
        found = {
            node: path
            for node, path in self.sources(context).items()
            if kinds[node].kind not in UNTRUSTED_EXCEPT
        }
        call = self.record.contexts[context]
        if not found and call.provider == "mcp":
            # A server does not see what its client's model has read, only what it asks for.
            node = call.site.node_id("client")
            self.builder.sources.setdefault(
                node, SourceEvent(node, call.site, "mcp-client", call.api, call.function)
            )
            found[node] = [node, context]
        return found

    def foreign(self, context: str) -> list[str]:
        """Packages the analysis does not know whose data reaches this model."""
        inputs = self.interp.deep(frozenset(self.record.contexts[context].inputs))
        return sorted({t.node for t in inputs if t.kind == "outside"})

    # Chains -----------------------------------------------------------------------------

    def chains(self, occurrence: Occurrence, context: str) -> list[Chain]:
        """Every way the model's output comes to this effect, outermost function first."""
        found: list[Chain] = []
        makers = self.record.contexts[context].functions
        cut = 0
        todo: list[Chain] = [(Link(occurrence.key, occurrence.site),)]
        while todo:
            chain = todo.pop()
            key = chain[0].key
            if len(found) + cut >= MAX_CHAINS:
                self.overflow.add(occurrence.effect)
                break
            if len(chain) > MAX_LINKS:
                # Only this route: the others are still to be looked at.
                self.overflow.add(occurrence.effect)
                cut += 1
                continue
            steps = [] if key[2] == TOOL else self.callers.get(key, [])
            carrying = [s for s in steps if context in self._models(s.args)]
            if not carrying and key[0] not in makers:
                carrying = [s for s in steps if context in self._models(s.control)]
            on_chain = {link.key for link in chain}
            onward = [s for s in carrying if s.caller not in on_chain]
            if not onward:
                found.append(chain)
            todo += [(Link(s.caller, s.site), *chain) for s in reversed(onward)]
        return found

    def _models(self, values: Iterable[Atom]) -> frozenset[str]:
        return model_taints(self.interp.deep(frozenset(values)))

    # Actions ----------------------------------------------------------------------------

    def actions(self) -> list[Action]:
        found: dict[tuple[str, str], Action] = {}
        effects = {e.node_id: e for e in self.builder.effect_nodes}
        order = sorted(self.record.occurrences.items(), key=lambda item: repr(item[0]))
        for (key, effect_id), occurrence in order:
            effect = effects.get(effect_id)
            if effect is None or not self.builder.live(key):
                continue
            passed = {a for values in occurrence.arguments.values() for a in values}
            for context in sorted(self._models(passed | occurrence.control)):
                for chain in self.chains(occurrence, context):
                    for tool in self.tools_on(chain, effect, context):
                        way = self.judged(effect, occurrence, context, chain, tool)
                        if way is None:
                            continue
                        name = tool.node_id if tool else f"drives:{context}"
                        action = found.setdefault((name, effect_id), Action(tool, effect))
                        action.ways.append(way)
        for action in found.values():
            self._asks_permission(action)
            if any(not way.orphan for way in action.ways):
                action.ways = [way for way in action.ways if not way.orphan]
        return [found[name] for name in sorted(found)]

    def _asks_permission(self, action: Action) -> None:
        """A request to a policy service is the check itself, as far as its name tells."""
        effect = action.effect
        if effect.kind != "outbound-request" or effect.site not in self.judge.consulted:
            return
        info = self.interp.project.functions.get(effect.func_qual)
        url = " ".join(strings(frozenset(effect.arguments.get("url", ()))))
        if not APPROVAL.search(f"{info.name if info else ''} {url}"):
            return
        for way in action.ways:
            if way.state == OPEN:
                doubt = _unread(
                    effect.site, "the request looks like a question to a policy service"
                )
                way.state, way.verdict = UNCLEAR, every([way.verdict, doubt])

    def tools_on(
        self, chain: Chain, effect: EffectEvent, context: str
    ) -> list[ToolNode] | list[None]:
        """The tool this chain runs: the outermost function that implements one."""
        offered = [t for t in self.builder.tool_nodes if context in t.offered_by]
        for link in chain:
            mine = [t for t in offered if link.key[0] in t.impls]
            if mine:
                return mine
        inline = [t for t in offered if effect.node_id in t.inline]
        return inline or [None]

    def judged(
        self,
        effect: EffectEvent,
        occurrence: Occurrence,
        context: str,
        chain: Chain,
        tool: ToolNode | None,
    ) -> Way | None:
        q = self.question(context, effect.kind, tool.name if tool else "")
        marks = targets(effect, occurrence.arguments, self.interp.heap)
        controls = {
            name: tuple(sorted(chosen))
            for name, held in marks.items()
            if (chosen := chosen_by(held, context))
        }
        wanted = {part for parts in controls.values() for part in parts}
        checks = [self.judge.at(link.key, link.site, q) for link in chain]
        nodes: tuple[str, ...] = ()
        orphan = False
        if chain[0].key[2] == TOOL and tool is not None:
            entry, nodes, orphan = self.entry(chain[0].key[0], context, tool, q)
            checks.insert(0, entry)
        else:
            for link in chain:
                for route in self.routes.to_function(link.key, _between_nodes(q)):
                    checks.insert(0, route.verdict)
                    nodes = nodes or route.nodes
        verdict = every(checks)
        if verdict.impossible:
            return None
        way = Way(context, chain, OPEN, verdict, controls, nodes=nodes, orphan=orphan)
        if not wanted:
            passed = {a for values in occurrence.arguments.values() for a in values}
            writes = context in self._models(passed)
            if tool is None:
                again = replace(q, deciding=True)
                entries = checks[: len(checks) - len(chain)]
                checks = [self.judge.at(link.key, link.site, again) for link in chain]
                way.verdict = every([*entries, *checks])
                decided = self.decision(way, effect)
                if decided is not None or not writes:
                    return decided
            way.state = LIMITED
            way.fixed = "fixed-target" if writes else "fixed-arguments"
        elif all(verdict.covered(part) for part in wanted):
            way.state = LIMITED
        elif all(verdict.maybe(part) for part in wanted):
            way.state = UNCLEAR
        return way

    def question(self, context: str, kind: str, tool: str) -> Question:
        kinds = self.builder.sources
        reaching = self.sources(context)
        return Question(
            context,
            kind,
            tool,
            frozenset(n for n in reaching if kinds[n].kind not in UNTRUSTED_EXCEPT),
            frozenset(n for n in reaching if kinds[n].kind in UNTRUSTED_EXCEPT),
        )

    def entry(
        self, impl: str, context: str, tool: ToolNode, q: Question
    ) -> tuple[Verdict, tuple[str, ...], bool]:
        """What a framework does between the model's answer and the tool."""
        call = self.record.contexts[context]
        if call.api in RUNS_TOOLS or call.api.endswith("tool_runner"):
            paused = self.record.paused_agents.get(context)
            paused = paused or self.record.approved_tools.get(context, {}).get(tool.name)
            if paused is not None:
                return _asks(paused, "the agent stops for a person before this tool"), (), False
            hook = self.record.hooks.get(context)
            if hook is not None:
                return _unread(hook, "code that runs before the tools is not read"), (), False
            return Verdict(), (), False
        found: list[tuple[Verdict, tuple[str, ...]]] = []
        for flow, name, site in self.routes.tool_nodes(impl):
            hook = self.record.hooks.get(site.node_id("context"))
            route = self.routes.to_tool(flow, name, _between_nodes(q))
            if hook is not None:
                found.append((_unread(hook, "code that wraps the tool calls is not read"), ()))
            elif route is None:
                why = "no way from the model to the node that runs this tool was found"
                found.append((_unread(flow.nodes[name].site, why), ()))
            else:
                found.append((route.verdict, route.nodes))
        if not found:
            why = f"no code found that runs the tool '{tool.name}'"
            return _unread(tool.site, why), (), True
        verdict, nodes = min(
            found, key=lambda item: (item[0].covered(WHOLE), bool(item[0].unclear))
        )
        return verdict, nodes, False

    # Decisions --------------------------------------------------------------------------

    def decision(self, way: Way, effect: EffectEvent) -> Way | None:
        """`if reply == "approve": db.execute(...)`: the model decides, the code fills in."""
        if effect.kind not in STATE_CHANGES:
            return None
        found: list[Note] = []
        for link in way.chain:
            scope = self.judge.scope(link.key)
            conds = scope.flow.at(link.site.line, link.site.col)
            found += self._decided_by(scope, conds, way.context)
        if not found:
            return None
        way.decides = tuple(sorted(set(found)))
        way.controls = {"whether it runs": (WHOLE,)}
        if way.verdict.covered(WHOLE):
            way.state = LIMITED
        elif way.verdict.maybe(WHOLE):
            way.state = UNCLEAR
        return way

    def _decided_by(self, scope: Scope, conds: Iterable[Cond], context: str) -> list[Note]:
        found: list[Note] = []
        for cond in conds:
            if isinstance(cond, AllOf | AnyOf):
                found += self._decided_by(scope, cond.parts, context)
            elif isinstance(cond, Test):
                for node in _leaves(cond.expr):
                    if self._is_answer(scope, node, context):
                        note = self.judge.note(scope, node, "decision", "is the model's decision")
                        found.append(note)
        return found

    def _is_answer(self, scope: Scope, node: ast.expr, context: str) -> bool:
        """A comparison of the model's answer with fixed text, or a yes/no field of it."""
        marks = {
            t
            for t in self.interp.deep(scope.walker.ev(node))
            if t.kind == "model" and t.node == context
        }
        marks = {t for t in marks if t.part.strip(".[]") not in IDENTITY | PLUMBING}
        if not marks:
            return False
        if isinstance(node, ast.Compare):
            return any(
                isinstance(n, ast.Constant) and isinstance(n.value, str | bool | int | float)
                for side in [node.left, *node.comparators]
                for n in ast.walk(side)
            )
        return isinstance(node, ast.Call) or any(
            t.part and t.part.strip(".[]") not in ("content", "text", "output_text") for t in marks
        )

    # Reporting --------------------------------------------------------------------------

    def hops(self, action: Action, way: Way) -> list[Hop]:
        """The whole path, from the source to the effect."""
        hops: list[Hop] = []
        ways_in = self.untrusted(way.context)
        if ways_in:
            first = min(ways_in, key=lambda n: (len(ways_in[n]), n))
            hops += self._graph_hops(ways_in[first])
        tool = action.tool
        if tool is not None:
            hops.append(
                Hop(tool.site.file, tool.site.line, f"the model can call the tool {tool.name}")
            )
        if len(way.nodes) > 1:
            site = self._node_site(way)
            hops.append(Hop(site.file, site.line, f"the graph goes {' -> '.join(way.nodes)}"))
        for link, onward in zip(way.chain, way.chain[1:], strict=False):
            name = self._name(link.key)
            hops.append(
                Hop(link.site.file, link.site.line, f"{name} calls {self._name(onward.key)}")
            )
        effect = action.effect
        hops.append(
            Hop(effect.site.file, effect.site.line, f"{effect.api}: {EFFECTS[effect.kind]}")
        )
        return hops

    def _node_site(self, way: Way) -> Site:
        for flow in self.record.graphs.values():
            if way.nodes[-1] in flow.nodes and way.nodes[0] in flow.nodes:
                return flow.nodes[way.nodes[-1]].site
        return way.chain[0].site

    def _name(self, key: CtxKey) -> str:
        info = self.interp.project.functions.get(key[0])
        return f"{info.display}()" if info else "the module"

    def _graph_hops(self, path: list[str]) -> list[Hop]:
        hops = []
        tools = {t.node_id: t for t in self.builder.tool_nodes}
        for node in path:
            source = self.builder.sources.get(node)
            context = self.record.contexts.get(node)
            if source is not None:
                what = f"{SOURCES.get(source.kind, source.kind)} ({source.api})"
                hops.append(Hop(source.site.file, source.site.line, what))
            elif node in tools:
                tool = tools[node]
                what = f"the tool {tool.name} returns it to the model"
                hops.append(Hop(tool.site.file, tool.site.line, what))
            elif context is not None:
                what = f"a model reads it ({context.api})"
                hops.append(Hop(context.site.file, context.site.line, what))
        return hops


PLUMBING = frozenset({"tool_calls", "choices", "message", "messages", "function"})
EFFECTS = {
    "shell": "runs a shell command",
    "process": "starts a program",
    "code-execution": "runs code",
    "database-write": "writes to a database",
    "email": "sends mail",
    "message": "sends a message",
    "outbound-request": "sends a request",
    "file-write": "writes a file",
    "file-delete": "deletes a file",
    "cloud-write": "changes something in the cloud",
}
SOURCES = {
    "file": "text is read from a file",
    "web": "text is read from the web",
    "email": "mail is read",
    "database": "rows are read from a database",
    "document": "a document is read",
    "retrieval": "documents are retrieved",
    "http-request": "a web request comes in",
    "cloud-event": "the cloud calls the function with an event",
    "process-output": "the output of a program is read",
    "mcp-response": "an MCP server answers",
    "mcp-client": "an MCP client sends arguments its model chose",
    "cloud": "data is read from the cloud",
    "hosted-tool": "a tool of the model provider reads outside text",
}


def _leaves(expr: ast.expr) -> list[ast.expr]:
    if isinstance(expr, ast.BoolOp):
        return [leaf for value in expr.values for leaf in _leaves(value)]
    if isinstance(expr, ast.UnaryOp) and isinstance(expr.op, ast.Not):
        return _leaves(expr.operand)
    return [expr]


def _between_nodes(q: Question) -> Question:
    return replace(q, between_nodes=True)


def _asks(site: Site, text: str) -> Verdict:
    return strong({WHOLE}, Note(site.file, site.line, "interrupt", text))


def _unread(site: Site, text: str) -> Verdict:
    return unclear({WHOLE}, Note(site.file, site.line, "unread", text))
