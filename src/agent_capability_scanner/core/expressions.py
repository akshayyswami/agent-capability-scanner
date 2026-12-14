"""Evaluate expressions to sets of abstract values, and assign them to targets."""

from __future__ import annotations

import ast
import builtins
from typing import TYPE_CHECKING

from agent_capability_scanner.core import catalog
from agent_capability_scanner.core.interpreter import Args
from agent_capability_scanner.core.values import (
    ANY_KEY,
    CONTENTS,
    ELEMENTS,
    EMPTY,
    KEYS,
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
    strings,
)

if TYPE_CHECKING:
    from agent_capability_scanner.core.interpreter import Frame, Interpreter

BUILTINS = frozenset(dir(builtins))
MAX_STRING = 2000


class Expressions:
    """The expression half of the walker. `Walker` adds statements."""

    def __init__(self, interp: Interpreter, frame: Frame) -> None:
        self.interp = interp
        self.frame = frame
        self.project = interp.project
        self.heap = interp.heap

    def site(self, node: ast.AST, tag: str = "") -> Site:
        line = getattr(node, "lineno", 0)
        col = getattr(node, "col_offset", 0)
        return Site(self.frame.module.file, line, col, tag)

    def deep(self, values: Values) -> Values:
        return self.interp.deep(values)

    # Names ------------------------------------------------------------------------------

    def lookup(self, name: str) -> Values:
        frame = self.frame
        if frame.class_envs and name in frame.class_envs[-1]:
            return frozenset(frame.class_envs[-1][name])
        info = frame.info
        if info is not None and name not in info.declared_global:
            written = self.interp.nonlocal_env
            if name in info.locals:
                found = frame.env.get(name, set()) | written.get(info.qual, {}).get(name, set())
                return frozenset(found)
            parent = info.parent
            scopes = self.interp.scopes.get(frame.key, set())
            while parent is not None:
                outer = self.project.functions[parent]
                mine = {key for key in scopes if key[0] == parent}
                if name in outer.locals:
                    found = set(written.get(parent, {}).get(name, ()))
                    if not mine:
                        return frozenset(
                            found | self.interp.union_env.get(parent, {}).get(name, set())
                        )
                    for key in mine:
                        found |= self.interp.envs.get(key, {}).get(name, set())
                    return frozenset(found)
                scopes = {up for key in mine for up in self.interp.scopes.get(key, ())}
                parent = outer.parent
        held = self.interp.module_env[frame.module.name].get(name)
        if held is not None:
            return frozenset(held)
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
            self.interp.add_to(
                self.interp.union_env.setdefault(info.qual, {}).setdefault(name, set()), values
            )
            target = frame.env
        self.interp.add_to(target.setdefault(name, set()), values)

    def _enclosing_env(self, name: str) -> dict[str, set[Atom]]:
        info = self.frame.info
        parent = info.parent if info else None
        while parent is not None:
            outer = self.project.functions[parent]
            if name in outer.locals:
                return self.interp.nonlocal_env.setdefault(parent, {})
            parent = outer.parent
        return self.interp.module_env[self.frame.module.name]

    # Expressions ------------------------------------------------------------------------

    def ev(self, node: ast.expr | None) -> Values:
        if node is None:
            return EMPTY
        if isinstance(node, ast.Constant):
            if isinstance(node.value, str) and len(node.value) <= MAX_STRING:
                return frozenset({Str(node.value)})
            return EMPTY
        if isinstance(node, ast.Name):
            return self.lookup(node.id)
        if isinstance(node, ast.Attribute):
            base = self.ev(node.value)
            site = self.site(node)
            found: set[Atom] = set()
            for atom in base:
                found |= self.interp.attribute(self.frame, atom, node.attr, site)
            return frozenset(found)
        if isinstance(node, ast.Subscript):
            return self.subscript(self.ev(node.value), node.slice)
        if isinstance(node, ast.Call):
            return self.call_expr(node)
        if isinstance(node, ast.JoinedStr):
            return self.deep(self._union(part for part in node.values))
        if isinstance(node, ast.FormattedValue):
            return self.deep(self.ev(node.value) | self.ev(node.format_spec))
        if isinstance(node, ast.BinOp):
            return self.binop(self.ev(node.left), self.ev(node.right), node.op, node)
        if isinstance(node, ast.BoolOp):
            return self._union(node.values)
        if isinstance(node, ast.UnaryOp):
            return self.deep(self.ev(node.operand))
        if isinstance(node, ast.Compare):
            return self.deep(self._union([node.left, *node.comparators]))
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
        found: set[Atom] = set()
        for node in nodes:  # type: ignore[attr-defined]
            if isinstance(node, ast.expr):
                found |= self.ev(node)
        return frozenset(found)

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
            values = self.ev(default)
            store = self.interp.defaults.setdefault(qual, {}).setdefault(name, set())
            self.interp.add_to(store, values)

    def yielded(self, values: Values) -> None:
        info = self.frame.info
        if info is not None and info.is_generator:
            site = Site(info.file, info.node.lineno, info.node.col_offset, "yield")
            self.interp.heap_add(site, ELEMENTS, values)

    def subscript(self, values: Values, key_node: ast.expr) -> Values:
        if isinstance(key_node, ast.Slice):
            self.ev(key_node)
            return frozenset(a for a in values if isinstance(a, ListV | Taint)) | self._contents(
                values
            )
        key = self.ev(key_node)
        index = key_node.value if isinstance(key_node, ast.Constant) else None
        found: set[Atom] = set()
        for atom in values:
            if isinstance(atom, DictV):
                found |= self.dict_lookup(atom, key)
            elif isinstance(atom, ListV):
                cell = self.heap.get(atom.site, f"i:{index}") if isinstance(index, int) else EMPTY
                found |= cell or self.heap.get(atom.site, ELEMENTS)
            elif isinstance(atom, Inst):
                found |= self.heap.get(atom.site, CONTENTS)
            elif isinstance(atom, Taint):
                found.add(atom)
        return frozenset(found)

    def _contents(self, values: Values) -> Values:
        found: set[Atom] = set()
        for atom in values:
            if isinstance(atom, Inst):
                found |= self.heap.get(atom.site, CONTENTS)
        return frozenset(found)

    def dict_lookup(self, atom: DictV, key: Values) -> Values:
        return catalog.dict_lookup(self.heap, atom, key)

    def dict_literal(self, node: ast.Dict) -> Values:
        site = self.site(node)
        for key_node, value_node in zip(node.keys, node.values, strict=True):
            values = self.ev(value_node)
            if key_node is None:
                catalog.merge_dicts(self.interp, site, values)
                continue
            self.put_entry(site, self.ev(key_node), values)
        return frozenset({DictV(site)})

    def put_entry(self, site: Site, key: Values, values: Values) -> None:
        names = strings(key)
        if names and len(names) == len(key):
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

    def comprehension(
        self, node: ast.ListComp | ast.SetComp | ast.GeneratorExp | ast.DictComp
    ) -> Values:
        site = self.site(node)
        pushed = 0
        for generator in node.generators:
            source = self.ev(generator.iter)
            self.assign(generator.target, self.heap.iterate(source))
            self.frame.control.append(self.deep(source))
            pushed += 1
            for condition in generator.ifs:
                self.frame.control.append(self.deep(self.ev(condition)))
                pushed += 1
        if isinstance(node, ast.DictComp):
            self.put_entry(site, self.ev(node.key), self.ev(node.value))
            result: Values = frozenset({DictV(site)})
        else:
            self.interp.heap_add(site, ELEMENTS, self.ev(node.elt))
            result = frozenset({ListV(site)})
        del self.frame.control[len(self.frame.control) - pushed :]
        return result

    def binop(self, left: Values, right: Values, op: ast.operator, node: ast.AST) -> Values:
        both = left | right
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
        return frozenset(found)

    # Calls ------------------------------------------------------------------------------

    def call_expr(self, node: ast.Call) -> Values:
        site = self.site(node)
        if isinstance(node.func, ast.Name) and node.func.id == "super" and not node.args:
            return self.super_values()
        callee = self.ev(node.func)
        args = self.eval_args(node)
        if not callee and isinstance(node.func, ast.Attribute):
            ctx = catalog.CallCtx(self.interp, self.frame, node, site, args)
            handled = catalog.fallback_method(node.func.attr, _dotted(node.func), ctx)
            if handled is not None:
                return handled
        return self.interp.call(self.frame, callee, args, node, site)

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
        for atom in self.frame.env.get(params[0].arg, ()):
            if isinstance(atom, Obj):
                found |= {Obj(base, atom.site) for base in self.project.mro(info.cls)[1:]}
            elif isinstance(atom, Cls):
                found |= {Cls(base) for base in self.project.mro(info.cls)[1:]}
        return frozenset(found)

    # Assignment -------------------------------------------------------------------------

    def assign(self, target: ast.expr, values: Values) -> None:
        if isinstance(target, ast.Name):
            self.store(target.id, values)
        elif isinstance(target, ast.Attribute):
            for atom in self.ev(target.value):
                self.set_attribute(atom, target.attr, values)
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
        elif isinstance(target, ast.Tuple | ast.List):
            self.unpack(target, values)
        elif isinstance(target, ast.Starred):
            self.assign(target.value, values)

    def set_attribute(self, atom: Atom, name: str, values: Values) -> None:
        if isinstance(atom, Obj):
            self.interp.heap_add(atom.site, f"a:{name}", values)
        elif isinstance(atom, Inst):
            self.interp.heap_add(atom.site, CONTENTS, self.deep(values))
        elif isinstance(atom, Cls):
            env = self.interp.class_env.setdefault(atom.qual, {})
            self.interp.add_to(env.setdefault(name, set()), values)
        elif isinstance(atom, Mod) and atom.name in self.interp.module_env:
            env = self.interp.module_env[atom.name]
            self.interp.add_to(env.setdefault(name, set()), values)

    def unpack(self, target: ast.Tuple | ast.List, values: Values) -> None:
        every = self.heap.iterate(values)
        for index, elt in enumerate(target.elts):
            if isinstance(elt, ast.Starred):
                site = self.site(elt)
                self.interp.heap_add(site, ELEMENTS, every)
                self.assign(elt.value, frozenset({ListV(site)}))
                continue
            part: set[Atom] = set()
            for atom in values:
                cell = self.heap.get(atom.site, f"i:{index}") if isinstance(atom, ListV) else EMPTY
                part |= cell or self.heap.iterate(frozenset({atom}))
            self.assign(elt, frozenset(part))


def _dotted(node: ast.expr) -> str:
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
    return ".".join(reversed(parts))
