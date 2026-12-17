"""What must hold for a statement to run, read from the syntax of one function.

For every call in a function this gives the tests that decide whether it runs, and which way
each of them has to come out. A test whose arm leaves the function decides about everything
after it. Nothing is evaluated here: `guards.py` judges the tests against the values.
"""

from __future__ import annotations

import ast
from collections.abc import Iterator
from dataclasses import dataclass, field

EXIT_CALLS = {"sys.exit", "exit", "quit", "os._exit", "os.abort"}


@dataclass(frozen=True)
class Test:
    """`expr` has to be truthy (`wanted`) or falsy (not `wanted`)."""

    __test__ = False  # not a pytest class

    expr: ast.expr
    wanted: bool


@dataclass(frozen=True)
class Returned:
    """A call made earlier came back, so it did not raise."""

    call: ast.Call


@dataclass(frozen=True)
class Drawn:
    """The value comes from this iterable, so it passed the filter that built it."""

    source: ast.expr


@dataclass(frozen=True)
class AllOf:
    parts: tuple[Cond, ...]


@dataclass(frozen=True)
class AnyOf:
    parts: tuple[Cond, ...]


@dataclass(frozen=True)
class Rebound:
    """The name was given this value. `value` is None when it was only added to."""

    name: str
    value: ast.expr | None


Cond = Test | Returned | Drawn | Rebound | AllOf | AnyOf
Conds = tuple[Cond, ...]

# How many conditions are carried along one way through a function. Without a limit, a long
# function costs memory by the square of its length. A function that goes past it has none of
# its conditions counted: to keep some would keep an early check and lose that the name it
# checked was given another value since.
MAX_CONDS = 1000


@dataclass(frozen=True)
class Exit:
    """A way out of a function that does not raise. `value` is None for the end of the body."""

    value: ast.expr | None
    conds: Conds


@dataclass(frozen=True)
class Definition:
    """One assignment to a name. `value` is None when the syntax does not show it."""

    value: ast.expr | None
    conds: Conds


@dataclass
class Flow:
    """The conditions of one function or module body."""

    # At each call, and at each attribute that is set: `loan.closed = True` can change a database.
    calls: dict[tuple[int, int], Conds] = field(default_factory=dict)
    exits: list[Exit] = field(default_factory=list)
    names: dict[str, list[Definition]] = field(default_factory=dict)
    raises: bool = False
    # Set when the function had more conditions than are carried.
    too_long: bool = False

    def at(self, line: int, col: int) -> Conds:
        return self.calls.get((line, col), ())

    def forget_conditions(self) -> None:
        self.calls = dict.fromkeys(self.calls, ())
        self.exits = [Exit(way.value, ()) for way in self.exits]
        self.names = {
            name: [Definition(given.value, ()) for given in all_given]
            for name, all_given in self.names.items()
        }


def flow_of(node: ast.AST) -> Flow:
    """Read one function, lambda or module. Functions defined inside it are not entered."""
    flow = Flow()
    reader = _Reader(flow)
    if isinstance(node, ast.Lambda):
        reader.expr(node.body, ())
        flow.exits.append(Exit(node.body, ()))
    else:
        body = (
            node.body
            if isinstance(node, ast.Module | ast.FunctionDef | ast.AsyncFunctionDef)
            else []
        )
        rest = reader.block(body, ())
        if rest is not None:
            flow.exits.append(Exit(None, rest))
    if flow.too_long:
        flow.forget_conditions()
    return flow


def is_exit(stmt: ast.stmt) -> bool:
    """`sys.exit()` and its relatives end the program as `raise` does."""
    if not isinstance(stmt, ast.Expr) or not isinstance(stmt.value, ast.Call):
        return False
    func = stmt.value.func
    if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
        return f"{func.value.id}.{func.attr}" in EXIT_CALLS
    return isinstance(func, ast.Name) and func.id in EXIT_CALLS


