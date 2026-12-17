"""Evaluate expressions to sets of abstract values, and assign them to targets."""

from __future__ import annotations

import ast
import builtins
import re
from typing import TYPE_CHECKING

from agent_capability_scanner.core import catalog
from agent_capability_scanner.core.interpreter import Args
from agent_capability_scanner.core.sensitive import named_secret, rules, text_kinds
from agent_capability_scanner.core.values import (
    ANY_KEY,
    CONTENTS,
    ELEMENTS,
    EMPTY,
    KEYS,
    ROW,
    ROWS,
    WRITTEN,
    Atom,
    Cls,
    DictV,
    Ext,
    Func,
    Inst,
    ListV,
    Mod,
    Obj,
    Site,
    Str,
    Taint,
    Values,
    at_place,
    bind_to,
    constants,
    is_column,
    is_record,
    leaks,
    model_taints,
    one_row,
    union,
    without_columns,
    without_leaks,
    without_records,
)

if TYPE_CHECKING:
    from agent_capability_scanner.core.interpreter import Frame, Interpreter
    from agent_capability_scanner.core.watch import Cells

BUILTINS = frozenset(dir(builtins))
MAX_STRING = 2000
# Longer text is still searched for rules and keys, up to this size.
MAX_TEXT = 200_000
# String methods that answer a question about the text instead of returning it.
ANSWERS = frozenset(
    {
        "startswith",
        "endswith",
        "isdigit",
        "isalnum",
        "isalpha",
        "isidentifier",
        "isnumeric",
        "isspace",
        "count",
        "find",
        "index",
    }
)


