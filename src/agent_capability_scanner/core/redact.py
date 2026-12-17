"""What a first run says about values the code takes out of a text.

Values only grow while the analysis runs, so it cannot forget a key halfway. The first run
notes every `text.replace(key, "...")` and `re.sub(re.escape(key), ...)`. The second run starts
with that knowledge: the result of the call no longer holds the key, and neither does the
variable it is assigned to, from that line on.

The same goes for `form = mask(form)`. A variable keeps every value it ever had, so the first
run compares what it holds with what it is given on that line, and the second run forgets the
difference.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass, field

from agent_capability_scanner.core.evaluate import Walker
from agent_capability_scanner.core.interpreter import Interpreter
from agent_capability_scanner.core.values import Site, Taint, Values, leaks
from agent_capability_scanner.core.watch import CtxKey

Enclosing = list[ast.For | ast.AsyncFor | ast.If]


@dataclass
class Redactions:
    calls: dict[tuple[CtxKey, Site], frozenset[str]] = field(default_factory=dict)
    names: dict[tuple[CtxKey, str], list[tuple[int, frozenset[str]]]] = field(default_factory=dict)


def redactions(interp: Interpreter) -> Redactions | None:
    """The redactions a finished run has seen, or None if there were none."""
    removed = interp.record.removed
    found = Redactions({place: _everywhere(interp, marks) for place, marks in removed.items()})
    for (key, site), marks in sorted(found.calls.items(), key=repr):
        walker = interp.walker(key)
        for stmt, around in _assignments(_body(walker), []):
            target = stmt.targets[0]
            if (
                isinstance(target, ast.Name)
                and isinstance(stmt.value, ast.Call)
                and (stmt.value.lineno, stmt.value.col_offset) == (site.line, site.col)
                and all(_depends(walker, part, marks) for part in around)
            ):
                line = stmt.end_lineno or stmt.lineno
                found.names.setdefault((key, target.id), []).append((line, marks))
    for key in sorted(interp.envs, key=repr):
        held = {name: leaks(frozenset(values)) for name, values in interp.envs[key].items()}
        if any(held.values()):
            _replaced(interp.walker(key), held, found)
    return found if found.calls or found.names else None


def _body(walker: Walker) -> list[ast.stmt]:
    info = walker.frame.info
    node = info.node if info else walker.frame.module.tree
    return [] if isinstance(node, ast.Lambda) else node.body


def _replaced(walker: Walker, held: dict[str, Values], found: Redactions) -> None:
    """Assignments outside loops and branches, after which a name holds less than before."""
    body = _body(walker)
    given: dict[str, list[ast.Assign]] = {}
    for stmt, around in _assignments(body, []):
        target = stmt.targets[0]
        if not around and isinstance(target, ast.Name) and held.get(target.id):
            given.setdefault(target.id, []).append(stmt)
    stores = _stores(body)
    written = walker.interp.nonlocal_env[walker.frame.qual]
    for name, stmts in sorted(given.items()):
        kept: set[str] = set()
        for stmt in reversed(stmts):
            later = [line for line in stores.get(name, []) if line > stmt.lineno]
            if name in written or len(later) != sum(s.lineno > stmt.lineno for s in stmts):
                break
            # With the mark the target's name gives the value, as in the run itself.
            values = walker.named_value(stmt.targets[0], stmt.value, walker.ev(stmt.value))
            kept |= {t.node for t in walker.interp.deep(values)}
            gone = frozenset(
                a.node for a in held[name] if isinstance(a, Taint) and a.node not in kept
            )
            if gone:
                line = stmt.end_lineno or stmt.lineno
                found.names.setdefault((walker.frame.key, name), []).append((line, gone))


def _stores(body: list[ast.stmt]) -> dict[str, list[int]]:
    """Where each name gets a value, without the functions and classes defined inside."""
    found: dict[str, list[int]] = {}
    todo: list[ast.AST] = list(body)
    while todo:
        node = todo.pop()
        name = getattr(node, "name", None) or getattr(node, "rest", None)
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store | ast.Del):
            found.setdefault(node.id, []).append(node.lineno)
        elif isinstance(name, str) and not isinstance(node, ast.alias):
            found.setdefault(name, []).append(getattr(node, "lineno", 0))
        if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef | ast.Lambda):
            todo += ast.iter_child_nodes(node)
    return found


def _everywhere(interp: Interpreter, marks: set[str]) -> frozenset[str]:
    """An environment variable is the same value wherever it is read."""
    events = interp.record.leaks
    read = {(events[m].kind, events[m].label) for m in marks if events[m].origin == "env"}
    same = {m for m, e in events.items() if e.origin == "env" and (e.kind, e.label) in read}
    return frozenset(marks | same)


def _assignments(body: list[ast.stmt], around: Enclosing) -> list[tuple[ast.Assign, Enclosing]]:
    """Plain assignments with the loops and ifs around them. Other blocks are left out."""
    found: list[tuple[ast.Assign, Enclosing]] = []
    for stmt in body:
        if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1:
            found.append((stmt, around))
        elif isinstance(stmt, ast.For | ast.AsyncFor | ast.If):
            found += _assignments(stmt.body, [*around, stmt])
        elif isinstance(stmt, ast.With | ast.AsyncWith):
            found += _assignments(stmt.body, around)
    return found


def _depends(walker: Walker, part: ast.For | ast.AsyncFor | ast.If, marks: frozenset[str]) -> bool:
    """`for key in KEYS` and `if key in text` only skip the removal when there is no key."""
    tested = part.test if isinstance(part, ast.If) else part.iter
    return any(
        marks & {t.node for t in walker.interp.deep(walker.ev(node))}
        for node in ast.walk(tested)
        if isinstance(node, ast.Name | ast.Attribute | ast.Call | ast.Constant)
    ) or (isinstance(part, ast.For) and _only_constants(tested))


def _only_constants(node: ast.expr) -> bool:
    """`for pattern in (EMAIL, PHONE)` always runs."""
    return isinstance(node, ast.Tuple | ast.List) and bool(node.elts)