class _Reader:
    def __init__(self, flow: Flow) -> None:
        self.flow = flow
        # What held at each `break` of the loops around the current statement.
        self.breaks: list[list[Conds]] = []

    def also(self, conds: Conds, *more: Cond) -> Conds:
        """`conds` and then `more`. Past the limit nothing is carried for this function."""
        if self.flow.too_long or len(conds) + len(more) > MAX_CONDS:
            self.flow.too_long = True
            return ()
        return (*conds, *more)

    def after(self, before: Conds, over: Conds | None, broken: list[Conds]) -> Conds | None:
        """What holds after a loop: it ran out, or one of its `break`s was taken."""
        ways = [way[len(before) :] for way in [over, *broken] if way is not None]
        if not ways:
            return None
        if len(ways) == 1:
            return self.also(before, *ways[0])
        return self.also(before, AnyOf(tuple(AllOf(way) for way in ways))) if all(ways) else before

    # Statements. Each returns the conditions that hold after it, or None if nothing after
    # it runs.

    def block(self, body: list[ast.stmt], conds: Conds) -> Conds | None:
        for stmt in body:
            after = self.stmt(stmt, conds)
            if after is None:
                return None
            conds = after
        return conds

    def stmt(self, stmt: ast.stmt, conds: Conds) -> Conds | None:
        if isinstance(stmt, ast.If):
            return self.branch(stmt, conds)
        if isinstance(stmt, ast.Return):
            conds = self.expr(stmt.value, conds)
            self.flow.exits.append(Exit(stmt.value, conds))
            return None
        if isinstance(stmt, ast.Raise):
            self.flow.raises = True
            self.expr(stmt.exc, conds)
            return None
        if isinstance(stmt, ast.Break) and self.breaks:
            self.breaks[-1].append(conds)
            return None
        if isinstance(stmt, ast.Continue | ast.Break):
            return None
        if isinstance(stmt, ast.Assert):
            return self.also(self.expr(stmt.test, conds), Test(stmt.test, True))
        if isinstance(stmt, ast.Expr):
            conds = self.expr(stmt.value, conds)
            if is_exit(stmt):
                self.flow.raises = True
                return None
            return conds
        if isinstance(stmt, ast.Assign | ast.AnnAssign | ast.AugAssign):
            return self.assign(stmt, conds)
        if isinstance(stmt, ast.For | ast.AsyncFor):
            conds = self.expr(stmt.iter, conds)
            self.hide(stmt.target, conds)
            held = self.also(conds, Drawn(stmt.iter))
            rest, broken = self.loop(stmt.body, held)
            done = conds
            if rest is not None and not _skips(stmt.body):
                # `for r in recipients: if r not in KNOWN: return`: after the loop, every
                # element has passed the body's checks.
                done = self.also(conds, *rest[len(held) :])
            return self.after(conds, self.block(stmt.orelse, done), broken)
        if isinstance(stmt, ast.While):
            self.expr(stmt.test, conds)
            _, broken = self.loop(stmt.body, self.also(conds, Test(stmt.test, True)))
            endless = isinstance(stmt.test, ast.Constant) and bool(stmt.test.value)
            over = (
                None
                if endless
                else self.block(stmt.orelse, self.also(conds, Test(stmt.test, False)))
            )
            return self.after(conds, over, broken)
        if isinstance(stmt, ast.With | ast.AsyncWith):
            for item in stmt.items:
                conds = self.expr(item.context_expr, conds)
                if item.optional_vars is not None:
                    self.hide(item.optional_vars, conds)
            return self.block(stmt.body, conds)
        if isinstance(stmt, ast.Try | ast.TryStar):
            return self.attempt(stmt, conds)
        if isinstance(stmt, ast.Match):
            return self.match(stmt, conds)
        if isinstance(stmt, ast.ClassDef):
            self.block(stmt.body, conds)
        return conds

    def loop(self, body: list[ast.stmt], held: Conds) -> tuple[Conds | None, list[Conds]]:
        """What holds at the end of one round, and at each `break`."""
        self.breaks.append([])
        rest = self.block(body, held)
        return rest, self.breaks.pop()

    def branch(self, stmt: ast.If, conds: Conds) -> Conds | None:
        base = self.expr(stmt.test, conds)
        yes, no = Test(stmt.test, True), Test(stmt.test, False)
        then = self.block(stmt.body, self.also(base, yes))
        other = self.block(stmt.orelse, self.also(base, no))
        if then is None and other is None:
            return None
        if then is None:
            return other
        if other is None:
            return then
        extra = then[len(base) :], other[len(base) :]
        if len(extra[0]) == 1 and len(extra[1]) == 1:
            return base
        return self.also(base, AnyOf((AllOf(extra[0]), AllOf(extra[1]))))

    def attempt(self, stmt: ast.Try | ast.TryStar, conds: Conds) -> Conds | None:
        body = self.block(stmt.body, conds)
        after = None if body is None else self.block(stmt.orelse, body)
        falls = []
        for handler in stmt.handlers:
            self.expr(handler.type, conds)
            if handler.name:
                self.flow.names.setdefault(handler.name, []).append(Definition(None, conds))
            rest = self.block(handler.body, conds)
            if rest is not None:
                falls.append(rest)
        if after is None and not falls:
            result: Conds | None = None
        elif falls:
            # A handler that carries on means the body may have stopped anywhere.
            result = conds
        else:
            result = after
        if stmt.finalbody:
            last = self.block(stmt.finalbody, conds)
            if last is None:
                return None
        return result

    def match(self, stmt: ast.Match, conds: Conds) -> Conds | None:
        conds = self.expr(stmt.subject, conds)
        left = True
        for case in stmt.cases:
            held = conds
            literals = list(_literals(case.pattern))
            if literals:
                held = self.also(
                    held, AnyOf(tuple(_equals(stmt.subject, value) for value in literals))
                )
            for node in ast.walk(case.pattern):
                if isinstance(node, ast.MatchAs | ast.MatchStar) and node.name:
                    self.flow.names.setdefault(node.name, []).append(Definition(None, conds))
            if case.guard is not None:
                held = (*self.expr(case.guard, held), Test(case.guard, True))
            rest = self.block(case.body, held)
            wildcard = isinstance(case.pattern, ast.MatchAs) and case.pattern.pattern is None
            if wildcard and case.guard is None and rest is None:
                left = False
        return conds if left or any(not _leaves(case.body) for case in stmt.cases) else None

    def assign(self, stmt: ast.Assign | ast.AnnAssign | ast.AugAssign, conds: Conds) -> Conds:
        if stmt.value is None:
            return conds
        conds = self.expr(stmt.value, conds)
        targets = stmt.targets if isinstance(stmt, ast.Assign) else [stmt.target]
        for target in targets:
            if isinstance(target, ast.Name):
                value = None if isinstance(stmt, ast.AugAssign) else stmt.value
                self.flow.names.setdefault(target.id, []).append(Definition(value, conds))
                conds = self.also(conds, Rebound(target.id, value))
            else:
                self.hide(target, conds, stmt.value)
        return conds

    def hide(self, target: ast.expr, conds: Conds, value: ast.expr | None = None) -> None:
        """Names set by something other than a plain assignment."""
        if isinstance(target, ast.Tuple) and value is not None:
            # `ok, reason = check(args)`: `ok` is `check(args)[0]`.
            for index, elt in enumerate(target.elts):
                if isinstance(elt, ast.Name):
                    place = ast.copy_location(ast.Constant(index), elt)
                    item = ast.copy_location(ast.Subscript(value, place, ast.Load()), elt)
                    self.flow.names.setdefault(elt.id, []).append(Definition(item, conds))
                else:
                    self.hide(elt, conds)
            return
        for node in ast.walk(target):
            if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
                self.flow.names.setdefault(node.id, []).append(Definition(None, conds))
            elif isinstance(node, ast.Call):
                self.expr(node, conds)
            elif isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Store):
                self.flow.calls[(node.lineno, node.col_offset)] = conds

    # Expressions. Each returns the conditions that hold once it has been evaluated.

    def expr(self, node: ast.expr | None, conds: Conds) -> Conds:
        if node is None:
            return conds
        if isinstance(node, ast.BoolOp):
            wanted = isinstance(node.op, ast.And)
            held = conds
            for index, value in enumerate(node.values):
                after = self.expr(value, held)
                if index == 0:
                    conds = after
                held = self.also(after, Test(value, wanted))
            return conds
        if isinstance(node, ast.IfExp):
            conds = self.expr(node.test, conds)
            self.expr(node.body, self.also(conds, Test(node.test, True)))
            self.expr(node.orelse, self.also(conds, Test(node.test, False)))
            return conds
        if isinstance(node, ast.ListComp | ast.SetComp | ast.GeneratorExp | ast.DictComp):
            held = conds
            for generator in node.generators:
                held = self.expr(generator.iter, held)
                self.hide(generator.target, held)
                held = self.also(held, Drawn(generator.iter))
                for test in generator.ifs:
                    held = self.also(self.expr(test, held), Test(test, True))
            if isinstance(node, ast.DictComp):
                self.expr(node.key, held)
                self.expr(node.value, held)
            else:
                self.expr(node.elt, held)
            return conds
        if isinstance(node, ast.Lambda):
            return conds
        if isinstance(node, ast.NamedExpr):
            conds = self.expr(node.value, conds)
            self.flow.names.setdefault(node.target.id, []).append(Definition(node.value, conds))
            return conds
        if isinstance(node, ast.Call):
            for child in ast.iter_child_nodes(node):
                given = child.value if isinstance(child, ast.keyword) else child
                if isinstance(given, ast.expr):
                    conds = self.expr(given, conds)
            self.flow.calls[(node.lineno, node.col_offset)] = conds
            return self.also(conds, Returned(node))
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.expr):
                conds = self.expr(child, conds)
        return conds


