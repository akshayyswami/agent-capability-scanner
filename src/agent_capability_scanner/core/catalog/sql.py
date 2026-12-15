"""The column names in the text of a query, so that a whole row can be judged by them."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from agent_capability_scanner.core.catalog.base import CallCtx
from agent_capability_scanner.core.sensitive import field_kind
from agent_capability_scanner.core.values import (
    EMPTY,
    ROWS,
    STORED,
    Atom,
    DictV,
    ListV,
    Site,
    Taint,
    Values,
    bind_to,
    constants,
    one_row,
    strings,
)

if TYPE_CHECKING:
    from agent_capability_scanner.core.interpreter import Interpreter
    from agent_capability_scanner.core.watch import Cells

SELECT = re.compile(r"\bSELECT\s+(?:DISTINCT\s+|ALL\s+)?(.*?)\s+FROM\b", re.IGNORECASE | re.DOTALL)
PLAIN = re.compile(r"(?:[\w$]+|\"[^\"]+\"|`[^`]+`|\[[^\]]+\])(?:\.(?:[\w$]+|\"[^\"]+\"|`[^`]+`))*")
NAMED = re.compile(r".*\bAS\s+[\"`\[]?([\w$]+)[\"`\]]?", re.IGNORECASE | re.DOTALL)


def selected_columns(sql: str) -> list[str]:
    """The names of the result columns, as far as the first SELECT of the text shows them.

    `SELECT *` names none, and neither does an expression without `AS`.
    """
    match = SELECT.search(sql)
    if match is None:
        return []
    names = []
    for item in _split(match.group(1)):
        alias = NAMED.fullmatch(item)
        if alias:
            names.append(alias.group(1))
        elif PLAIN.fullmatch(item):
            names.append(item.split(".")[-1].strip('"`[]'))
    return names


def _split(text: str) -> list[str]:
    """Split at the commas that are not inside parentheses."""
    parts, depth, start = [], 0, 0
    for at, char in enumerate(text):
        depth += (char == "(") - (char == ")")
        if char == "," and depth == 0:
            parts.append(text[start:at].strip())
            start = at + 1
    return [*parts, text[start:].strip()]


def column_marks(ctx: CallCtx, sql: Values, cursor: Site) -> Values:
    """Marks for the personal and secret columns a query returns.

    They travel beside the rows, not in the heap: one helper often runs every query of a
    program, and what one caller selects is not in the rows of another.
    """
    found: set[Atom] = set()
    for text in strings(sql):
        for name in selected_columns(text):
            kind = field_kind(name)
            if kind is not None:
                mark = ctx.interp.leak(ctx.frame, kind, ctx.site, name, "field")
                found.add(Taint(mark.kind, mark.node, bound=ROWS))
    if found:
        ctx.interp.watch.grow(ctx.frame.env, _slot(cursor), found)
    return frozenset(found)


def fetched(ctx: CallCtx, cursor: Site, name: str) -> Values:
    """The marks of what `cursor.execute` selected earlier in this function."""
    marks = ctx.interp.get(ctx.frame.env, _slot(cursor))
    return one_row(marks) if name in ONE_ROW else EMPTY if name in ONE_VALUE else marks


def waiting(interp: Interpreter, env: Cells[str], cursor: Site) -> Values:
    """The same for `for row in cursor`."""
    return one_row(interp.get(env, _slot(cursor)))


def stored_apart(ctx: CallCtx, sql: Values, parameters: Values) -> Values:
    """`UPDATE t SET note = ? WHERE id = ?`: which values are stored, and which pick the row."""
    texts = constants(sql)
    if len(texts) != 1 or len(strings(sql)) != 1:
        return parameters
    where = re.search(r"\bWHERE\b", texts[0], re.IGNORECASE)
    if where is None:
        return parameters
    found: set[Atom] = set()
    places = list(PLACE.finditer(texts[0]))
    heap = ctx.interp.heap
    for atom in parameters:
        held: list[Values] = []
        if isinstance(atom, ListV):
            held = [heap.get(atom.site, f"i:{index}") for index in range(len(places))]
        elif isinstance(atom, DictV):
            names = [place.group(1) or place.group(2) for place in places]
            held = [heap.get(atom.site, f"k:{name}") for name in names]
        whole = ctx.deep(frozenset({atom}))
        if not held or ctx.deep(frozenset().union(*held)) != whole:
            # Not every value has a known place.
            return parameters
        for place, values in zip(places, held, strict=True):
            marks = ctx.deep(values)
            found |= bind_to(marks, STORED) if place.start() < where.start() else marks
    return frozenset(found)


PLACE = re.compile(r"%s|\?|%\((\w+)\)s|(?<![:\w]):([a-zA-Z_]\w*)")
ONE_ROW = frozenset({"fetchone", "fetchrow", "first", "one", "one_or_none"})
ONE_VALUE = frozenset({"fetchval", "scalar", "scalar_one", "scalar_one_or_none"})
FETCH = ONE_ROW | ONE_VALUE | {"fetchall", "fetchmany"}


def _slot(cursor: Site) -> str:
    return f"@columns:{cursor}"
