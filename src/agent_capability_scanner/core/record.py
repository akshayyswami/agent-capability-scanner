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
        return frozenset(found)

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
            for cell in self.cells.get(site, {}).values():
                for atom in cell:
                    if isinstance(atom, Taint):
                        found.add(atom)
                    elif isinstance(atom, ListV | DictV | Obj | Inst) and atom.site not in seen:
                        seen.add(atom.site)
                        todo.append(atom.site)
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
    # Functions whose return values reach this context (MCP resources and prompts).
    input_functions: set[str] = field(default_factory=set)


@dataclass
class SourceEvent:
    node_id: str
    site: Site
    kind: str
    api: str
    function: str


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
