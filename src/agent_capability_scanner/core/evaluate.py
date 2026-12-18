"""Run the statements of one module body or one function in one context.

Branch conditions are not decided: both arms run. What a condition depends on is kept as
the "control" of the statements under it, so the graph can say whether the model decides
if an effect happens. A test whose arm always leaves the block (an early return) controls
the rest of the block too.
"""

from __future__ import annotations

import ast
from collections.abc import Sequence

from agent_capability_scanner.core import catalog
from agent_capability_scanner.core.conditions import is_exit
from agent_capability_scanner.core.expressions import Expressions
from agent_capability_scanner.core.interpreter import BASES, KEPT, WRAPPER, Args
from agent_capability_scanner.core.values import (
    ELEMENTS,
    EMPTY,
    Atom,
    Cls,
    Ext,
    Func,
    Inst,
    ListV,
    Mod,
    Obj,
    Site,
    Values,
    constants,
    model_taints,
)


class Walker(Expressions):
    """Statements, imports and definitions."""

    def run_module(self) -> None:
        self.exec_block(self.frame.module.tree.body)

    def run_function(self) -> None:
        info = self.frame.info
        assert info is not None  # noqa: S101 - run_function is only called for functions
        key = self.frame.key
        classes = self.parameter_classes()
        for name, values in self.watch.every(self.interp.params[key]).items():
            for cls, place in classes.get(name, ()):
                values = self.interp.read_as(self.frame, values, cls, place)
            self.store(name, values)
        for name, default in self.watch.every(self.interp.defaults[info.qual]).items():
            self.store(name, default)
        self.annotate_parameters()
        if info.is_generator:
            self.returned(frozenset({ListV(info.site._replace(tag="yield"))}))
        if isinstance(info.node, ast.Lambda):
            self.returned(self.ev(info.node.body))
        else:
            self.exec_block(info.node.body)

    def returned(self, values: Values) -> None:
        self.watch.grow(self.interp.returns, self.frame.key, values)

    def parameter_classes(self) -> dict[str, list[tuple[str, Site]]]:
        """Parameters that take an object of a project class: `request: Request | None`."""
        info = self.frame.info
        if info is None or isinstance(info.node, ast.Lambda):
            return {}
        spec = info.node.args
        found = {}
        for arg in [*spec.posonlyargs, *spec.args, *spec.kwonlyargs]:
            classes = {
                atom.qual
                for node in _one_of(arg.annotation)
                for atom in self.ev(node)
                if isinstance(atom, Cls)
            }
            if classes:
                found[arg.arg] = [(qual, self.site(arg, "data")) for qual in sorted(classes)]
        return found

    def annotate_parameters(self) -> None:
        """A parameter typed as a known client is that client, even if nobody passes one."""
        info = self.frame.info
        if info is None or isinstance(info.node, ast.Lambda):
            return
        spec = info.node.args
        for arg in [*spec.posonlyargs, *spec.args, *spec.kwonlyargs]:
            if arg.annotation is None:
                continue
            site = self.site(arg, "annotation")
            found: set[Atom] = set()
            for node in ast.walk(arg.annotation):
                if not isinstance(node, ast.Name | ast.Attribute):
                    continue
                for atom in self.ev(node):
                    if isinstance(atom, Ext):
                        made = catalog.annotation_instance(atom.path, site)
                        if made is not None and not self.has_context(arg.arg, made):
                            found.add(made)
                    elif isinstance(atom, Cls):
                        given = Obj(atom.qual, site)
                        catalog.fill_settings(self.interp, self.frame, given)
                        found.add(given)
            if found:
                self.store(arg.arg, frozenset(found))

    def has_context(self, name: str, made: Atom) -> bool:
        """Whether the caller already gives this parameter the context object of a server."""
        given = self.watch.get(self.interp.params[self.frame.key], name) or EMPTY
        kind = catalog.MCP_CONTEXT
        return (
            isinstance(made, Inst)
            and made.kind == kind
            and any(isinstance(atom, Inst) and atom.kind == kind for atom in given)
        )

    # Blocks -----------------------------------------------------------------------------

    def exec_block(self, body: list[ast.stmt]) -> None:
        pushed = 0
        for stmt in body:
            test = self.exec_stmt(stmt)
            if (
                test is not None
                and isinstance(stmt, ast.If)
                and (_exits(stmt.body) or _exits(stmt.orelse))
            ):
                self.frame.control.append(test)
                pushed += 1
        del self.frame.control[len(self.frame.control) - pushed :]

    def exec_stmt(self, stmt: ast.stmt) -> Values | None:
        if isinstance(stmt, ast.Expr):
            self.ev(stmt.value)
        elif isinstance(stmt, ast.Assign):
            values = self.ev(stmt.value)
            for target in stmt.targets:
                self.assign(target, self.named_value(target, stmt.value, values))
        elif isinstance(stmt, ast.AnnAssign):
            if stmt.value is not None:
                values = self.ev(stmt.value)
                self.assign(stmt.target, self.named_value(stmt.target, stmt.value, values))
        elif isinstance(stmt, ast.AugAssign):
            self.aug_assign(stmt)
        elif isinstance(stmt, ast.Return):
            if stmt.value is not None and self.frame.info is not None:
                self.returned(self.ev(stmt.value))
        elif isinstance(stmt, ast.If):
            return self.exec_if(stmt)
        elif isinstance(stmt, ast.For | ast.AsyncFor):
            source = self.ev(stmt.iter)
            self.assign(stmt.target, self.items(source))
            self.under(self.deep(source), [stmt.body, stmt.orelse])
        elif isinstance(stmt, ast.While):
            self.under(self.deep(self.ev(stmt.test)), [stmt.body, stmt.orelse])
        elif isinstance(stmt, ast.With | ast.AsyncWith):
            for item in stmt.items:
                values = self.interp.enter(self.frame, self.ev(item.context_expr))
                if item.optional_vars is not None:
                    self.assign(item.optional_vars, values)
            self.exec_block(stmt.body)
        elif isinstance(stmt, ast.Try | ast.TryStar):
            self.exec_block(stmt.body)
            for handler in stmt.handlers:
                self.ev(handler.type)
                self.exec_block(handler.body)
            self.exec_block(stmt.orelse)
            self.exec_block(stmt.finalbody)
        elif isinstance(stmt, ast.FunctionDef | ast.AsyncFunctionDef):
            self.define_function(stmt)
        elif isinstance(stmt, ast.ClassDef):
            self.define_class(stmt)
        elif isinstance(stmt, ast.Import | ast.ImportFrom):
            self.do_import(stmt)
        elif isinstance(stmt, ast.Raise):
            self.ev(stmt.exc)
            self.ev(stmt.cause)
        elif isinstance(stmt, ast.Assert):
            self.ev(stmt.test)
        elif isinstance(stmt, ast.Match):
            self.exec_match(stmt)
        elif isinstance(stmt, ast.Delete):
            for target in stmt.targets:
                if isinstance(target, ast.Subscript):
                    self.interp.replaces(self.ev(target.value), constants(self.ev(target.slice)))
        return None

    def under(self, control: Values, blocks: list[list[ast.stmt]]) -> None:
        self.frame.control.append(control)
        for block in blocks:
            self.exec_block(block)
        self.frame.control.pop()

    def exec_if(self, stmt: ast.If) -> Values:
        test = self.deep(self.ev(stmt.test))
        self.frame.control.append(test)
        self.branch(self.guards_of(stmt.test), stmt.body)
        self.exec_block(stmt.orelse)
        self.frame.control.pop()
        return test

    def branch(self, guards: list[tuple[str, str]], body: list[ast.stmt]) -> None:
        """Code that runs for the tools named in `guards`."""
        self.interp.record.handled.update(guards)
        self.frame.guards.append(guards)
        self.exec_block(body)
        self.frame.guards.pop()

    def guards_of(self, test: ast.expr) -> list[tuple[str, str]]:
        """A comparison of model output with a literal names the tool this branch runs."""
        if isinstance(test, ast.BoolOp):
            return [pair for value in test.values for pair in self.guards_of(value)]
        if not isinstance(test, ast.Compare) or len(test.ops) != 1:
            return []
        left, right, op = test.left, test.comparators[0], test.ops[0]
        names: list[str] = []
        other: ast.expr | None = None
        if isinstance(op, ast.Eq):
            if _is_str(right):
                names, other = [_str(right)], left
            elif _is_str(left):
                names, other = [_str(left)], right
        elif (
            isinstance(op, ast.In)
            and isinstance(right, ast.Tuple | ast.List | ast.Set)
            and right.elts
            and all(_is_str(e) for e in right.elts)
        ):
            names, other = [_str(e) for e in right.elts], left
        if other is None:
            return []
        contexts = model_taints(self.deep(self.ev(other)))
        return [(ctx, name) for ctx in sorted(contexts) for name in names]

    def exec_match(self, stmt: ast.Match) -> None:
        subject = self.ev(stmt.subject)
        contexts = model_taints(self.deep(subject))
        self.frame.control.append(self.deep(subject))
        for case in stmt.cases:
            names = _literal_patterns(case.pattern)
            for node in ast.walk(case.pattern):
                if isinstance(node, ast.MatchAs | ast.MatchStar) and node.name:
                    self.store(node.name, subject | self.heap.iterate(subject))
            self.ev(case.guard)
            self.branch([(ctx, name) for ctx in sorted(contexts) for name in names], case.body)
        self.frame.control.pop()

    def aug_assign(self, stmt: ast.AugAssign) -> None:
        current = self.ev(stmt.target)
        values = self.ev(stmt.value)
        for atom in current:
            if isinstance(atom, ListV):
                self.interp.heap_add(atom.site, ELEMENTS, self.heap.iterate(values))
        self.assign(stmt.target, self.binop(current, values, stmt.op, stmt))

    # Definitions ------------------------------------------------------------------------

    def define_function(self, stmt: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        qual = self.project.quals[id(stmt)]
        self.remember_defaults(qual, stmt.args)
        scope = self.frame.key if self.frame.info is not None else None
        values: Values = frozenset({Func(qual, scope=scope)})
        for decorator in reversed(stmt.decorator_list):
            values = self.decorate(decorator, values, stmt)
        self.store(stmt.name, values)
        if self.frame.info is None and not self.frame.class_envs:
            ctx = catalog.CallCtx(self.interp, self.frame, None, self.site(stmt), Args())
            catalog.cloud_function(ctx, Func(qual))

    def decorate(self, decorator: ast.expr, target: Values, stmt: ast.stmt) -> Values:
        found = self.ev(decorator)
        place = self.site(decorator)
        self.note_decorator(decorator, found, stmt)
        if not found:
            return self.undecorated(place, target)
        result: set[Atom] = set()
        args = Args(pos=(target,))
        for atom in sorted(found, key=repr):
            if isinstance(atom, Func):
                made = self.interp.call_function(self.frame, atom, args, place)
                result |= made or self.undecorated(place, target)
            elif isinstance(atom, Ext | Inst):
                ctx = catalog.CallCtx(self.interp, self.frame, None, self.site(stmt), args)
                handled = catalog.decorate(atom, target, ctx)
                result |= target if handled is None else handled
            else:
                result |= target
        if result:
            self.wrapper(place, unknown=False)
        return frozenset(result)

    def note_decorator(self, decorator: ast.expr, found: Values, stmt: ast.stmt) -> None:
        """Write down which outside code decorates a function, for the list of unregistered tools.

        `@tool` gives the name. `@tool(...)` is a call, so the name of what is called is read.
        """
        if isinstance(decorator, ast.Call):
            found = self.ev(decorator.func)
        for atom in found:
            if isinstance(atom, Ext):
                self.interp.decorated.setdefault(self.project.quals[id(stmt)], set()).add(atom.path)

    def undecorated(self, place: Site, target: Values) -> Values:
        """The bare function, once it is certain that the decorator's result is not known.

        Values only grow, so returning it earlier would keep a way around the wrapper.
        """
        self.watch.read((KEPT, place))
        if place in self.interp.kept_as_written:
            return target
        self.wrapper(place, unknown=True)
        return EMPTY

    def wrapper(self, place: Site, *, unknown: bool) -> None:
        self.watch.replace(self.interp.unknown_wrappers, place, unknown, (WRAPPER, place))

    def define_class(self, stmt: ast.ClassDef) -> None:
        qual = self.project.quals[id(stmt)]
        bases: list[str] = []
        external: set[str] = set()
        for base in stmt.bases:
            for atom in self.ev(base):
                if isinstance(atom, Cls) and atom.qual not in bases:
                    bases.append(atom.qual)
                elif isinstance(atom, Ext):
                    external.add(atom.path)
                elif isinstance(atom, Inst) and (path := catalog.base_class(atom)):
                    external.add(path)
        if self.project.base_quals.get(qual) != tuple(bases):
            self.project.base_quals[qual] = tuple(bases)
            self.interp.new_bases(qual)
        self.watch.read((BASES, qual))
        known = self.interp.class_ext_bases.setdefault(qual, set())
        if not external <= known:
            known |= external
            self.interp.new_bases(qual)
        for keyword in stmt.keywords:
            self.ev(keyword.value)
        env = self.interp.class_env[qual]
        self.frame.class_envs.append(env)
        self.frame.class_quals.append(qual)
        self.exec_block(stmt.body)
        self.frame.class_envs.pop()
        self.frame.class_quals.pop()
        for decorator in stmt.decorator_list:
            self.ev(decorator)
        self.store(stmt.name, frozenset({Cls(qual)}))

    # Imports ----------------------------------------------------------------------------

    def do_import(self, stmt: ast.Import | ast.ImportFrom) -> None:
        if isinstance(stmt, ast.Import):
            for alias in stmt.names:
                self._note_framework(alias.name, stmt)
                if alias.asname:
                    self.store(alias.asname, self.module_value(alias.name))
                else:
                    first = alias.name.split(".")[0]
                    bound = self.module_value(first)
                    if first == self.project.root_package and self.project.resolve(alias.name):
                        # `import agents.tools` in the folder `agents`: the bare name may be an
                        # installed package, and the module it names is the project's own.
                        bound |= frozenset({Mod("")})
                    self.store(first, bound)
            return
        if stmt.level:
            base: str | None = self.project.relative(self.frame.module, stmt.level, stmt.module)
        else:
            base = stmt.module or ""
            self._note_framework(base, stmt, [alias.name for alias in stmt.names])
            ours = self.project.resolve(base) if base else None
            for alias in stmt.names:
                # A name that the project's own module provides is not a module of a framework.
                # A folder without `__init__.py` may lose to an installed package: it is no proof.
                if (
                    ours is not None
                    and self.project.regular(ours)
                    and self.project.has(ours, alias.name)
                ):
                    continue
                # `from google import genai` names the package in the alias, not the module.
                self._note_framework(f"{base}.{alias.name}", stmt)
            base = ours
            if base is None:
                for alias in stmt.names:
                    if alias.name != "*":
                        path = f"{stmt.module}.{alias.name}"
                        self.store(alias.asname or alias.name, self.outside_or_local(path))
                return
        if base is None:
            return
        for alias in stmt.names:
            if alias.name == "*":
                held = self.interp.module_env.get(base)
                names = self.watch.every(held).items() if held is not None else ()
                for name, values in list(names):
                    if not name.startswith("_"):
                        self.store(name, values)
                continue
            self.store(alias.asname or alias.name, self.from_module(base, alias.name))

    def module_value(self, dotted: str) -> Values:
        resolved = self.project.resolve(dotted)
        return frozenset({Mod(resolved) if resolved is not None else Ext(dotted)})

    def outside_or_local(self, path: str) -> Values:
        """`from a import b` where `a` is not loaded from the project, though `a/b.py` may be."""
        sub = self.project.resolve(path)
        if sub is None:
            return frozenset({Ext(path)})
        if path.partition(".")[0] in self.project.libraries:
            return frozenset({Ext(path), Mod(sub)})
        return frozenset({Mod(sub)})

    def from_module(self, module: str, name: str) -> Values:
        found: set[Atom] = set()
        library = self.project.library_name(module, name)
        if library is not None:
            found.add(Ext(library))
        sub = self.project.local(f"{module}.{name}" if module else name)
        if sub is not None:
            found.add(Mod(sub))
        if module in self.interp.module_env:
            found |= self.interp.get(self.interp.module_env[module], name)
        return frozenset(found)

    def _note_framework(self, dotted: str, stmt: ast.stmt, names: Sequence[str] = ()) -> None:
        """Say that a framework is not analyzed, unless the project's own code is what loads."""
        found = self.project.resolve(dotted)
        # A folder of the framework's name is the project's only if it has what is asked of it.
        if found is not None and (
            found in self.project.modules
            or (names and all(self.project.has(found, name) for name in names))
        ):
            return
        reason = catalog.unsupported(dotted)
        if reason:
            self.interp.not_checked(self.frame, self.site(stmt), reason)


def _exits(body: list[ast.stmt]) -> bool:
    if not body:
        return False
    last = body[-1]
    if isinstance(last, ast.Return | ast.Raise | ast.Continue | ast.Break) or is_exit(last):
        return True
    if isinstance(last, ast.If):
        return _exits(last.body) and _exits(last.orelse)
    return False


def _is_str(node: ast.expr) -> bool:
    return isinstance(node, ast.Constant) and isinstance(node.value, str)


def _str(node: ast.expr) -> str:
    assert isinstance(node, ast.Constant)  # noqa: S101 - checked by _is_str
    return str(node.value)


def _literal_patterns(pattern: ast.pattern) -> list[str]:
    if isinstance(pattern, ast.MatchValue) and _is_str(pattern.value):
        return [_str(pattern.value)]
    if isinstance(pattern, ast.MatchOr | ast.MatchSequence):
        # A sequence such as `case "run_sql", {"sql": statement}` names the tool in one place.
        return [name for sub in pattern.patterns for name in _literal_patterns(sub)]
    return []


def _one_of(annotation: ast.expr | None) -> list[ast.expr]:
    """The types a value may have itself, not the ones inside a list: `A | None` has `A`."""
    if isinstance(annotation, ast.Name | ast.Attribute):
        return [annotation]
    if isinstance(annotation, ast.BinOp) and isinstance(annotation.op, ast.BitOr):
        return _one_of(annotation.left) + _one_of(annotation.right)
    if isinstance(annotation, ast.Subscript):
        name = annotation.value
        label = name.attr if isinstance(name, ast.Attribute) else getattr(name, "id", "")
        inner = annotation.slice
        items = inner.elts if isinstance(inner, ast.Tuple) else [inner]
        if label == "Annotated":
            return _one_of(items[0])
        if label in ("Optional", "Union"):
            return [found for item in items for found in _one_of(item)]
    return []
