"""Tool-shaped code that no model call offers, and what it can do.

The scan follows a side effect only from a tool that a model call is given. Code that looks like a
tool and has a side effect, but that nothing the scanner reads registers, is neither a finding nor
a limit. Without a note it reads as a clean project. This module finds that code and writes one
`not_checked` entry for each piece. It never makes a finding: with no model call known, there is
no path to judge.

A piece is listed only if it has a tool shape and reaches an effect that no tool or model of the
graph reaches. Ordinary helpers have no tool shape and are not listed, whatever they do. The shapes:

- a function that outside code decorates as a tool (`catalog.TOOL_DECORATORS`);
- a class with a base whose name ends in `Tool`, or one that sets a string `name` and a schema
  (`input_schema`, `args_schema`, `parameters`, `to_params`);
- a function that has the name of a tool schema (`name` with `input_schema` or `parameters`) that no
  model call is given.

A docstring, an annotation, a `name` with a `description`, a table of functions and a file name
are not evidence. This reads what the analysis has already written down and runs nothing.
"""

from __future__ import annotations

import ast
from collections import deque
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from agent_capability_scanner.core import catalog
from agent_capability_scanner.core.findings import DOES
from agent_capability_scanner.core.graph import GraphBuilder
from agent_capability_scanner.core.record import EffectEvent
from agent_capability_scanner.core.values import Site, strings

KIND = "unregistered-tool"
DECORATOR, CLASS, SCHEMA = "decorator", "class", "schema"
# How many effects the sentence names. All of them are in `effects`.
NAMED = 3
SCHEMA_KEYS = ("k:input_schema", "k:inputSchema", "k:parameters")
SCHEMA_MEMBERS = frozenset(
    {"input_schema", "inputSchema", "args_schema", "parameters", "to_params"}
)


@dataclass(frozen=True)
class Piece:
    """One thing that looks like a tool: what it is called, why, and where to start walking."""

    label: str
    name: str
    shape: str
    why: str
    file: str
    line: int
    starts: tuple[str, ...]


def find(builder: GraphBuilder) -> list[dict[str, Any]]:
    """The `not_checked` entries of the tool-shaped code that has an effect nobody analyzes."""
    seen = {edge["to"] for edge in builder.edges.values() if edge["kind"] in ("does", "drives")}
    loose: dict[str, list[EffectEvent]] = {}
    for effect in builder.effect_nodes:
        if effect.node_id not in seen:
            loose.setdefault(effect.func_qual, []).append(effect)
    # Most projects end here: every effect is reached from a tool or a model.
    if not loose:
        return []
    callees: dict[str, set[str]] = {}
    for call in builder.record.calls.values():
        callees.setdefault(call.caller, set()).add(call.callee)
    entries: dict[tuple[str, int, str], dict[str, Any]] = {}
    pieces = [*_decorated(builder), *_classes(builder), *_schemas(builder)]
    for piece in pieces:
        key = (piece.file, piece.line, piece.name)
        effects = _reached(piece.starts, callees, loose)
        if effects and key not in entries:
            entries[key] = _entry(piece, effects)
    return sorted(entries.values(), key=lambda e: (e["file"], e["line"], e["tool"]))


def _reached(
    starts: Iterable[str], callees: dict[str, set[str]], loose: dict[str, list[EffectEvent]]
) -> list[EffectEvent]:
    """The effects of the functions that `starts` reach through the project's own calls."""
    todo = deque(sorted(starts))
    seen = set(todo)
    found: dict[str, EffectEvent] = {}
    while todo:
        current = todo.popleft()
        for effect in loose.get(current, ()):
            found[effect.node_id] = effect
        for callee in sorted(callees.get(current, ())):
            if callee not in seen:
                seen.add(callee)
                todo.append(callee)
    return sorted(found.values(), key=lambda e: (e.site.file, e.site.line, e.node_id))


def _entry(piece: Piece, effects: list[EffectEvent]) -> dict[str, Any]:
    named = [
        f"{DOES.get(e.kind, 'do something')} ({e.api}, {e.site.file}:{e.site.line})"
        for e in effects[:NAMED]
    ]
    if len(effects) > NAMED:
        named.append(f"{len(effects) - NAMED} more")
    reason = (
        f"{piece.label} looks like a tool ({piece.why}) and can {' and '.join(named)};"
        " no model call or tool list that the scanner reads offers it, so no path to it was checked"
    )
    return {
        "file": piece.file,
        "line": piece.line,
        "reason": reason,
        "kind": KIND,
        "tool": piece.name,
        "shape": piece.shape,
        "effects": [
            {
                "kind": e.kind,
                "api": e.api,
                "file": e.site.file,
                "line": e.site.line,
                "function": e.function,
            }
            for e in effects
        ],
    }


# The shapes ---------------------------------------------------------------------------------


