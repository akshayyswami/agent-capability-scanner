"""The fixpoint: evaluate every module and function until no value grows.

Each function is analysed once per call site (one level of context), so a helper called by
two functions does not mix what they pass it. Values only grow, which is what makes the loop
end.

The rounds go through every context in a fixed order, because a few results depend on it. They
leave out the contexts that would find the same values again, because nothing those have read
was written since. See `watch.py`.
"""

from __future__ import annotations

import ast
from collections import defaultdict
from collections.abc import Hashable, Iterable, Mapping
from dataclasses import dataclass, field, replace
from functools import cached_property
from typing import TYPE_CHECKING

from agent_capability_scanner.core import catalog
from agent_capability_scanner.core.mapped import MappedClasses
from agent_capability_scanner.core.names import Names, TooManyNamesError
from agent_capability_scanner.core.project import FunctionInfo, Module, Project
from agent_capability_scanner.core.record import (
    ROOT,
    TOOL,
    CallEvent,
    EffectEvent,
    Heap,
    LeakEvent,
    LogEvent,
    ModelCall,
    Occurrence,
    PersonAsked,
    Record,
    RecordEvent,
    RegisteredTool,
    RuleEvent,
    SourceEvent,
    Step,
)
from agent_capability_scanner.core.sensitive import LeakKind, field_kind
from agent_capability_scanner.core.values import (
    ANY_KEY,
    CONTENTS,
    ELEMENTS,
    EMPTY,
    KEYS,
    ROW,
    WRITTEN,
    Atom,
    Cls,
    DictV,
    Ext,
    Func,
    Inst,
    ListV,
    Meth,
    Mod,
    Obj,
    Site,
    Str,
    Taint,
    Values,
    bind_to,
    constants,
    is_column,
    is_record,
    union,
    without_columns,
    without_leaks,
    without_records,
)
from agent_capability_scanner.core.watch import Cells, CtxKey, Watch

if TYPE_CHECKING:
    from agent_capability_scanner.core.evaluate import Walker

MAX_ROUNDS = 80
# When one parameter holds more values than this, class methods stop being given their class.
# Ordinary projects stay far below it. A large library with many factory methods passes it.
MAX_VALUES = 5_000
# What `cls` holds then: nothing is known about it, and it still takes the first place.
UNFOLLOWED = Mod("<cls>")
UNFOLLOWED_REASON = "the project is too large to follow what this class method does with `cls`"
MODULE = "module"
# Places the analysis reads and writes outside its tables of values. See `watch.py`.
KEPT = "kept as written"
WRAPPER = "wrapper"
SCOPES = "scopes"
BASES = "bases"
OUTSIDE = "outside kind"
CONTEXT = "context"
HOOK = "hook"
LAST = "last value"
# The leak values a call takes out of a text, and those a variable no longer holds after a line.
TakenOut = Mapping[tuple[CtxKey, Site], frozenset[str]]
Cleaned = Mapping[tuple[CtxKey, str], list[tuple[int, frozenset[str]]]]
# Fields that hold the arguments of a tool call, or an answer parsed into a given shape.
HOLDERS = frozenset({"input", "arguments", "args", "kwargs", "parsed", "output_parsed"})
# Parameters a framework fills in itself. The model never sees them.
INJECTED = frozenset(
    {
        "Context",
        "RunnableConfig",
        "ToolRuntime",
        "InjectedState",
        "InjectedStore",
        "InjectedToolArg",
        "InjectedToolCallId",
        "BaseStore",
        "StreamWriter",
    }
)


@dataclass(frozen=True)
class Args:
    """The arguments of one call, already evaluated."""

    pos: tuple[Values, ...] = ()
    kw: Mapping[str, Values] = field(default_factory=dict)
    star: Values = EMPTY
    kwstar: Values = EMPTY

    def all(self) -> Values:
        return self._all

    @cached_property
    def _all(self) -> Values:
        return union(*self.pos, *self.kw.values(), self.star, self.kwstar)


@dataclass
class Frame:
    """One evaluation of a module body or of a function in one context."""

    key: CtxKey
    info: FunctionInfo | None
    module: Module
    env: Cells[str]
    entry: Values = EMPTY
    control: list[Values] = field(default_factory=list)
    guards: list[list[tuple[str, str]]] = field(default_factory=list)
    class_envs: list[Cells[str]] = field(default_factory=list)
    class_quals: list[str] = field(default_factory=list)

    @property
    def qual(self) -> str:
        return self.info.qual if self.info else f"{self.module.name}:<module>"

    @property
    def display(self) -> str:
        return self.info.display if self.info else "<module>"

    def control_taints(self) -> Values:
        return union(self.entry, *self.control)

    def guard_pairs(self) -> set[tuple[str, str]]:
        return {pair for level in self.guards for pair in level}


