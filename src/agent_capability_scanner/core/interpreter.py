"""The fixpoint: evaluate every module and function until no value grows.

Each function is analysed once per call site (one level of context), so a helper called by
two functions does not mix what they pass it. Values only grow, which is what makes the loop
end and the result independent of the order the code is visited in.
"""

from __future__ import annotations

import ast
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING

from agent_capability_scanner.core import catalog
from agent_capability_scanner.core.project import FunctionInfo, Module, Project
from agent_capability_scanner.core.record import (
    ROOT,
    TOOL,
    CallEvent,
    CtxKey,
    EffectEvent,
    Heap,
    LeakEvent,
    LogEvent,
    ModelCall,
    Occurrence,
    PersonAsked,
    Record,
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
    without_columns,
    without_leaks,
)

if TYPE_CHECKING:
    from agent_capability_scanner.core.evaluate import Walker

MAX_ROUNDS = 80
# Longest attribute chains kept apart; longer ones stand for the same object. The
# catalog's longest is `beta.chat.completions.parse`.
MAX_MEMBER = 5
MAX_PATH = 10
MODULE = "module"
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
        found: set[Atom] = set(self.star) | set(self.kwstar)
        for values in [*self.pos, *self.kw.values()]:
            found |= values
        return frozenset(found)


