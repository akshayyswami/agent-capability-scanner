"""What the analysis keeps: the heap of abstract objects, and the events the graph is built from.

Everything here only grows. An event found in an early round is completed in later rounds,
never replaced, so the result does not depend on the order the code is visited in.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from agent_capability_scanner.core.values import (
    CONTENTS,
    ELEMENTS,
    KEYS,
    Atom,
    DictV,
    Inst,
    ListV,
    Obj,
    Site,
    Taint,
    Values,
    one_row,
)

# A function analysed for one call site: (function, call site, tag). A function nobody in
# the project calls is analysed once with no call site, as an entry point.
CtxKey = tuple[str, Site | None, str]
ROOT = "entry"
TOOL = "tool"


class Heap:
    """The contents of dicts, lists and objects, by the site that creates them."""

    def __init__(self) -> None:
        self.cells: dict[Site, dict[str, set[Atom]]] = {}
        # The same content by what `deep` asks for: marks held here, and objects held here.
        self._marks: dict[Site, set[Taint]] = {}
        self._links: dict[Site, set[Site]] = {}
        self.version = 0
        self._deep: dict[Site, frozenset[Taint]] = {}
        self._deep_version = -1

    def get(self, site: Site, key: str) -> Values:
        return frozenset(self.cells.get(site, {}).get(key, ()))

    def entries(self, site: Site) -> dict[str, set[Atom]]:
        return self.cells.get(site, {})

    def add(self, site: Site, key: str, values: Values) -> bool:
        if not values:
            return False
        cell = self.cells.setdefault(site, {}).setdefault(key, set())
        if values <= cell:
            return False
        for atom in values - cell:
            if isinstance(atom, Taint):
                self._marks.setdefault(site, set()).add(atom)
            elif isinstance(atom, ListV | DictV | Obj | Inst):
                self._links.setdefault(site, set()).add(atom.site)
        cell |= values
        self.version += 1
        return True

    def iterate(self, values: Values) -> Values:
        """What a for loop over these values can bind."""
        found: set[Atom] = set()
        for atom in values:
            if isinstance(atom, ListV):
                found |= self.get(atom.site, ELEMENTS)
            elif isinstance(atom, DictV):
                found |= self.get(atom.site, KEYS)
            elif isinstance(atom, Inst):
                found.add(atom)
                found |= self.get(atom.site, CONTENTS)
            elif isinstance(atom, Taint):
                found.add(atom)
        return one_row(frozenset(found))

    def deep(self, values: Values) -> frozenset[Taint]:
        """Every taint reachable from these values through containers and objects."""
        if self._deep_version != self.version:
            self._deep = {}
            self._deep_version = self.version
        found: set[Taint] = set()
        for atom in values:
            if isinstance(atom, Taint):
                found.add(atom)
            elif isinstance(atom, ListV | DictV | Obj | Inst):
                found |= self._deep_site(atom.site)
        return frozenset(found)

    def _deep_site(self, start: Site) -> frozenset[Taint]:
        cached = self._deep.get(start)
        if cached is not None:
            return cached
        found: set[Taint] = set()
        seen = {start}
        todo = [start]
        while todo:
            site = todo.pop()
            found |= self._marks.get(site, set())
            new = self._links.get(site, set()) - seen
            seen |= new
            todo.extend(new)
        result = frozenset(found)
        self._deep[start] = result
        return result


@dataclass
class ModelCall:
    """A place where a model reads a context and may answer with tool calls."""

    node_id: str
    site: Site
    api: str
    provider: str
    function: str
    inputs: set[Atom] = field(default_factory=set)
    tools: set[Atom] = field(default_factory=set)
    tools_given: bool = False
    functions: set[str] = field(default_factory=set)
    # Functions whose return values reach this context (MCP resources and prompts).
    input_functions: set[str] = field(default_factory=set)


@dataclass
class SourceEvent:
    node_id: str
    site: Site
    kind: str
    api: str
    function: str
    # What the read was given, as marks: a lookup by a name the model wrote.
    asked_with: set[Atom] = field(default_factory=set)


@dataclass
class EffectEvent:
    node_id: str
    site: Site
    kind: str
    api: str
    function: str
    func_qual: str
    detail: dict[str, str | bool] = field(default_factory=dict)
    arguments: dict[str, set[Atom]] = field(default_factory=dict)
    control: set[Atom] = field(default_factory=set)
    guards: set[tuple[str, str]] = field(default_factory=set)
    # A request that only reads counts as an effect when the model sets one of these.
    requires_model: tuple[str, ...] = ()


@dataclass
class CallEvent:
    """A call from one project function to another."""

    caller: str
    callee: str
    site: Site
    args: set[Atom] = field(default_factory=set)
    control: set[Atom] = field(default_factory=set)
    guards: set[tuple[str, str]] = field(default_factory=set)


@dataclass
class Step:
    """A call between two contexts, with what it passes. `CallEvent` merges these."""

    caller: CtxKey
    callee: CtxKey
    site: Site
    args: set[Atom] = field(default_factory=set)
    control: set[Atom] = field(default_factory=set)


@dataclass
class Occurrence:
    """A side effect as seen in one calling context."""

    key: CtxKey
    effect: str
    site: Site
    arguments: dict[str, set[Atom]] = field(default_factory=dict)
    control: set[Atom] = field(default_factory=set)


@dataclass
class LeakEvent:
    """A value that should stay out of prompts and logs, where the code first reads it."""

    node: str
    kind: str
    site: Site
    label: str
    origin: str
    function: str


@dataclass
class RuleEvent:
    """Text in the code that restricts what a model may do."""

    node: str
    site: Site
    sentences: tuple[str, ...]


@dataclass
class LogEvent:
    site: Site
    api: str
    function: str
    key: CtxKey
    args: set[Atom] = field(default_factory=set)


@dataclass
class PersonAsked:
    """A prompt a person answers. `shown` is what the prompt holds, `control` what led to it."""

    node: str
    site: Site
    api: str
    shown: set[Atom] = field(default_factory=set)
    control: set[Atom] = field(default_factory=set)
    keys: set[CtxKey] = field(default_factory=set)


@dataclass
class GraphNode:
    """A node of a LangGraph graph: the functions or tool nodes that run there."""

    name: str
    site: Site
    values: set[Atom] = field(default_factory=set)


@dataclass
class GraphBranch:
    """`add_conditional_edges`: a function picks the next node, through `mapping` if given."""

    site: Site
    path: set[Atom] = field(default_factory=set)
    mapping: dict[str, str] | None = None


@dataclass
class GraphFlow:
    """The nodes and edges of one LangGraph graph, as the code adds them."""

    nodes: dict[str, GraphNode] = field(default_factory=dict)
    edges: set[tuple[str, str]] = field(default_factory=set)
    branches: dict[tuple[str, Site], GraphBranch] = field(default_factory=dict)
    # Nodes the graph stops before or after, for a person to resume it. "*" is every node.
    paused_before: dict[str, Site] = field(default_factory=dict)
    paused_after: dict[str, Site] = field(default_factory=dict)
    # Parts of the graph whose node names the analysis could not read.
    unread: set[Site] = field(default_factory=set)


@dataclass
class RegisteredTool:
    """A tool registered with a framework that runs it, such as an MCP server."""

    site: Site
    name: str
    framework: str
    impl: str
    offered_by: set[str] = field(default_factory=set)


@dataclass
class Record:
    contexts: dict[str, ModelCall] = field(default_factory=dict)
    sources: dict[str, SourceEvent] = field(default_factory=dict)
    effects: dict[str, EffectEvent] = field(default_factory=dict)
    calls: dict[tuple[str, str, Site], CallEvent] = field(default_factory=dict)
    registered: dict[tuple[Site, str], RegisteredTool] = field(default_factory=dict)
    # Calls into packages the catalog does not describe: (function, site) -> (package, args).
    unknown_calls: dict[tuple[str, Site], tuple[str, set[Atom]]] = field(default_factory=dict)
    not_checked: dict[tuple[Site, str], set[CtxKey]] = field(default_factory=dict)
    steps: dict[tuple[CtxKey, CtxKey, Site], Step] = field(default_factory=dict)
    occurrences: dict[tuple[CtxKey, str], Occurrence] = field(default_factory=dict)
    leaks: dict[str, LeakEvent] = field(default_factory=dict)
    rules: dict[str, RuleEvent] = field(default_factory=dict)
    logs: dict[tuple[Site, CtxKey], LogEvent] = field(default_factory=dict)
    asked: dict[str, PersonAsked] = field(default_factory=dict)
    graphs: dict[Site, GraphFlow] = field(default_factory=dict)
    # Agents that pause before their tools: context id -> where that is set.
    paused_agents: dict[str, Site] = field(default_factory=dict)
    # Agents with a per-tool approval setting: context id -> tool name -> where.
    approved_tools: dict[str, dict[str, Site]] = field(default_factory=dict)
    # Code between a model and its tools that is not read: agent or tool node -> where.
    hooks: dict[str, Site] = field(default_factory=dict)
    # Branches that run for one tool: (context id, tool name).
    handled: set[tuple[str, str]] = field(default_factory=set)
    # What the code has shown on screen, by calling context and place.
    printed: dict[CtxKey, dict[Site, set[Atom]]] = field(default_factory=dict)
    # Leak values a call takes out of a text (`text.replace(key, "***")`), by call.
    removed: dict[tuple[CtxKey, Site], set[str]] = field(default_factory=dict)