class Interpreter:
    """Holds every value found so far and runs the rounds.

    `redactions` are the leak values each call takes out of a text, and `cleaned` the
    variables that no longer hold them from some line on. Both come from a first run: values
    only grow within a run, so a removal has to be known before it starts.
    """

    def __init__(
        self,
        project: Project,
        redactions: TakenOut | None = None,
        cleaned: Cleaned | None = None,
        *,
        short_names: bool = False,
        follow_cls: bool = True,
    ) -> None:
        self.project = project
        self.mapped = MappedClasses(project)
        self.names = Names((m.tree for m in project.modules.values()), short=short_names)
        self.follow_cls = follow_cls
        # Whether a class method has been given its class.
        self.gave_class = False
        self.redactions = dict(redactions or {})
        self.cleaned = dict(cleaned or {})
        self.watch = Watch()
        self.heap = Heap(self.watch)
        self.record = Record()
        self.module_env: dict[str, Cells[str]] = {n: Cells() for n in project.modules}
        self.class_env: defaultdict[str, Cells[str]] = defaultdict(Cells)
        self.class_ext_bases: dict[str, set[str]] = {}
        # The names of outside code that decorate each function (`langchain_core.tools.tool`).
        # Only `unregistered.py` reads it, after the analysis.
        self.decorated: dict[str, set[str]] = {}
        self.envs: dict[CtxKey, Cells[str]] = {}
        self.params: dict[CtxKey, Cells[str]] = {}
        self.returns: Cells[CtxKey] = Cells()
        self.entry_control: Cells[CtxKey] = Cells()
        # What each MCP server sets up for its tools (`lifespan=`), and under None that of all
        # of them. And the servers that a context object comes from, by its place.
        self.lifespans: Cells[Site | None] = Cells()
        self.context_servers: Cells[Site] = Cells()
        self.union_env: defaultdict[str, Cells[str]] = defaultdict(Cells)
        # Values a nested function writes with `nonlocal`, by enclosing function.
        self.nonlocal_env: defaultdict[str, Cells[str]] = defaultdict(Cells)
        # Kinds of objects made by classes of packages the catalog does not describe.
        self.outside_kinds: set[str] = set()
        # The enclosing calls whose closures a context runs.
        self.scopes: dict[CtxKey, set[CtxKey]] = {}
        self.defaults: defaultdict[str, Cells[str]] = defaultdict(Cells)
        self.called: set[str] = set()
        # Decorators whose result is not known: not yet, or for good once the values settle.
        self.unknown_wrappers: dict[Site, bool] = {}
        self.kept_as_written: set[Site] = set()
        self.settled = True
        # What the calls inside the running call to outside code gave, each worked out once.
        self.inner: dict[Hashable, Values] | None = None
        # What was already worked out about a set of values, or about a class.
        self._calls: dict[Values, list[tuple[Atom, Values]]] = {}
        self._mro: dict[str, list[str]] = {}
        self._bound: dict[tuple[Values, str, frozenset[Func]], Values] = {}

    # The loop ---------------------------------------------------------------------------

    def run(self) -> None:
        for name in sorted(self.project.modules):
            self.ensure((f"{name}:<module>", None, MODULE))
        for qual in sorted(self.project.functions):
            self.ensure((qual, None, ROOT))
        for _ in range(MAX_ROUNDS):
            self.watch.changed = False
            for key in sorted(self.envs, key=_order):
                if key[2] == ROOT and key[0] in self.called:
                    continue
                if key in self.watch.stale:
                    self.evaluate(key)
            if not self.watch.changed:
                waiting = {place for place, unknown in self.unknown_wrappers.items() if unknown}
                waiting -= self.kept_as_written
                if not waiting:
                    return
                self.kept_as_written |= waiting
                for place in waiting:
                    self.watch.wrote((KEPT, place))
        self.settled = False

    def evaluate(self, key: CtxKey) -> None:
        self.watch.start()
        walker = self.walker(key)
        if key[2] == MODULE:
            walker.run_module()
        else:
            walker.run_function()
        self.watch.stop(key)

    def walker(self, key: CtxKey) -> Walker:
        """The evaluator of one context. After the run it can read any expression again."""
        from agent_capability_scanner.core.evaluate import Walker

        qual, _, tag = key
        if tag == MODULE:
            module = self.project.modules[qual.removesuffix(":<module>")]
            return Walker(self, Frame(key, None, module, self.module_env[module.name]))
        info = self.project.functions[qual]
        module = self.project.modules[info.module]
        entry = self.watch.get(self.entry_control, key) or EMPTY
        return Walker(self, Frame(key, info, module, self.envs[key], entry=entry))

    def add_scope(self, key: CtxKey, func: Func) -> None:
        if func.scope is not None and func.scope not in self.scopes.setdefault(key, set()):
            self.scopes[key].add(func.scope)
            self.watch.changed = True
            self.watch.wrote((SCOPES, key))

    def scopes_of(self, key: CtxKey) -> set[CtxKey]:
        self.watch.read((SCOPES, key))
        return self.scopes.get(key, set())

    def ensure(self, key: CtxKey) -> None:
        if key not in self.envs:
            self.envs[key] = Cells()
            self.params[key] = Cells()
            self.returns[key] = EMPTY
            self.entry_control[key] = EMPTY
            self.watch.changed = True
            self.watch.stale.add(key)

    # Tables -----------------------------------------------------------------------------

    def get(self, table: Cells[str], name: str) -> Values:
        return self.watch.get(table, name) or EMPTY

    def heap_add(self, site: Site, key: str, values: Values) -> None:
        self.heap.add(site, key, values)

    def mro(self, qual: str) -> list[str]:
        """The project classes `qual` is made of. Their bases are known once the class has run."""
        order = self._mro.get(qual)
        if order is None:
            order = self._mro[qual] = self.project.mro(qual)
        self.watch.read_all([(BASES, cls) for cls in order])
        return order

    def new_bases(self, qual: str) -> None:
        self._mro.clear()
        self.watch.wrote((BASES, qual))

    def deep(self, values: Values) -> frozenset[Taint]:
        return self.heap.deep(values)

    def returns_of(self, qual: str) -> Values:
        found: set[Atom] = set()
        for key, values in self.returns.items():
            if key[0] == qual:
                found |= values
        return frozenset(found)

    # Calls ------------------------------------------------------------------------------

    def call(
        self, frame: Frame, callee: Values, args: Args, node: ast.Call | None, site: Site
    ) -> Values:
        parts = []
        for atom, selves in self.grouped(callee):
            if isinstance(atom, Func):
                parts.append(self.call_function(frame, atom, args, site, selves=selves))
            else:
                parts.append(self.call_atom(frame, atom, args, node, site))
        return union(*parts)

    def grouped(self, callee: Values) -> list[tuple[Atom, Values]]:
        """What is called, in a fixed order, with the objects a method is called on.

        A method called on many objects is one call: the analysis does not tell them apart.
        """
        found = self._calls.get(callee)
        if found is None:
            found = self._calls[callee] = []
            selves: dict[Hashable, set[Atom]] = {}
            first: dict[Hashable, Atom] = {}
            for atom in sorted(callee, key=repr):
                group: Hashable = atom
                if isinstance(atom, Func) and atom.self_atom is not None:
                    group = (atom.qual, atom.scope)
                    selves.setdefault(group, set()).add(atom.self_atom)
                elif isinstance(atom, Meth) and isinstance(atom.receiver, Str):
                    group = Meth
                first.setdefault(group, atom)
            found += [(atom, frozenset(selves.get(group, ()))) for group, atom in first.items()]
        return found

    def call_atom(
        self, frame: Frame, atom: Atom, args: Args, node: ast.Call | None, site: Site
    ) -> Values:
        if isinstance(atom, Func):
            return self.call_function(frame, atom, args, site)
        if self.inner is None:
            self.inner = {}
            try:
                return self.call_other(frame, atom, args, node, site)
            finally:
                self.inner = None
        # A call made by the code outside the project that is being called, as `to_thread` does.
        # With `f = partial(loop.run_in_executor, None, f)` it leads back to itself. It has
        # nothing to add then: its result is what the call under way is finding out.
        call = (atom, site, args.pos, frozenset(args.kw.items()), args.star, args.kwstar)
        if call not in self.inner:
            self.inner[call] = EMPTY
            self.inner[call] = self.call_other(frame, atom, args, node, site)
        return self.inner[call]

    def call_other(
        self, frame: Frame, atom: Atom, args: Args, node: ast.Call | None, site: Site
    ) -> Values:
        if isinstance(atom, Cls):
            return self.instantiate(frame, atom, args, site)
        if isinstance(atom, Obj):
            methods = self.class_attribute(atom.cls, "__call__", atom)
            return self.call(frame, methods, args, node, site)
        ctx = catalog.CallCtx(self, frame, node, site, args)
        if isinstance(atom, Ext):
            handled = catalog.call_ext(atom.path, ctx)
            return handled if handled is not None else self.unknown_call(ctx, atom.path, None)
        if isinstance(atom, Inst):
            handled = catalog.call_inst(atom, ctx)
            return handled if handled is not None else self.unknown_call(ctx, atom.kind, atom)
        if isinstance(atom, Meth):
            return catalog.call_method(atom, ctx)
        if isinstance(atom, Taint):
            return frozenset({atom}) | self.deep(args.all())
        return EMPTY

    def unknown_call(self, ctx: catalog.CallCtx, path: str, receiver: Inst | None) -> Values:
        """Code the catalog does not describe: data in, data out, nothing else assumed."""
        passed = self.deep(ctx.args.all())
        package = path.split(".")[0]
        # A key given to a client is not in what the client returns. Functions that work on
        # text keep it.
        found: set[Atom] = set(passed if catalog.keeps_text(path) else without_leaks(passed))
        catalog.sinks.handle_escapes(path, ctx)
        # An object made by an outside class keeps its package: its methods are outside too.
        outside = receiver is None or self.is_outside_kind(path)
        if outside and not catalog.is_described(package):
            event = self.record.unknown_calls.setdefault(
                (ctx.frame.qual, ctx.site), (package, set())
            )
            event[1].update(ctx.args.all())
            found.add(Taint("outside", package))
        if receiver is not None:
            self.heap_add(receiver.site, CONTENTS, frozenset(found))
            return frozenset(found | self.deep(frozenset({receiver})))
        if path.rsplit(".", 1)[-1][:1].isupper():
            made = Inst(path, ctx.site)
            if path not in self.outside_kinds:
                self.outside_kinds.add(path)
                self.watch.wrote((OUTSIDE, path))
            self.heap_add(ctx.site, CONTENTS, frozenset(found))
            found.add(made)
        return frozenset(found)

    def is_outside_kind(self, path: str) -> bool:
        self.watch.read((OUTSIDE, path))
        return path in self.outside_kinds

    # Attributes -------------------------------------------------------------------------

    def attributes(self, frame: Frame, values: Values, name: str, site: Site) -> Values:
        """`name` of every value."""
        kinds = self.heap.sorted(values)
        plain = values.difference(kinds.cells) if kinds.cells else values
        parts = [self.heap.methods(plain, name)]
        parts += [catalog.cell(self, frame, atom, name, site) for atom in kinds.cells]
        parts += [catalog.row_attribute(self, frame, atom, name, site) for atom in kinds.rows]
        parts += [self.member(frame, atom, name, site) for atom in kinds.taints]
        parts += [self.outside_attribute(frame, atom, name, site) for atom in kinds.insts]
        parts += [self.named_attribute(frame, atom, name, site) for atom in kinds.named]
        for cls, objects in kinds.objects.items():
            parts += self.object_attribute(frame, values, cls, objects, name, site)
        return union(*parts)

    def object_attribute(
        self, frame: Frame, values: Values, cls: str, objects: list[Obj], name: str, site: Site
    ) -> list[Values]:
        """`name` of the objects among `values` that belong to one class."""
        parts = [self.heap.get(atom.site, f"a:{name}") for atom in objects]
        if not all(parts):
            parts.append(catalog.settings_field(self, frame, cls, name, site))
        others: set[Atom] = set()
        methods: set[Func] = set()
        for value in self.class_attribute(cls, name, None):
            if not isinstance(value, Func) or not self.binds_self(value.qual):
                others.add(value)
            elif self.is_property(value.qual):
                selves: Values = frozenset(objects)
                parts.append(self.call_function(frame, value, Args(), site, selves=selves))
            elif value.self_atom is not None and self.follow_cls:
                others.add(value)
            else:
                methods.add(value)
        if methods:
            parts.append(self.bound(values, cls, objects, frozenset(methods)))
        if others:
            parts.append(frozenset(others))
        # A method the project wrote itself stands before the one it inherits.
        if catalog.is_model_method(name) and not others and not methods:
            parts.append(frozenset(Meth(atom, name) for atom in objects))
        return parts

    def bound(
        self, values: Values, cls: str, objects: list[Obj], methods: frozenset[Func]
    ) -> Values:
        """The methods, each bound to every one of the objects."""
        found = self._bound.get((values, cls, methods))
        if found is None:
            found = self._bound[values, cls, methods] = frozenset(
                replace(method, self_atom=atom) for method in methods for atom in objects
            )
        return found

    def enter(self, frame: Frame, values: Values) -> Values:
        """What `with value as name` gives to the block."""
        found: set[Atom] = set()
        for atom in values:
            if isinstance(atom, Obj):
                methods = self.class_attribute(atom.cls, "__enter__", atom)
                methods |= self.class_attribute(atom.cls, "__aenter__", atom)
                if methods:
                    found |= self.call(frame, methods, Args(), None, atom.site)
                    continue
            if isinstance(atom, ListV) and atom.site.tag == "yield":
                # `@contextmanager`: the block gets what the function yields.
                found |= self.heap.iterate(frozenset({atom}))
                continue
            found.add(atom)
        return frozenset(found)

    def start_server(self, server: Site, kept: Values) -> None:
        """Remember what an MCP server keeps for its tools while it runs."""
        self.watch.grow(self.lifespans, server, kept)
        self.watch.grow(self.lifespans, None, kept)

    def kept_by_server(self, context: Site) -> Values:
        """What the server behind a context object keeps. Without a known server: any of them."""
        servers = self.watch.get(self.context_servers, context) or EMPTY
        places: list[Site | None] = [a.site for a in servers if isinstance(a, Inst)]
        places = places or [None]
        return union(*(self.watch.get(self.lifespans, place) or EMPTY for place in places))

    def outside_attribute(self, frame: Frame, atom: Inst, name: str, site: Site) -> Values:
        if atom.kind == catalog.MCP_CONTEXT and name == "lifespan_context":
            self.record.kept_reads.setdefault((site, frame.key), set()).add(atom.site)
            return self.kept_by_server(atom.site)
        if atom.kind == catalog.PATH and name in ("name", "stem"):
            # The last part of a path cannot lead out of the folder it is joined to.
            return bind_to(self.deep(frozenset({atom})), "folder")
        handled = catalog.inst_attribute(atom, name)
        if handled is not None:
            return handled
        return frozenset({Inst(atom.kind, atom.site, self.names.member(atom, name))})

    def named_attribute(self, frame: Frame, atom: Ext | Cls | Mod, name: str, site: Site) -> Values:
        if isinstance(atom, Ext):
            ctx = catalog.CallCtx(self, frame, None, site, Args())
            handled = catalog.ext_attribute(atom.path, name, ctx)
            if handled is not None:
                return handled
            return frozenset({Ext(self.names.attribute(atom.path, name))})
        if isinstance(atom, Cls):
            column = catalog.class_column(self, atom.qual, name)
            if column:
                return column
            own = self.class_attribute(atom.qual, name, None)
            if not own and name == "query":
                return catalog.class_query(self, frame, atom, site)
            if not own and catalog.is_class_method(name) and self.fields_of(atom.qual):
                return frozenset({Meth(atom, name)})
            return own
        found: set[Atom] = set()
        library = self.project.library_name(atom.name, name)
        if library is not None:
            package, _, member = library.rpartition(".")
            found |= self.named_attribute(frame, Ext(package), member, site)
        sub = self.project.local(f"{atom.name}.{name}" if atom.name else name)
        if sub is not None:
            found.add(Mod(sub))
        if atom.name in self.module_env:
            found |= self.get(self.module_env[atom.name], name)
        return frozenset(found)

    def member(self, frame: Frame, atom: Taint, name: str, site: Site) -> Values:
        """An attribute of untraced data. `.text` of an argument is still that argument."""
        if atom.kind == "model":
            return frozenset({replace(atom, part=field_of(atom.part, name, f".{name}"))})
        if is_column(atom):
            self.field_leak(frame, frozenset({atom}), name, site)
            return EMPTY
        return frozenset({atom}) | self.field_leak(frame, frozenset({atom}), name, site)

    def lookup(self, frame: Frame, atom: DictV, key: Values, site: Site) -> Values:
        """`table[key]`. What sits under a key not known in advance may be this entry."""
        found = catalog.dict_lookup(self.heap, atom, key)
        names = constants(key)
        loose = frozenset(a for a in self.heap.get(atom.site, ANY_KEY) if isinstance(a, Taint))
        if not names or not loose:
            return found
        exact = {a for name in names for a in self.heap.get(atom.site, f"k:{name}")}
        found -= loose - exact
        for name in names:
            found |= self.entry(frame, loose, name, site)
        return found

    def entry(self, frame: Frame, values: Values, name: str, site: Site) -> Values:
        """`data["name"]`, for the part of `data` that is untraced data."""
        found: set[Atom] = {
            replace(a, part=field_of(a.part, name, f"[{name}]"))
            if isinstance(a, Taint) and a.kind == "model"
            else a
            for a in without_columns(values)
        }
        return frozenset(found) | self.field_leak(frame, values, name, site)

    def field_leak(self, frame: Frame, values: Values, name: str, site: Site) -> Values:
        """A personal or secret field read from source data, judged by the field's name."""
        kind = field_kind(name)
        marks = [a for a in values if isinstance(a, Taint) and a.kind in ("source", "record")]
        if kind is None or not marks:
            return EMPTY
        leak = self.leak(frame, kind, site, name, "field")
        self.has_field(marks, name, leak)
        return frozenset({leak})

    def has_field(self, marks: Iterable[Atom], name: str, leak: Taint) -> None:
        for atom in marks:
            if isinstance(atom, Taint) and is_record(atom):
                self.record.records[atom.node].fields.setdefault(name, set()).add(leak.node)

    def replaces(self, values: Values, names: Iterable[str]) -> None:
        """`del data["email"]`, `data["email"] = "***"`: the record may not hold it any more."""
        for atom in values:
            if isinstance(atom, Taint) and is_record(atom):
                self.record.records[atom.node].replaced.update(names)

    def whole(self, frame: Frame, site: Site, values: Values) -> Values:
        """A mark for outside data that is read as one record, to put beside the data."""
        sources = {a.node for a in values if isinstance(a, Taint) and a.kind == "source"}
        if not sources:
            return EMPTY
        node = site.node_id("record")
        event = self.record.records.setdefault(node, RecordEvent(node, site, frame.display))
        event.sources.update(sources)
        return frozenset({Taint("record", node, bound=ROW)})

    def call_function(
        self,
        frame: Frame | None,
        func: Func,
        args: Args,
        site: Site,
        tag: str = "",
        selves: Values = EMPTY,
    ) -> Values:
        info = self.project.functions.get(func.qual)
        if info is None:
            return EMPTY
        key: CtxKey = (func.qual, site, tag)
        self.ensure(key)
        self.called.add(func.qual)
        self.add_scope(key, func)
        if not selves and func.self_atom is not None:
            selves = frozenset({func.self_atom})
        self.bind(info, key, selves, args)
        if frame is not None:
            control = frame.control_taints()
            self.watch.grow(self.entry_control, key, control)
            event = self.record.calls.setdefault(
                (frame.qual, func.qual, site), CallEvent(frame.qual, func.qual, site)
            )
            every = args.all()
            event.args.update(every)
            event.control.update(control)
            event.guards.update(frame.guard_pairs())
            step = self.record.steps.setdefault((frame.key, key, site), Step(frame.key, key, site))
            step.args.update(every)
            step.control.update(control)
        return self.watch.get(self.returns, key) or EMPTY

    def bind(self, info: FunctionInfo, key: CtxKey, selves: Values, args: Args) -> None:
        params = self.params[key]
        spec = info.node.args
        names = [a.arg for a in info.params()]
        kwonly = [a.arg for a in spec.kwonlyargs]
        vararg = spec.vararg.arg if spec.vararg else None
        kwarg = spec.kwarg.arg if spec.kwarg else None

        def put(name: str, values: Values) -> None:
            self.watch.grow(params, name, values)
            if self.gave_class and len(params[name]) > MAX_VALUES:
                raise TooManyValuesError

        def spread(name: str, values: Values) -> Values:
            """Untraced data unpacked over parameters: each one gets its own argument."""
            return self.unpacked(info, values, name)

        if UNFOLLOWED in selves and _uses_first(info):
            where = (info.site, UNFOLLOWED_REASON)
            self.record.not_checked.setdefault(where, set()).add(key)
        positional = list(args.pos)
        if selves:
            positional.insert(0, selves)
        varsite = Site(info.file, info.node.lineno, info.node.col_offset, "*args")
        kwsite = Site(info.file, info.node.lineno, info.node.col_offset, "**kwargs")
        for index, values in enumerate(positional):
            if index < len(names):
                put(names[index], values)
            elif vararg:
                self.heap_add(varsite, ELEMENTS, values)
        if vararg:
            put(vararg, frozenset({ListV(varsite)}))
        if args.star:
            for name in names[len(positional) :]:
                put(name, spread(name, args.star))
            if vararg:
                self.heap_add(varsite, ELEMENTS, args.star)
        if kwarg:
            put(kwarg, frozenset({DictV(kwsite)}))
        # Python refuses a call that gives an argument twice: `partial(send, config)(**args)`
        # cannot replace `config`.
        taken = set(names[: len(positional)])
        for name, values in args.kw.items():
            if name in taken:
                continue
            if name in names or name in kwonly:
                put(name, values)
            elif kwarg:
                self.heap_add(kwsite, f"k:{name}", values)
                self.heap_add(kwsite, KEYS, frozenset({Str(name)}))
        # `self` of a bound method never comes from a keyword argument.
        taken |= set(args.kw)
        every = [name for name in [*names, *kwonly] if name not in taken]
        for atom in args.kwstar:
            if isinstance(atom, DictV):
                for entry, held in self.heap.entries(atom.site).items():
                    target = entry[2:] if entry.startswith("k:") else None
                    if target in every:
                        put(target, frozenset(held))
                    elif entry == ANY_KEY:
                        for name in every:
                            put(name, spread(name, frozenset(held)))
                        if kwarg:
                            self.heap_add(kwsite, ANY_KEY, frozenset(held))
                    elif target and kwarg and target not in taken:
                        self.heap_add(kwsite, entry, frozenset(held))
            else:
                for name in every:
                    put(name, spread(name, frozenset({atom})))
                if kwarg and isinstance(atom, Taint):
                    self.heap_add(kwsite, ANY_KEY, frozenset({atom}))

    def unpacked(self, info: FunctionInfo, values: Values, name: str) -> Values:
        found: set[Atom] = set()
        sources = False
        for atom in values:
            if isinstance(atom, Taint) and atom.kind == "model":
                found.add(replace(atom, part=name))
            else:
                found.add(atom)
                sources = sources or (isinstance(atom, Taint) and atom.kind == "source")
        kind = field_kind(name)
        if sources and kind is not None:
            leak = self._leak(kind, info.site, name, "field", info.display)
            self.has_field(values, name, leak)
            found.add(leak)
        return without_records(frozenset(found))

    def instantiate(self, frame: Frame, cls: Cls, args: Args, site: Site) -> Values:
        obj = Obj(cls.qual, site)
        catalog.fill_settings(self, frame, obj)
        init = self.class_attribute(cls.qual, "__init__", obj)
        if init:
            self.call(frame, init, args, None, site)
            return frozenset({obj})
        # A dataclass, named tuple or model class: annotated fields, base classes first.
        fields = self.fields_of(cls.qual)
        for name, values in zip(fields, args.pos, strict=False):
            self.heap_add(site, f"a:{name}", values)
        if args.star:
            for name in fields[len(args.pos) :]:
                self.heap_add(site, f"a:{name}", self.entry(frame, args.star, name, site))
        for name, values in args.kw.items():
            self.heap_add(site, f"a:{name}", values)
        given = {*fields[: len(args.pos)], *args.kw}
        rest = [name for name in fields if name not in given]
        for atom in args.kwstar:
            if isinstance(atom, DictV):
                for name in rest:
                    self.heap_add(site, f"a:{name}", self.heap.get(atom.site, f"k:{name}"))
                    loose = self.heap.get(atom.site, ANY_KEY)
                    self.heap_add(site, f"a:{name}", self.entry(frame, loose, name, site))
            else:
                for name in rest:
                    values = self.entry(frame, frozenset({atom}), name, site)
                    self.heap_add(site, f"a:{name}", values)
        for name in rest:
            # What the class says a field holds when nobody gives it a value.
            self.heap_add(site, f"a:{name}", self.class_attribute(cls.qual, name, None))
        return frozenset({obj})

    def fields_of(self, qual: str) -> list[str]:
        fields: list[str] = []
        for part in reversed(self.mro(qual)):
            info = self.project.classes.get(part)
            fields += [name for name in (info.fields if info else []) if name not in fields]
        return fields

    def read_as(self, frame: Frame, values: Values, cls: str, site: Site) -> Values:
        """Untraced data that the code says is an object of a project class.

        Each field gets the mark its own name calls for, so a method of the class can leave
        the personal ones out.
        """
        data = frozenset(
            a for a in values if isinstance(a, Taint) and (a.kind == "source" or is_column(a))
        )
        fields = self.fields_of(cls)
        if not fields or not any(isinstance(a, Taint) and a.kind == "source" for a in data):
            return values
        for name in fields:
            self.heap_add(site, f"a:{name}", self.entry(frame, data, name, site))
        return (values - data) | {Obj(cls, site)}

    def after(self, start: str, name: str, bound: Atom | None, own: str) -> Values:
        """`name` in the classes that follow `start`, for a `super()` call written in it.

        `own` is the class of what the call is made on, so what a subclass replaces still runs.
        """
        for cls in self.mro(start)[1:]:
            if self.get(self.class_env[cls], name):
                found = self.class_attribute(cls, name, bound, owner=own)
                if any(isinstance(a, Func) and self.is_property(a.qual) for a in found):
                    return EMPTY
                return found
        return EMPTY

    def class_attribute(
        self, qual: str, name: str, bound: Atom | None, *, owner: str | None = None
    ) -> Values:
        """`name` as it is found on a class. A method is bound to `bound`, the object it was
        reached through, and a class method to the class itself."""
        found: set[Atom] = set()
        for cls in self.mro(qual):
            values = self.get(self.class_env[cls], name)
            if not values:
                continue
            for atom in values:
                if not isinstance(atom, Func):
                    found.add(atom)
                elif self.is_classmethod(atom.qual) and self.follow_cls:
                    # The class asked, not the one in the chain that has the method.
                    self.gave_class = True
                    found.add(replace(atom, self_atom=Cls(owner or qual)))
                elif self.is_classmethod(atom.qual):
                    found.add(replace(atom, self_atom=bound or UNFOLLOWED))
                elif bound is not None and self.binds_self(atom.qual):
                    found.add(replace(atom, self_atom=bound))
                else:
                    found.add(atom)
            break
        return frozenset(found)

    def is_property(self, qual: str) -> bool:
        info = self.project.functions.get(qual)
        if info is None or isinstance(info.node, ast.Lambda):
            return False
        for decorator in info.node.decorator_list:
            name = decorator.id if isinstance(decorator, ast.Name) else ""
            name = decorator.attr if isinstance(decorator, ast.Attribute) else name
            if name in ("property", "cached_property", "hybrid_property"):
                return True
        return False

    def binds_self(self, qual: str) -> bool:
        info = self.project.functions.get(qual)
        if info is None or isinstance(info.node, ast.Lambda):
            return False
        return "staticmethod" not in self.decorator_names(qual)

    def is_classmethod(self, qual: str) -> bool:
        return "classmethod" in self.decorator_names(qual)

    def decorator_names(self, qual: str) -> set[str]:
        info = self.project.functions.get(qual)
        if info is None or isinstance(info.node, ast.Lambda):
            return set()
        return {d.id for d in info.node.decorator_list if isinstance(d, ast.Name)}

    # Services for the catalog -----------------------------------------------------------

    def keep_last[K: Hashable, V](self, table: dict[K, V], name: K, value: V) -> None:
        """Set an entry of the record that does not grow: the last context to run decides."""
        self.watch.replace(table, name, value, (LAST, id(table), name))

    def hook(self, node_id: str, site: Site) -> None:
        self.watch.replace(self.record.hooks, node_id, site, (HOOK, node_id))

    def hooked(self, node_id: str) -> bool:
        self.watch.read((HOOK, node_id))
        return node_id in self.record.hooks

    def reads_for(self, source: Taint, function: str) -> None:
        """The function a source belongs to, when that is not the one that names it."""
        event = self.record.sources[source.node]
        place = (LAST, source.node)
        if event.function != function:
            event.function = function
            self.watch.wrote(place)
        self.watch.read(place)

    def source(self, frame: Frame, site: Site, kind: str, api: str) -> Taint:
        node_id = site.node_id("source")
        if node_id not in self.record.sources:
            self.record.sources[node_id] = SourceEvent(node_id, site, kind, api, frame.display)
        return Taint("source", node_id)

    def leak(self, frame: Frame, kind: LeakKind, site: Site, label: str, origin: str) -> Taint:
        return self._leak(kind, site, label, origin, frame.display)

    def _leak(self, kind: LeakKind, site: Site, label: str, origin: str, function: str) -> Taint:
        prefix = WRITTEN if origin == "text" else f"{origin}:"
        node = f"{prefix}{kind}:{site.file}:{site.line}:{site.col}:{label}"
        if node not in self.record.leaks:
            self.record.leaks[node] = LeakEvent(node, kind, site, label, origin, function)
        return Taint(kind, node)

    def rule(self, site: Site, sentences: tuple[str, ...]) -> Taint:
        node = f"{WRITTEN}rule:{site.file}:{site.line}:{site.col}"
        self.record.rules.setdefault(node, RuleEvent(node, site, sentences))
        return Taint("rule", node)

    def log(self, frame: Frame, site: Site, api: str, values: Values) -> None:
        event = self.record.logs.setdefault(
            (site, frame.key), LogEvent(site, api, frame.display, frame.key)
        )
        event.args.update(values)

    def person(self, frame: Frame, site: Site, api: str, shown: Values) -> Taint:
        """A person is asked. The answer is their input."""
        taint = self.source(frame, site, "user-input", api)
        event = self.record.asked.setdefault(taint.node, PersonAsked(taint.node, site, api))
        event.shown.update(shown)
        event.control.update(frame.control_taints())
        event.keys.add(frame.key)
        return taint

    def show(self, frame: Frame, site: Site, values: Values) -> None:
        """Something is printed where a person can read it."""
        marks = {t for t in self.deep(values) if t.kind == "model"}
        if marks:
            self.record.printed.setdefault(frame.key, {}).setdefault(site, set()).update(marks)

    def effect(
        self,
        frame: Frame,
        site: Site,
        kind: str,
        api: str,
        arguments: Mapping[str, Values],
        detail: Mapping[str, str | bool] | None = None,
        requires_model: tuple[str, ...] = (),
    ) -> None:
        node_id = site.node_id("effect")
        event = self.record.effects.get(node_id)
        if event is None:
            event = EffectEvent(node_id, site, kind, api, frame.display, frame.qual)
            event.requires_model = requires_model
            self.record.effects[node_id] = event
        seen = self.record.occurrences.setdefault(
            (frame.key, node_id), Occurrence(frame.key, node_id, site)
        )
        for name, values in arguments.items():
            event.arguments.setdefault(name, set()).update(values)
            seen.arguments.setdefault(name, set()).update(values)
        control = frame.control_taints()
        event.control.update(control)
        seen.control.update(control)
        event.guards.update(frame.guard_pairs())
        for name, value in (detail or {}).items():
            self.keep_last(event.detail, name, value)

    def context(self, frame: Frame, site: Site, api: str, provider: str) -> ModelCall:
        node_id = site.node_id("context")
        found = self.record.contexts.get(node_id)
        if found is None:
            found = ModelCall(node_id, site, api, provider, frame.display)
            self.record.contexts[node_id] = found
            self.watch.wrote((CONTEXT, node_id))
        found.functions.add(frame.qual)
        return found

    def known_context(self, node_id: str) -> ModelCall | None:
        """The model call with this id, if the analysis has come to it yet."""
        self.watch.read((CONTEXT, node_id))
        return self.record.contexts.get(node_id)

    def model_call(
        self, frame: Frame, site: Site, api: str, provider: str, inputs: Values, tools: Values
    ) -> Taint:
        found = self.context(frame, site, api, provider)
        found.inputs.update(inputs)
        found.tools.update(tools)
        self.offer(found.node_id, tools)
        return Taint("model", found.node_id)

    def offer(self, ctx_id: str, tools: Values) -> None:
        """Let the model of `ctx_id` call these tools: their parameters are now its output."""
        from agent_capability_scanner.core.tools import resolve

        for tool in resolve(self, tools).tools:
            for impl in tool.impls:
                self.seed(ctx_id, impl)

    def seed(self, ctx_id: str, impl: Func, tag: str = TOOL) -> None:
        self.seed_with(impl, Taint("model", ctx_id), tag)

    def started(self, impl: Func, name: str, values: Values) -> None:
        """Run `impl` as a cloud does: one parameter holds the event, the rest is not known."""
        key: CtxKey = (impl.qual, None, "event")
        self.ensure(key)
        self.called.add(impl.qual)
        self.watch.grow(self.params[key], name, values)
        self.watch.grow(self.entry_control, key, without_records(values))

    def seed_with(self, impl: Func, atom: Taint, tag: str) -> None:
        """Run `impl` as a framework would: every parameter holds `atom`."""
        info = self.project.functions.get(impl.qual)
        if info is None:
            return
        key: CtxKey = (impl.qual, None, tag)
        self.ensure(key)
        self.called.add(impl.qual)
        self.add_scope(key, impl)
        taint = frozenset({atom})
        spec = info.node.args
        every = [*info.params(), *spec.kwonlyargs, spec.vararg, spec.kwarg]
        names = [a.arg for a in every if a is not None and not _injected(a)]
        if impl.self_atom is not None and names:
            self.watch.grow(self.params[key], names[0], {impl.self_atom})
            names = names[1:]
        fixed = {a.arg: _choices(a) for a in every if a is not None} if tag == TOOL else {}
        for name in names:
            # The framework rejects anything but the listed values of a `Literal`.
            values = fixed.get(name) or self.unpacked(info, taint, name)
            self.watch.grow(self.params[key], name, values)
        self.watch.grow(self.entry_control, key, taint)

    def register(self, site: Site, name: str, framework: str, impl: Func, ctx_id: str) -> None:
        tool = self.record.registered.setdefault(
            (site, name), RegisteredTool(site, name, framework, impl.qual)
        )
        tool.offered_by.add(ctx_id)
        self.seed(ctx_id, impl)

    def open_point(self, frame: Frame, site: Site, label: str, reason: str) -> None:
        """Something that is not known so far. An empty reason says that it is known now."""
        self.keep_last(self.record.open_points, (site, label, frame.key), reason)

    def not_checked(self, frame: Frame, site: Site, reason: str) -> None:
        self.record.not_checked.setdefault((site, reason), set()).add(frame.key)