class Expressions:
    """The expression half of the walker. `Walker` adds statements."""

    def __init__(self, interp: Interpreter, frame: Frame) -> None:
        self.interp = interp
        self.frame = frame
        self.project = interp.project
        self.heap = interp.heap
        self.watch = interp.watch

    def site(self, node: ast.AST, tag: str = "") -> Site:
        line = getattr(node, "lineno", 0)
        col = getattr(node, "col_offset", 0)
        return Site(self.frame.module.file, line, col, tag)

    def deep(self, values: Values) -> Values:
        return self.interp.deep(values)

    # Names ------------------------------------------------------------------------------

    def lookup(self, name: str) -> Values:
        frame = self.frame
        interp = self.interp
        if frame.class_envs:
            own = self.watch.get(frame.class_envs[-1], name)
            if own is not None:
                return own
        info = frame.info
        if info is not None and name not in info.declared_global:
            if name in info.locals:
                written = interp.get(interp.nonlocal_env[info.qual], name)
                return union(interp.get(frame.env, name), written)
            parent = info.parent
            scopes = interp.scopes_of(frame.key) if parent is not None else set()
            while parent is not None:
                outer = self.project.functions[parent]
                mine = {key for key in scopes if key[0] == parent}
                if name in outer.locals:
                    found = interp.get(interp.nonlocal_env[parent], name)
                    if not mine:
                        return union(found, interp.get(interp.union_env[parent], name))
                    return union(found, *[interp.get(interp.envs[key], name) for key in mine])
                scopes = {up for key in mine for up in interp.scopes_of(key)}
                parent = outer.parent
        held = self.watch.get(interp.module_env[frame.module.name], name)
        if held is not None:
            return held
        if name in BUILTINS:
            return frozenset({Ext(f"builtins.{name}")})
        return EMPTY

    def store(self, name: str, values: Values) -> None:
        frame = self.frame
        info = frame.info
        if frame.class_envs:
            target = frame.class_envs[-1]
        elif info is None or name in info.declared_global:
            target = self.interp.module_env[frame.module.name]
        elif name in info.declared_nonlocal:
            target = self._enclosing_env(name)
        else:
            self.watch.grow(self.interp.union_env[info.qual], name, values)
            target = frame.env
        self.watch.grow(target, name, values)

    def _enclosing_env(self, name: str) -> Cells[str]:
        info = self.frame.info
        parent = info.parent if info else None
        while parent is not None:
            outer = self.project.functions[parent]
            if name in outer.locals:
                return self.interp.nonlocal_env[parent]
            parent = outer.parent
        return self.interp.module_env[self.frame.module.name]

    # Expressions ------------------------------------------------------------------------

    def ev(self, node: ast.expr | None) -> Values:
        if node is None:
            return EMPTY
        if isinstance(node, ast.Constant):
            return self.constant(node)
        if isinstance(node, ast.Name):
            return self.cleaned(node, self.lookup(node.id))
        if isinstance(node, ast.Attribute):
            base = self.ev(node.value)
            site = self.site(node)
            return self.interp.attributes(self.frame, base, node.attr, site)
        if isinstance(node, ast.Subscript):
            return self.subscript(self.ev(node.value), node)
        if isinstance(node, ast.Call):
            return self.call_expr(node)
        if isinstance(node, ast.JoinedStr):
            return self.joined(node)
        if isinstance(node, ast.FormattedValue):
            return self.deep(self.ev(node.value) | self.ev(node.format_spec))
        if isinstance(node, ast.BinOp):
            return self.binop(self.ev(node.left), self.ev(node.right), node.op, node)
        if isinstance(node, ast.BoolOp):
            return self._union(node.values)
        if isinstance(node, ast.UnaryOp):
            return without_leaks(self.deep(self.ev(node.operand)))
        if isinstance(node, ast.Compare):
            return without_leaks(self.deep(self._union([node.left, *node.comparators])))
        if isinstance(node, ast.IfExp):
            self.ev(node.test)
            return self.ev(node.body) | self.ev(node.orelse)
        if isinstance(node, ast.Dict):
            return self.dict_literal(node)
        if isinstance(node, ast.List | ast.Tuple | ast.Set):
            return self.list_literal(node, node.elts)
        if isinstance(node, ast.ListComp | ast.SetComp | ast.GeneratorExp | ast.DictComp):
            return self.comprehension(node)
        if isinstance(node, ast.Lambda):
            return self.define_lambda(node)
        if isinstance(node, ast.Await):
            return self.ev(node.value)
        if isinstance(node, ast.Yield):
            self.yielded(self.ev(node.value))
            return EMPTY
        if isinstance(node, ast.YieldFrom):
            self.yielded(self.heap.iterate(self.ev(node.value)))
            return EMPTY
        if isinstance(node, ast.NamedExpr):
            values = self.ev(node.value)
            self.assign(node.target, values)
            return values
        if isinstance(node, ast.Starred):
            return self.ev(node.value)
        if isinstance(node, ast.Slice):
            self._union([node.lower, node.upper, node.step])
        return EMPTY

    def _union(self, nodes: object) -> Values:
        return union(*[self.ev(n) for n in nodes if isinstance(n, ast.expr)])  # type: ignore[attr-defined]

    def constant(self, node: ast.Constant) -> Values:
        text = node.value
        if not isinstance(text, str) or len(text) > MAX_TEXT:
            return EMPTY
        found: set[Atom] = {Str(text)} if len(text) <= MAX_STRING else set()
        site = self.site(node)
        for kind in text_kinds(text):
            found.add(self.interp.leak(self.frame, kind, site, "text in the code", "text"))
        sentences = rules(text)
        if sentences:
            found.add(self.interp.rule(site, sentences))
        return frozenset(found)

    def cleaned(self, node: ast.Name, values: Values) -> Values:
        """Leave out the leak values the code has replaced in this variable by this line."""
        done = self.interp.cleaned.get((self.frame.key, node.id))
        if not done:
            return values
        gone = {mark for line, marks in done if node.lineno > line for mark in marks}
        return frozenset(a for a in values if not (isinstance(a, Taint) and a.node in gone))

    def joined(self, node: ast.JoinedStr) -> Values:
        """An f-string. If the code writes the host of a URL, the model cannot choose it."""
        parts: list[tuple[str | None, Values]] = []
        for part in node.values:
            values = self.ev(part)
            literal = part.value if isinstance(part, ast.Constant) else None
            parts.append((literal if isinstance(literal, str) else None, values))
        every = self.deep(frozenset(atom for _, values in parts for atom in values))
        return bind_to(every, "host") if self.host_is_fixed(parts) else every

    def host_is_fixed(self, parts: list[tuple[str | None, Values]]) -> bool:
        """Whether the text before the first piece of model output already ends the host."""
        before = ""
        opaque = False
        for literal, values in parts:
            if literal is None:
                if any(isinstance(a, Taint) and a.kind == "model" for a in self.deep(values)):
                    break
                known = constants(values)
                if len(known) == 1:
                    literal = known[0]
                else:
                    # A base address from a setting: what follows has to start a path.
                    before, opaque = "", True
                    continue
            before += literal
        if opaque:
            return before.startswith("/")
        return url_host(before) is not None or (before.startswith("/") and before[1:2] != "/")

    def define_lambda(self, node: ast.Lambda) -> Values:
        qual = self.project.quals[id(node)]
        self.remember_defaults(qual, node.args)
        scope = self.frame.key if self.frame.info is not None else None
        return frozenset({Func(qual, scope=scope)})

    def remember_defaults(self, qual: str, spec: ast.arguments) -> None:
        names = [a.arg for a in [*spec.posonlyargs, *spec.args]]
        pairs: list[tuple[str, ast.expr | None]] = list(
            zip(names[len(names) - len(spec.defaults) :], spec.defaults, strict=True)
        )
        pairs += zip([a.arg for a in spec.kwonlyargs], spec.kw_defaults, strict=True)
        for name, default in pairs:
            if default is None:
                continue
            self.watch.grow(self.interp.defaults[qual], name, self.ev(default))

    def yielded(self, values: Values) -> None:
        info = self.frame.info
        if info is not None and info.is_generator:
            site = Site(info.file, info.node.lineno, info.node.col_offset, "yield")
            self.interp.heap_add(site, ELEMENTS, values)

    def subscript(self, values: Values, node: ast.Subscript) -> Values:
        key_node = node.slice
        if isinstance(key_node, ast.Slice):
            self.ev(key_node)
            found = {a for a in values if isinstance(a, ListV | Taint)} | self._contents(values)
            # `key[:4]` shows a few characters, not the key.
            return frozenset(a for a in found if not (isinstance(a, Taint) and a.kind == "secret"))
        key = self.ev(key_node)
        index = key_node.value if isinstance(key_node, ast.Constant) else None
        names = constants(key)
        found = set()
        for atom in values:
            if isinstance(atom, DictV):
                found |= self.dict_lookup(atom, key, node)
            elif isinstance(atom, ListV) and names and catalog.is_cells(atom):
                for name in names:
                    found |= catalog.cell(self.interp, self.frame, atom, name, self.site(node))
            elif isinstance(atom, ListV):
                cell = self.heap.get(atom.site, f"i:{index}") if isinstance(index, int) else EMPTY
                found |= cell or self.heap.get(atom.site, ELEMENTS)
            elif isinstance(atom, Inst):
                found |= self.heap.get(atom.site, CONTENTS)
            elif isinstance(atom, Ext):
                found |= catalog.ext_item(self.interp, self.frame, atom, names, self.site(node))
            elif isinstance(atom, Taint):
                if isinstance(index, int) and is_column(atom):
                    # `rows[0]` is one row, `row[0]` one field of it.
                    one = frozenset({atom})
                    if atom.bound == ROWS:
                        found |= one_row(one)
                    else:
                        found |= self.place(one, index, self.site(node))
                else:
                    found |= self.item(frozenset({atom}), names, self.site(node))
        return frozenset(found)

    def place(self, values: Values, index: int, site: Site) -> Values:
        """The field in place `index` of a row of a query."""
        found, unknown = at_place(values, index)
        if unknown:
            self.interp.not_checked(self.frame, site, catalog.UNPLACED)
        return found

    def item(self, values: Values, names: list[str], site: Site) -> Values:
        if not names:
            return values
        each = [self.interp.entry(self.frame, values, name, site) for name in names]
        return frozenset().union(*each)

    def _contents(self, values: Values) -> Values:
        found: set[Atom] = set()
        for atom in values:
            if isinstance(atom, Inst):
                found |= self.heap.get(atom.site, CONTENTS)
        return frozenset(found)

    def dict_lookup(self, atom: DictV, key: Values, node: ast.AST) -> Values:
        return self.interp.lookup(self.frame, atom, key, self.site(node))

    def dict_literal(self, node: ast.Dict) -> Values:
        site = self.site(node)
        for key_node, value_node in zip(node.keys, node.values, strict=True):
            values = self.ev(value_node)
            if isinstance(key_node, ast.Constant):
                values = self.column(key_node.value, value_node, values)
            if key_node is None:
                catalog.merge_dicts(self.interp, site, values)
                continue
            self.put_entry(site, self.ev(key_node), values)
        return frozenset({DictV(site)})

    def column(self, name: object, node: ast.expr, values: Values) -> Values:
        """`{"email": row[2]}`: a column by number, named by where it is put."""
        numbered = (
            isinstance(node, ast.Subscript)
            and isinstance(node.slice, ast.Constant)
            and isinstance(node.slice.value, int)
        )
        if not numbered or not isinstance(name, str):
            return values
        return values | self.interp.field_leak(self.frame, values, name, self.site(node))

    def put_entry(self, site: Site, key: Values, values: Values) -> None:
        names = constants(key)
        if names:
            for name in names:
                self.interp.heap_add(site, f"k:{name}", values)
        else:
            self.interp.heap_add(site, ANY_KEY, values)
        self.interp.heap_add(site, KEYS, key)

    def list_literal(self, node: ast.expr, elts: list[ast.expr]) -> Values:
        site = self.site(node)
        exact = True
        for index, elt in enumerate(elts):
            if isinstance(elt, ast.Starred):
                exact = False
                self.interp.heap_add(site, ELEMENTS, self.heap.iterate(self.ev(elt.value)))
                continue
            values = self.ev(elt)
            self.interp.heap_add(site, ELEMENTS, values)
            if exact:
                self.interp.heap_add(site, f"i:{index}", values)
        return frozenset({ListV(site)})

    def items(self, source: Values) -> Values:
        """What `for x in source` binds, also when the source is a database cursor."""
        found = self.heap.iterate(source)
        for atom in source:
            if isinstance(atom, Inst):
                found |= catalog.waiting(self.interp, self.frame.env, atom.site)
        return found

    def comprehension(
        self, node: ast.ListComp | ast.SetComp | ast.GeneratorExp | ast.DictComp
    ) -> Values:
        site = self.site(node)
        pushed = 0
        for generator in node.generators:
            source = self.ev(generator.iter)
            self.assign(generator.target, self.items(source))
            self.frame.control.append(self.deep(source))
            pushed += 1
            for condition in generator.ifs:
                self.frame.control.append(self.deep(self.ev(condition)))
                pushed += 1
        if isinstance(node, ast.DictComp):
            values = self.ev(node.value)
            kept = self.heap.without_columns(values)
            self.put_entry(site, self.ev(node.key), kept)
            result = frozenset({DictV(site)}) | (values - kept)
        else:
            values = self.ev(node.elt)
            kept = self.heap.without_columns(values)
            self.interp.heap_add(site, ELEMENTS, kept)
            result = frozenset({ListV(site)}) | (values - kept)
        del self.frame.control[len(self.frame.control) - pushed :]
        return result

    def binop(self, left: Values, right: Values, op: ast.operator, node: ast.AST) -> Values:
        both = left | right
        if isinstance(op, ast.BitAnd):
            # `set(names) & ALLOWED` only keeps names that are in ALLOWED.
            chosen = [side for side in (left, right) if not model_taints(self.deep(side))]
            if len(chosen) == 1:
                return chosen[0]
        found: set[Atom] = set(self.deep(both))
        site = self.site(node)
        if isinstance(op, ast.Div) and any(
            isinstance(a, Inst) and a.kind == catalog.PATH for a in left
        ):
            found.add(Inst(catalog.PATH, site))
            self.interp.heap_add(site, CONTENTS, frozenset(found - {Inst(catalog.PATH, site)}))
        if isinstance(op, ast.Add) and any(isinstance(a, ListV) for a in both):
            self.interp.heap_add(site, ELEMENTS, self.heap.iterate(left) | self.heap.iterate(right))
            found.add(ListV(site))
        if isinstance(op, ast.BitOr):
            if any(isinstance(a, DictV) for a in both):
                catalog.merge_dicts(self.interp, site, both)
                found.add(DictV(site))
            found |= catalog.chain(self.interp, site, both)
        if isinstance(op, ast.Add) and isinstance(node, ast.BinOp):
            pieces = [(None, part) for part in self.added(node)]
            if self.host_is_fixed(list(pieces)):
                return bind_to(frozenset(found), "host")
        return frozenset(found)

    def added(self, node: ast.expr) -> list[Values]:
        """The operands of `a + b + c`, left to right."""
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            return [*self.added(node.left), self.ev(node.right)]
        return [self.ev(node)]

    # Calls ------------------------------------------------------------------------------

    def call_expr(self, node: ast.Call) -> Values:
        site = self.site(node)
        if isinstance(node.func, ast.Name) and node.func.id == "super" and not node.args:
            return self.super_values()
        callee, untraced = self.callee(node.func)
        args = self.eval_args(node)
        result: Values = EMPTY
        if untraced:
            assert isinstance(node.func, ast.Attribute)  # noqa: S101 - set by callee()
            if all(isinstance(a, Taint) and a.node.startswith(WRITTEN) for a in untraced):
                # A string written in the code: `PROMPT.format(...)` keeps the rules in it.
                result = EMPTY if node.func.attr in ANSWERS else untraced
            else:
                result = self.untraced_method(node, node.func.attr, untraced, args)
            known = any(isinstance(a, Taint) and a.kind != "outside" for a in untraced)
            if known and not callee:
                return result
        if not callee and isinstance(node.func, ast.Attribute):
            ctx = catalog.CallCtx(self.interp, self.frame, node, site, args)
            handled = catalog.fallback_method(node.func.attr, _dotted(node.func), ctx)
            if handled is not None:
                return handled | result
        return union(result, self.interp.call(self.frame, callee, args, node, site))

    def callee(self, func: ast.expr) -> tuple[Values, Values]:
        """What is called, and apart from that the untraced data whose method is called."""
        if not isinstance(func, ast.Attribute):
            return self.ev(func), EMPTY
        direct = self.through_super(func.value, func.attr) or self.through_class(
            func.value, func.attr
        )
        if direct:
            return direct, EMPTY
        base = self.ev(func.value)
        data = self.heap.sorted(base).taints
        rest = base - data if data else base
        return self.interp.attributes(self.frame, rest, func.attr, self.site(func)), data

    def untraced_method(self, node: ast.Call, name: str, data: Values, args: Args) -> Values:
        site = self.site(node)
        if name in ("get", "pop") and args.pos:
            # Which entry is read depends on the key. What it holds does not.
            rest = frozenset(atom for values in args.pos[1:] for atom in values)
            if name == "pop":
                self.interp.replaces(data, constants(args.pos[0]))
            return self.item(data, constants(args.pos[0]), site) | rest
        passed = self.deep(args.all())
        if name in catalog.WHOLE_RECORD:
            return data | passed | self.interp.whole(self.frame, site, data)
        if name == "keys":
            return without_records(data)
        if name in catalog.ONE_ROW:
            data = one_row(data)
        elif name in catalog.ONE_VALUE:
            data = without_columns(data) | self.place(data, 0, site)
        if name in ANSWERS:
            return without_leaks(data | passed)
        if name == "replace" and len(args.pos) >= 2:
            kept = catalog.take_out(self.interp, self.frame, site, args.pos[0], data, literal=True)
            if {"/", "\\"} & set(constants(args.pos[0])):
                kept = bind_to(kept, "folder")
            return kept | self.deep(args.pos[1])
        return data | passed

    def eval_args(self, node: ast.Call) -> Args:
        pos: list[Values] = []
        star: set[Atom] = set()
        kw: dict[str, Values] = {}
        kwstar: set[Atom] = set()
        for arg in node.args:
            if isinstance(arg, ast.Starred):
                values = self.ev(arg.value)
                star |= self.heap.iterate(values) | frozenset(
                    a for a in values if isinstance(a, Taint)
                )
            else:
                pos.append(self.ev(arg))
        for keyword in node.keywords:
            values = self.ev(keyword.value)
            values = self.column(keyword.arg, keyword.value, values)
            if keyword.arg is None:
                kwstar |= values
            else:
                kw[keyword.arg] = kw.get(keyword.arg, EMPTY) | values
        return Args(tuple(pos), kw, frozenset(star), frozenset(kwstar))

    def super_values(self) -> Values:
        info = self.frame.info
        if info is None or info.cls is None or isinstance(info.node, ast.Lambda):
            return EMPTY
        params = info.params()
        if not params:
            return EMPTY
        found: set[Atom] = set()
        bases = self.interp.mro(info.cls)[1:]
        for atom in self.interp.get(self.frame.env, params[0].arg):
            if isinstance(atom, Obj):
                found |= {Obj(base, atom.site) for base in bases}
            elif isinstance(atom, Cls):
                found |= {Cls(base) for base in bases}
        return frozenset(found)

    def through_class(self, node: ast.expr, name: str) -> Values:
        """A method called directly on `type(x)` or `x.__class__`, when the project has it.

        The class is not made into a value that goes on through the program. Doing that made a
        large library take much longer to scan.
        """
        if isinstance(node, ast.Attribute) and node.attr == "__class__":
            of = node.value
        elif (
            isinstance(node, ast.Call)
            and len(node.args) == 1
            and not node.keywords
            and Ext("builtins.type") in self.ev(node.func)
        ):
            of = node.args[0]
        else:
            return EMPTY
        found: set[Atom] = set()
        for atom in self.ev(of):
            if isinstance(atom, Obj):
                found |= self.interp.class_attribute(atom.cls, name, None)
        return frozenset(found)

    def through_super(self, node: ast.expr, name: str) -> Values:
        """A method called through `super()` or `super(Class, self)`, when the project has it.

        It is bound to the object or class at hand, not to the base class.
        """
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Name):
            return EMPTY
        info = self.frame.info
        if node.func.id != "super" or info is None or isinstance(info.node, ast.Lambda):
            return EMPTY
        if len(node.args) == 2:
            starts = {a.qual for a in self.ev(node.args[0]) if isinstance(a, Cls)}
            receivers = self.ev(node.args[1])
        elif not node.args and info.cls is not None and info.params():
            starts = {info.cls}
            receivers = self.interp.get(self.frame.env, info.params()[0].arg)
        else:
            return EMPTY
        found: set[Atom] = set()
        for atom in receivers:
            if isinstance(atom, Obj):
                own, bound = atom.cls, atom
            elif isinstance(atom, Cls):
                # A plain method reached from a class is given its `self` by the caller.
                own, bound = atom.qual, None
            else:
                continue
            for start in sorted(starts):
                found |= self.interp.after(start, name, bound, own)
        return frozenset(found)

    # Assignment -------------------------------------------------------------------------

    def assign(self, target: ast.expr, values: Values) -> None:
        if isinstance(target, ast.Name):
            self.store(target.id, values)
        elif isinstance(target, ast.Attribute):
            for atom in self.ev(target.value):
                self.set_attribute(atom, target.attr, values, self.site(target))
        elif isinstance(target, ast.Subscript):
            key = EMPTY if isinstance(target.slice, ast.Slice) else self.ev(target.slice)
            for atom in self.ev(target.value):
                if isinstance(atom, DictV):
                    self.put_entry(atom.site, key, values)
                elif isinstance(atom, ListV):
                    self.interp.heap_add(atom.site, ELEMENTS, values)
                    # The index may be any position the list has recorded.
                    for entry in list(self.heap.entries(atom.site)):
                        if entry.startswith("i:"):
                            self.interp.heap_add(atom.site, entry, values)
                elif isinstance(atom, Inst | Obj):
                    self.interp.heap_add(atom.site, CONTENTS, self.deep(values))
                    # The headers of a mail message: who it goes to is one of them.
                    for name in constants(key):
                        self.interp.heap_add(atom.site, f"k:{name.lower()}", values)
                elif isinstance(atom, Taint):
                    self.interp.replaces(frozenset({atom}), constants(key))
        elif isinstance(target, ast.Tuple | ast.List):
            self.unpack(target, values)
        elif isinstance(target, ast.Starred):
            self.assign(target.value, values)

    def set_attribute(self, atom: Atom, name: str, values: Values, site: Site) -> None:
        if isinstance(atom, Obj):
            if catalog.is_row(atom):
                ctx = catalog.CallCtx(self.interp, self.frame, None, site, Args())
                catalog.set_on_row(ctx, atom, frozenset({Str(name)}), values)
            self.interp.heap_add(atom.site, f"a:{name}", values)
        elif isinstance(atom, Inst):
            self.interp.heap_add(atom.site, CONTENTS, self.deep(values))
        elif isinstance(atom, Cls):
            self.watch.grow(self.interp.class_env[atom.qual], name, values)
        elif isinstance(atom, Mod) and atom.name in self.interp.module_env:
            self.watch.grow(self.interp.module_env[atom.name], name, values)

    def unpack(self, target: ast.Tuple | ast.List, values: Values) -> None:
        every = self.heap.iterate(values)
        lists = self.heap.sorted(values).lists
        loose = values.difference(lists) if lists else values
        # The marks on the columns of a row, or of rows, that is unpacked.
        columns = frozenset(a for a in values if is_column(a) and not is_record(a))
        row = frozenset(a for a in columns if isinstance(a, Taint) and a.bound == ROW)
        for index, elt in enumerate(target.elts):
            if isinstance(elt, ast.Starred):
                site = self.site(elt)
                self.interp.heap_add(site, ELEMENTS, every)
                self.assign(elt.value, frozenset({ListV(site)}))
                continue
            parts = [self.heap.without_columns(self.heap.iterate(loose))]
            for atom in lists:
                cell = self.heap.get(atom.site, f"i:{index}")
                parts.append(
                    cell or self.heap.without_columns(self.heap.iterate(frozenset({atom})))
                )
            part = union(*parts)
            named = EMPTY
            if isinstance(elt, ast.Name):
                # `for name, email in rows`: columns named by the variables they go to.
                named = self.interp.field_leak(self.frame, part & values, elt.id, self.site(elt))
            part |= named
            # `a, b = rows`: each name gets a row.
            part |= one_row(columns - row)
            if any(isinstance(e, ast.Starred) for e in target.elts[:index]):
                # After `*rest` the place counts from the end of the row.
                if row and not named:
                    self.interp.not_checked(self.frame, self.site(elt), catalog.UNPLACED)
            elif row:
                part |= self.place(row, index, self.site(elt))
            self.assign(elt, part)

    def named_value(self, target: ast.expr, node: ast.expr, values: Values) -> Values:
        """What an assignment to a plain name adds: `API_KEY = "..."`, `email = row[2]`."""
        if not isinstance(target, ast.Name):
            return values
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            if named_secret(target.id, node.value) and not leaks(values):
                site = self.site(node)
                return values | {self.interp.leak(self.frame, "secret", site, target.id, "text")}
            return values
        return self.column(target.id, node, values)


def url_host(text: str) -> str | None:
    """The host of a URL start such as `https://host/`, if nothing can be added to it."""
    match = re.match(r"[A-Za-z][A-Za-z0-9+.-]*://([^/?#\s@\\]+)[/?#]", text)
    return match.group(1) if match else None


def _dotted(node: ast.expr) -> str:
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
    return ".".join(reversed(parts))