def _literals(pattern: ast.pattern) -> Iterator[ast.expr]:
    if isinstance(pattern, ast.MatchValue):
        yield pattern.value
    elif isinstance(pattern, ast.MatchOr):
        for sub in pattern.patterns:
            yield from _literals(sub)
    elif isinstance(pattern, ast.MatchAs) and pattern.pattern is not None:
        yield from _literals(pattern.pattern)


def _equals(subject: ast.expr, value: ast.expr) -> Test:
    compare = ast.Compare(left=subject, ops=[ast.Eq()], comparators=[value])
    return Test(ast.copy_location(compare, value), True)


def _breaks(body: list[ast.stmt], kinds: type[ast.stmt] = ast.Break) -> bool:
    """Whether a `break` (or another statement of `kinds`) in this body is for this loop."""
    for stmt in body:
        if isinstance(stmt, kinds):
            return True
        if isinstance(stmt, ast.For | ast.AsyncFor | ast.While):
            if _breaks(stmt.orelse, kinds):
                return True
            continue
        if isinstance(stmt, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            continue
        for name in ("body", "orelse", "finalbody"):
            if _breaks(getattr(stmt, name, []), kinds):
                return True
        for part in [*getattr(stmt, "handlers", []), *getattr(stmt, "cases", [])]:
            if _breaks(part.body, kinds):
                return True
    return False


def _skips(body: list[ast.stmt]) -> bool:
    return _breaks(body) or _breaks(body, ast.Continue)


def _leaves(body: list[ast.stmt]) -> bool:
    last = body[-1] if body else None
    return isinstance(last, ast.Return | ast.Raise | ast.Continue | ast.Break)