def run_analysis(
    project: Project,
    redactions: TakenOut | None = None,
    cleaned: Cleaned | None = None,
    *,
    short_names: bool = False,
    follow_cls: bool = True,
) -> Interpreter:
    """Run the analysis, and start again when the code makes too much to keep apart.

    Too many names are kept short. Too many values end the following of `cls`.
    """
    while True:
        interp = Interpreter(
            project, redactions, cleaned, short_names=short_names, follow_cls=follow_cls
        )
        try:
            interp.run()
            break
        except TooManyNamesError:
            short_names = True
        except TooManyValuesError:
            follow_cls = False
        # What the try found out about the classes is not complete.
        project.base_quals.clear()
    # What is read from here on cannot start a loop.
    interp.names.limited = False
    return interp


def _uses_first(info: FunctionInfo) -> bool:
    """Whether the body reads its first parameter, by name or through `super()`."""
    params = info.params()
    names = {"super", params[0].arg} if params else {"super"}
    body = [] if isinstance(info.node, ast.Lambda) else info.node.body
    return any(
        isinstance(node, ast.Name) and node.id in names
        for statement in body
        for node in ast.walk(statement)
    )


class TooManyValuesError(Exception):
    """The code passes more values around than can be followed in reasonable time."""


def field_of(part: str, name: str, written: str) -> str:
    """The part of a model's answer that `<part>.name` or `<part>["name"]` reads.

    Inside one argument of a tool call it is still that argument. Read from the arguments, it
    is the argument `name`. Anywhere else it is a field of the answer, as `written`.
    """
    if part and part[0] not in ".[":
        return part
    return name if part.strip(".[]") in HOLDERS else written


def _injected(arg: ast.arg) -> bool:
    if arg.annotation is None:
        return False
    for node in ast.walk(arg.annotation):
        name = node.id if isinstance(node, ast.Name) else ""
        name = node.attr if isinstance(node, ast.Attribute) else name
        if name in INJECTED:
            return True
    return False


def _choices(arg: ast.arg) -> Values:
    """The strings of a parameter typed `Literal["a", "b"]`."""
    node = arg.annotation
    if not isinstance(node, ast.Subscript):
        return EMPTY
    name = node.value.attr if isinstance(node.value, ast.Attribute) else node.value
    if (name.id if isinstance(name, ast.Name) else name) != "Literal":
        return EMPTY
    items = node.slice.elts if isinstance(node.slice, ast.Tuple) else [node.slice]
    if not all(isinstance(i, ast.Constant) for i in items):
        return EMPTY
    return frozenset(Str(str(i.value)) for i in items if isinstance(i, ast.Constant))


def _order(key: CtxKey) -> tuple[str, Site, str]:
    return key[0], key[1] or Site("", 0, 0), key[2]