@dataclass
class Frame:
    """One evaluation of a module body or of a function in one context."""

    key: CtxKey
    info: FunctionInfo | None
    module: Module
    env: dict[str, set[Atom]]
    entry: Values = EMPTY
    control: list[Values] = field(default_factory=list)
    guards: list[list[tuple[str, str]]] = field(default_factory=list)
    class_envs: list[dict[str, set[Atom]]] = field(default_factory=list)
    class_quals: list[str] = field(default_factory=list)

    @property
    def qual(self) -> str:
        return self.info.qual if self.info else f"{self.module.name}:<module>"

    @property
    def display(self) -> str:
        return self.info.display if self.info else "<module>"

    def control_taints(self) -> Values:
        found: set[Atom] = set(self.entry)
        for values in self.control:
            found |= values
        return frozenset(found)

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
        redactions: Mapping[tuple[CtxKey, Site], frozenset[str]] | None = None,
        cleaned: Mapping[tuple[CtxKey, str], list[tuple[int, frozenset[str]]]] | None = None,
    ) -> None:
        self.project = project
        self.redactions = dict(redactions or {})
        self.cleaned = dict(cleaned or {})
        self.heap = Heap()
        self.record = Record()
        self.module_env: dict[str, dict[str, set[Atom]]] = {n: {} for n in project.modules}
        self.class_env: dict[str, dict[str, set[Atom]]] = {}
        self.class_ext_bases: dict[str, set[str]] = {}
        self.envs: dict[CtxKey, dict[str, set[Atom]]] = {}
        self.params: dict[CtxKey, dict[str, set[Atom]]] = {}
        self.returns: dict[CtxKey, set[Atom]] = {}
        self.entry_control: dict[CtxKey, set[Atom]] = {}
        self.union_env: dict[str, dict[str, set[Atom]]] = {}
        # Values a nested function writes with `nonlocal`, by enclosing function.
        self.nonlocal_env: dict[str, dict[str, set[Atom]]] = {}
        # Kinds of objects made by classes of packages the catalog does not describe.
        self.outside_kinds: set[str] = set()
        # The enclosing calls whose closures a context runs.
        self.scopes: dict[CtxKey, set[CtxKey]] = {}
        self.defaults: dict[str, dict[str, set[Atom]]] = {}
        self.called: set[str] = set()
        # Decorators whose result is not known: not yet, or for good once the values settle.
        self.unknown_wrappers: set[Site] = set()
        self.kept_as_written: set[Site] = set()
        self.changed = False
        self.settled = True

    # The loop ---------------------------------------------------------------------------

    def run(self) -> None:
        for name in sorted(self.project.modules):
            self.ensure((f"{name}:<module>", None, MODULE))
        for qual in sorted(self.project.functions):
            self.ensure((qual, None, ROOT))
        for _ in range(MAX_ROUNDS):
            self.changed = False
            for key in sorted(self.envs, key=_order):
                if key[2] == ROOT and key[0] in self.called:
                    continue
                self.evaluate(key)
            if not self.changed:
                waiting = self.unknown_wrappers - self.kept_as_written
                if not waiting:
                    return
                self.kept_as_written |= waiting
        self.settled = False

    def evaluate(self, key: CtxKey) -> None:
        walker = self.walker(key)
        if key[2] == MODULE:
            walker.run_module()
        else:
            walker.run_function()

    def walker(self, key: CtxKey) -> Walker:
        """The evaluator of one context. After the run it can read any expression again."""
        from agent_capability_scanner.core.evaluate import Walker

        qual, _, tag = key
        if tag == MODULE:
            module = self.project.modules[qual.removesuffix(":<module>")]
            return Walker(self, Frame(key, None, module, self.module_env[module.name]))
        info = self.project.functions[qual]
        module = self.project.modules[info.module]
        entry = frozenset(self.entry_control.get(key, ()))
        return Walker(self, Frame(key, info, module, self.envs[key], entry=entry))

    def add_scope(self, key: CtxKey, func: Func) -> None:
        if func.scope is not None and func.scope not in self.scopes.setdefault(key, set()):
            self.scopes[key].add(func.scope)
            self.changed = True

    def ensure(self, key: CtxKey) -> None:
        if key not in self.envs:
            self.envs[key] = {}
            self.params[key] = {}
            self.returns[key] = set()
            self.entry_control[key] = set()
            self.changed = True

    # Monotone updates -------------------------------------------------------------------

    def add_to(self, target: set[Atom], values: Iterable[Atom]) -> None:
        before = len(target)
        target.update(values)
        if len(target) != before:
            self.changed = True

    def heap_add(self, site: Site, key: str, values: Values) -> None:
        if self.heap.add(site, key, values):
            self.changed = True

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
        result: set[Atom] = set()
        for atom in sorted(callee, key=repr):
            result |= self.call_atom(frame, atom, args, node, site)
        return frozenset(result)

    def call_atom(
        self, frame: Frame, atom: Atom, args: Args, node: ast.Call | None, site: Site
    ) -> Values:
        if isinstance(atom, Func):
            return self.call_function(frame, atom, args, site)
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
        outside = receiver is None or path in self.outside_kinds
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
            self.outside_kinds.add(path)
            self.heap_add(ctx.site, CONTENTS, frozenset(found))
            found.add(made)
        return frozenset(found)

    def attribute(self, frame: Frame, atom: Atom, name: str, site: Site) -> Values:
        # A loop like `x = x.next` would otherwise make a longer name every round.
        if isinstance(atom, Ext) and atom.path.count(".") >= MAX_PATH:
            return frozenset({atom})
        if isinstance(atom, Inst) and atom.member.count(".") >= MAX_MEMBER:
            return frozenset({atom})
        if isinstance(atom, Ext):
            handled = catalog.ext_attribute(
                atom.path, name, catalog.CallCtx(self, frame, None, site, Args())
            )
            return handled if handled is not None else frozenset({Ext(f"{atom.path}.{name}")})
        if isinstance(atom, Inst) and atom.kind == catalog.PATH and name in ("name", "stem"):
            # The last part of a path cannot lead out of the folder it is joined to.
            return bind_to(self.deep(frozenset({atom})), "folder")
        if isinstance(atom, Inst):
            handled = catalog.inst_attribute(atom, name)
            if handled is not None:
                return handled
            member = f"{atom.member}.{name}" if atom.member else name
            return frozenset({Inst(atom.kind, atom.site, member)})
        if isinstance(atom, Mod):
            found: set[Atom] = set()
            sub = self.project.resolve(f"{atom.name}.{name}" if atom.name else name)
            if sub is not None:
                found.add(Mod(sub))
            found |= self.module_env.get(atom.name, {}).get(name, set())
            return frozenset(found)
        if isinstance(atom, Cls):
            own = self.class_attribute(atom.qual, name, None)
            if not own and catalog.is_class_method(name) and self.fields_of(atom.qual):
                return frozenset({Meth(atom, name)})
            return own
        if isinstance(atom, Obj):
            found = set(self.heap.get(atom.site, f"a:{name}"))
            found |= catalog.settings_field(self, frame, atom, name, site)
            if catalog.is_model_method(name):
                found.add(Meth(atom, name))
            for value in self.class_attribute(atom.cls, name, atom):
                if isinstance(value, Func) and value.self_atom and self.is_property(value.qual):
                    found |= self.call_function(frame, value, Args(), site)
                else:
                    found.add(value)
                    # A method the project wrote itself stands before the one it inherits.
                    found.discard(Meth(atom, name))
            return frozenset(found)
        if isinstance(atom, DictV | ListV | Str):
            return frozenset({Meth(atom, name)})
        if isinstance(atom, Taint):
            return self.member(frame, atom, name, site)
        return EMPTY

    def member(self, frame: Frame, atom: Taint, name: str, site: Site) -> Values:
        """An attribute of untraced data. `.text` of an argument is still that argument."""
        if atom.kind == "model":
            return frozenset({replace(atom, part=field_of(atom.part, name, f".{name}"))})
        if is_column(atom):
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
        if kind is None or not any(isinstance(a, Taint) and a.kind == "source" for a in values):
            return EMPTY
        return frozenset({self.leak(frame, kind, site, name, "field")})

    def call_function(
        self, frame: Frame | None, func: Func, args: Args, site: Site, tag: str = ""
    ) -> Values:
        info = self.project.functions.get(func.qual)
        if info is None:
            return EMPTY
        key: CtxKey = (func.qual, site, tag)
        self.ensure(key)
        self.called.add(func.qual)
        self.add_scope(key, func)
        self.bind(info, key, func.self_atom, args)
        if frame is not None:
            control = frame.control_taints()
            self.add_to(self.entry_control[key], control)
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
        return frozenset(self.returns[key])

    def bind(self, info: FunctionInfo, key: CtxKey, self_atom: Atom | None, args: Args) -> None:
        params = self.params[key]
        spec = info.node.args
        names = [a.arg for a in info.params()]
        kwonly = [a.arg for a in spec.kwonlyargs]
        vararg = spec.vararg.arg if spec.vararg else None
        kwarg = spec.kwarg.arg if spec.kwarg else None

        def put(name: str, values: Values) -> None:
            self.add_to(params.setdefault(name, set()), values)

        def spread(name: str, values: Values) -> Values:
            """Untraced data unpacked over parameters: each one gets its own argument."""
            return self.unpacked(info, values, name)

        positional = list(args.pos)
        if self_atom is not None:
            positional.insert(0, frozenset({self_atom}))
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
            found.add(self._leak(kind, info.site, name, "field", info.display))
        return frozenset(found)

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
        for part in reversed(self.project.mro(qual)):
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

    def class_attribute(self, qual: str, name: str, bound: Atom | None) -> Values:
        found: set[Atom] = set()
        for cls in self.project.mro(qual):
            values = self.class_env.get(cls, {}).get(name)
            if not values:
                continue
            for atom in values:
                if isinstance(atom, Func) and bound is not None and self.binds_self(atom.qual):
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
            if name in ("property", "cached_property"):
                return True
        return False

    def binds_self(self, qual: str) -> bool:
        info = self.project.functions.get(qual)
        if info is None or isinstance(info.node, ast.Lambda):
            return False
        names = {d.id for d in info.node.decorator_list if isinstance(d, ast.Name)}
        return "staticmethod" not in names

    # Services for the catalog -----------------------------------------------------------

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
        if detail:
            event.detail.update(detail)

    def context(self, frame: Frame, site: Site, api: str, provider: str) -> ModelCall:
        node_id = site.node_id("context")
        found = self.record.contexts.get(node_id)
        if found is None:
            found = ModelCall(node_id, site, api, provider, frame.display)
            self.record.contexts[node_id] = found
        found.functions.add(frame.qual)
        return found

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
            self.add_to(self.params[key].setdefault(names[0], set()), {impl.self_atom})
            names = names[1:]
        fixed = {a.arg: _choices(a) for a in every if a is not None} if tag == TOOL else {}
        for name in names:
            # The framework rejects anything but the listed values of a `Literal`.
            values = fixed.get(name) or self.unpacked(info, taint, name)
            self.add_to(self.params[key].setdefault(name, set()), values)
        self.add_to(self.entry_control[key], taint)

    def register(self, site: Site, name: str, framework: str, impl: Func, ctx_id: str) -> None:
        tool = self.record.registered.setdefault(
            (site, name), RegisteredTool(site, name, framework, impl.qual)
        )
        tool.offered_by.add(ctx_id)
        self.seed(ctx_id, impl)

    def not_checked(self, frame: Frame, site: Site, reason: str) -> None:
        self.record.not_checked.setdefault((site, reason), set()).add(frame.key)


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