def _decorated(builder: GraphBuilder) -> list[Piece]:
    found = []
    for qual, paths in sorted(builder.interp.decorated.items()):
        info = builder.project.functions.get(qual)
        tool = sorted(p for p in paths if catalog.is_tool_decorator(p))
        if info is None or not tool:
            continue
        found.append(
            Piece(
                f"{'method' if info.cls else 'function'} {info.display}",
                info.display,
                DECORATOR,
                f"decorated with {tool[0]}",
                info.file,
                info.node.lineno,
                (qual,),
            )
        )
    return found


def _classes(builder: GraphBuilder) -> list[Piece]:
    project, interp = builder.project, builder.interp
    methods: dict[str, list[str]] = {}
    for qual, function in project.functions.items():
        if function.cls is not None:
            methods.setdefault(function.cls, []).append(qual)
    by_name: dict[str, list[str]] = {}
    for qual, info in project.classes.items():
        by_name.setdefault(info.name, []).append(qual)
    found = []
    for qual, info in sorted(project.classes.items()):
        if qual not in methods:
            continue
        order = project.mro(qual)
        bases = [project.classes[c].name for c in order[1:]]
        bases += [
            p.rpartition(".")[2] for c in order for p in sorted(interp.class_ext_bases.get(c, ()))
        ]
        tool_base = next((b for b in bases if b.endswith("Tool")), None)
        if tool_base is not None:
            why = f"it is based on {tool_base}"
        elif _sets_name(project.classes[c].node for c in order) and _has_schema(
            project.classes[c].node for c in order
        ):
            why = "it sets a name and a schema"
        else:
            continue
        found.append(
            Piece(
                f"class {info.name}",
                info.name,
                CLASS,
                why,
                info.file,
                info.node.lineno,
                _with_helpers(builder, qual, methods, by_name),
            )
        )
    return found


def _with_helpers(
    builder: GraphBuilder, qual: str, methods: dict[str, list[str]], by_name: dict[str, list[str]]
) -> tuple[str, ...]:
    """The methods of a class, and those of every project class they name.

    A method that nothing calls has no object to hold `self.session = Session()`, so the call
    `self.session.start()` is not followed. The class is named in the method, though.
    """
    starts: list[str] = []
    seen = {qual}
    todo = [qual]
    while todo:
        own = methods.get(todo.pop(), [])
        starts += own
        for name in sorted(_names(builder.project.functions[m].node for m in own)):
            for other in by_name.get(name, ()):
                if other not in seen:
                    seen.add(other)
                    todo.append(other)
    return tuple(starts)


def _names(functions: Iterable[ast.AST]) -> set[str]:
    return {n.id for f in functions for n in ast.walk(f) if isinstance(n, ast.Name)}


def _schemas(builder: GraphBuilder) -> list[Piece]:
    """Functions named in a tool schema that no model call is given."""
    given_sites = {tool.site for tool in builder.tool_nodes}
    given_names = {tool.name for tool in builder.tool_nodes}
    schemas: dict[str, list[Site]] = {}
    for site, cells in builder.interp.heap.cells.items():
        if site in given_sites or "k:name" not in cells or not any(k in cells for k in SCHEMA_KEYS):
            continue
        for name in strings(cells["k:name"]):
            if name not in given_names:
                schemas.setdefault(name, []).append(site)
    found = []
    for name, sites in sorted(schemas.items()):
        where = min(sites)
        for qual, info in sorted(builder.project.functions.items()):
            if info.name == name and info.cls is None and info.parent is None:
                found.append(
                    Piece(
                        f"function {info.display}",
                        info.display,
                        SCHEMA,
                        f"a tool schema named {name} is at {where.file}:{where.line}"
                        " and no model call is given it",
                        info.file,
                        info.node.lineno,
                        (qual,),
                    )
                )
    return found


def _sets_name(classes: Iterable[ast.ClassDef]) -> bool:
    return any(_assigned(node, {"name"}, text=True) for node in classes)


def _has_schema(classes: Iterable[ast.ClassDef]) -> bool:
    return any(_assigned(node, SCHEMA_MEMBERS, text=False) for node in classes)


def _assigned(node: ast.ClassDef, names: Iterable[str], *, text: bool) -> bool:
    """Whether the class body gives one of the names a value, or defines it as a method."""
    wanted = set(names)
    for stmt in node.body:
        if (
            not text
            and isinstance(stmt, ast.FunctionDef | ast.AsyncFunctionDef)
            and stmt.name in wanted
        ):
            return True
        targets: list[ast.expr] = []
        value: ast.expr | None = None
        if isinstance(stmt, ast.Assign):
            targets, value = stmt.targets, stmt.value
        elif isinstance(stmt, ast.AnnAssign):
            targets, value = [stmt.target], stmt.value
        if value is None or not any(isinstance(t, ast.Name) and t.id in wanted for t in targets):
            continue
        if not text or (isinstance(value, ast.Constant) and isinstance(value.value, str)):
            return True
    return False
