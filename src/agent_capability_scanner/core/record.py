"""What the analysis keeps: the heap of abstract objects, and the events the graph is built from.

Everything here only grows. An event found in an early round is completed in later rounds,
never replaced, so the result does not depend on the order the code is visited in.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from agent_capability_scanner.core.values import (
    CONTENTS,
    ELEMENTS,
    EMPTY,
    KEYS,
    Atom,
    DictV,
    Inst,
    ListV,
    Meth,
    Obj,
    Site,
    Sorted,
    Str,
    Taint,
    Values,
    one_row,
    union,
    without_columns,
)
from agent_capability_scanner.core.watch import Cells, CtxKey, Watch

ROOT = "entry"
# What an entry in `Record.open_points` is about: rows of a class that is not known, or a value
# that is given to the database and is not known.
ROWS_OF = "rows"
GIVEN = "given"
TOOL = "tool"
# How many values `Heap` remembers something about before it forgets. This only bounds memory.
MAX_REMEMBERED = 2_000_000


class Heap:
    """The contents of dicts, lists and objects, by the site that creates them."""

    def __init__(self, watch: Watch) -> None:
        self.watch = watch
        self.cells: dict[Site, Cells[str]] = {}
        # Every mark has a number. A set of marks is an integer with those bits set, so that
        # joining two sets is one operation.
        self._numbers: dict[Taint, int] = {}
        self._marks: list[Taint] = []
        # The marks reachable from a site, and the sites that hold a link to it. Both are
        # kept up to date by `add`, so `deep` never walks the heap.
        self._reach: dict[Site, int] = {}
        self._holders: dict[Site, set[Site]] = {}
        # Which version of a dict was copied into another: (to, from).
        self._merged: dict[tuple[Site, Site], int] = {}
        self._sets: dict[int, frozenset[Taint]] = {}
        # What was already worked out about a set of values.
        self._sorted: dict[Values, Sorted] = {}
        self._deep: dict[Values, frozenset[Taint]] = {}
        self._methods: dict[tuple[Values, str], Values] = {}
        self._remembered = 0

    def _table(self, site: Site) -> Cells[str]:
        table = self.cells.get(site)
        if table is None:
            table = self.cells[site] = Cells()
        return table

    def get(self, site: Site, key: str) -> Values:
        return self.watch.get(self._table(site), key) or EMPTY

    def entries(self, site: Site) -> Cells[str]:
        return self.watch.every(self._table(site))

    def merge(self, site: Site, source: Site) -> None:
        """Copy every entry of one dict into another, unless that was done already."""
        entries = self.entries(source)
        version = entries.version
        if self._merged.get((site, source)) != version:
            for entry, values in list(entries.items()):
                self.add(site, entry, values)
            self._merged[site, source] = version

    def add(self, site: Site, key: str, values: Values) -> None:
        if not values:
            return
        table = self._table(site)
        before = table.get(key, EMPTY)
        if not self.watch.grow(table, key, values):
            return
        marks = 0
        for atom in values - before:
            if isinstance(atom, Taint):
                marks |= 1 << self._number(atom)
            elif isinstance(atom, ListV | DictV | Obj | Inst):
                holders = self._holders.setdefault(atom.site, set())
                if site not in holders:
                    holders.add(site)
                    marks |= self._reach.get(atom.site, 0)
        self._spread(site, marks)

    def _spread(self, site: Site, marks: int) -> None:
        """Tell every site that leads to this one about new marks."""
        todo = [(site, marks)]
        while todo:
            site, marks = todo.pop()
            held = self._reach.get(site, 0)
            new = marks & ~held
            if new:
                self._reach[site] = held | new
                self._deep.clear()
                self.watch.wrote(site)
                todo += [(holder, new) for holder in self._holders.get(site, ())]

    def _number(self, mark: Taint) -> int:
        number = self._numbers.get(mark)
        if number is None:
            number = self._numbers[mark] = len(self._marks)
            self._marks.append(mark)
        return number

    def iterate(self, values: Values) -> Values:
        """What a for loop over these values can bind."""
        kinds = self.sorted(values)
        parts = [self.one_row(kinds.taints)]
        parts += [self.one_row(self.get(atom.site, ELEMENTS)) for atom in kinds.lists]
        parts += [self.one_row(self.get(atom.site, KEYS)) for atom in kinds.dicts]
        parts += [self.one_row(self.get(atom.site, CONTENTS)) for atom in kinds.insts]
        return union(*parts, kinds.items)

    def one_row(self, values: Values) -> Values:
        return one_row(values) if values and self.sorted(values).columns else values

    def without_columns(self, values: Values) -> Values:
        return without_columns(values) if values and self.sorted(values).columns else values

    def deep(self, values: Values) -> frozenset[Taint]:
        """Every taint reachable from these values through containers and objects."""
        kinds = self.sorted(values)
        self.watch.read_all(kinds.sites)
        found = self._deep.get(values)
        if found is None:
            marks = 0
            for mark in kinds.taints:
                marks |= 1 << self._number(mark)
            for site in kinds.sites:
                marks |= self._reach.get(site, 0)
            found = self._deep[values] = self._set_of(marks)
        return found

    def methods(self, values: Values, name: str) -> Values:
        """`name` of the strings, lists and dicts among the values."""
        found = self._methods.get((values, name))
        if found is None:
            kinds = self.sorted(values)
            plain: list[Str | ListV | DictV] = [*kinds.texts, *kinds.lists, *kinds.dicts]
            found = self._methods[values, name] = frozenset(Meth(atom, name) for atom in plain)
        return found

    def sorted(self, values: Values) -> Sorted:
        """The values by type."""
        found = self._sorted.get(values)
        if found is None:
            self._remembered += len(values)
            if self._remembered > MAX_REMEMBERED:
                self._sorted.clear()
                self._deep.clear()
                self._methods.clear()
                self._remembered = len(values)
            found = self._sorted[values] = Sorted(values)
        return found

    def _set_of(self, marks: int) -> frozenset[Taint]:
        found = self._sets.get(marks)
        if found is None:
            held = []
            left = marks
            while left:
                lowest = left & -left
                held.append(self._marks[lowest.bit_length() - 1])
                left ^= lowest
            found = self._sets[marks] = frozenset(held)
        return found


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
class RecordEvent:
    """A request or a file that the code reads as one record."""

    node: str
    site: Site
    function: str
    # The outside data it was made from.
    sources: set[str] = field(default_factory=set)
    # The personal and secret fields the code reads from it: name -> the leaks of those reads.
    fields: dict[str, set[str]] = field(default_factory=dict)
    # Fields the code takes out of it or writes over.
    replaced: set[str] = field(default_factory=set)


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
    # The same for what a later round can still find out: the last evaluation decides.
    # By place, what it is about, and context.
    open_points: dict[tuple[Site, str, CtxKey], str] = field(default_factory=dict)
    steps: dict[tuple[CtxKey, CtxKey, Site], Step] = field(default_factory=dict)
    occurrences: dict[tuple[CtxKey, str], Occurrence] = field(default_factory=dict)
    leaks: dict[str, LeakEvent] = field(default_factory=dict)
    records: dict[str, RecordEvent] = field(default_factory=dict)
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
    # Where a tool reads what its MCP server keeps, and from which context objects.
    kept_reads: dict[tuple[Site, CtxKey], set[Site]] = field(default_factory=dict)
    # Branches that run for one tool: (context id, tool name).
    handled: set[tuple[str, str]] = field(default_factory=set)
    # What the code has shown on screen, by calling context and place.
    printed: dict[CtxKey, dict[Site, set[Atom]]] = field(default_factory=dict)
    # Leak values a call takes out of a text (`text.replace(key, "***")`), by call.
    removed: dict[tuple[CtxKey, Site], set[str]] = field(default_factory=dict)
