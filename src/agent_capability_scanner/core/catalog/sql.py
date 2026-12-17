"""The column names in the text of a query, so that a whole row can be judged by them."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from agent_capability_scanner.core.catalog.base import CallCtx
from agent_capability_scanner.core.sensitive import (
    LeakKind,
    field_kind,
    is_advert,
    is_pay,
    is_pay_column,
)
from agent_capability_scanner.core.values import (
    ROWS,
    STORED,
    Atom,
    DictV,
    ListV,
    Site,
    Taint,
    Values,
    at_place,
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


# `p.gross AS before`, `p.gross before`: a column under another name.
RENAMED = re.compile(rf"({PLAIN.pattern})\s+(?:AS\s+)?([\"`\[]?[\w$]+[\"`\]]?)", re.IGNORECASE)
# A number about several rows.
TOTAL = re.compile(r"\s*(?:AVG|SUM|COUNT|MIN|MAX|MEDIAN|STDDEV|PERCENTILE_\w+)\s*\(", re.IGNORECASE)
TABLE = re.compile(
    r"(?:\bFROM|\bJOIN|,)\s+([\w$.\"`\[\]]+)(?:\s+(?:AS\s+)?([\w$]+))?", re.IGNORECASE
)


def selected_columns(sql: str) -> list[tuple[str, LeakKind, int | None]]:
    """The personal and secret result columns, as far as the first SELECT of the text shows them.

    `SELECT *` names none, and neither does an expression without `AS`. Each column comes with
    its place in a row, or None when a `*` before it stands for an unknown number of columns.
    """
    match = SELECT.search(sql)
    if match is None:
        return []
    tables = _tables(sql[match.end(1) :])
    found = []
    starred = False
    for index, item in enumerate(_split(match.group(1))):
        starred = starred or item == "*" or item.endswith(".*")
        renamed = RENAMED.fullmatch(item)
        alias = NAMED.fullmatch(item)
        source = renamed.group(1) if renamed else item if PLAIN.fullmatch(item) else ""
        column = _bare(source)
        name = _bare(renamed.group(2)) if renamed else alias.group(1) if alias else column
        owner = source.rpartition(".")[0]
        owners = [tables[_bare(owner)]] if _bare(owner) in tables else list(tables.values())
        kinds = [k for table in owners or [""] if (k := column_kind(table, column))]
        kind = field_kind(name) or (kinds[0] if kinds else None)
        if is_pay(name) and (TOTAL.match(item) or any(map(is_advert, owners))):
            kind = None
        if kind is not None:
            found.append((name, kind, None if starred else index))
    return found


def column_kind(table: str, column: str) -> LeakKind | None:
    """What a column holds, judged by its own name and that of its table."""
    if is_pay(column) and is_advert(table):
        return None
    return field_kind(column) or ("pii" if is_pay_column(table, column) else None)


def _tables(rest: str) -> dict[str, str]:
    """The tables of a query by the name its columns use for them."""
    end = re.search(r"\b(?:WHERE|GROUP\s+BY|ORDER\s+BY|HAVING|LIMIT)\b", rest, re.IGNORECASE)
    found = {}
    for table, alias in TABLE.findall(rest[: end.start()] if end else rest):
        name = _bare(table)
        found[name if not alias or alias.upper() in AFTER_TABLE else alias] = name
    return found


AFTER_TABLE = {"ON", "USING", "JOIN", "LEFT", "RIGHT", "INNER", "OUTER", "FULL", "CROSS", "NATURAL"}
AFTER_TABLE |= {"UNION", "FETCH", "OFFSET", "FOR", "WINDOW", "AS"}


def _bare(name: str) -> str:
    return name.split(".")[-1].strip('"`[]')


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
        for name, kind, place in selected_columns(text):
            mark = ctx.interp.leak(ctx.frame, kind, ctx.site, name, "field")
            part = "" if place is None else f"[{place}]"
            found.add(Taint(mark.kind, mark.node, part=part, bound=ROWS))
    if found:
        ctx.interp.watch.grow(ctx.frame.env, _slot(cursor), found)
    return frozenset(found)


def fetched(ctx: CallCtx, cursor: Site, name: str) -> Values:
    """The marks of what `cursor.execute` selected earlier in this function."""
    marks = ctx.interp.get(ctx.frame.env, _slot(cursor))
    if name in ONE_VALUE:
        # One value is the first column of the first row.
        found, unknown = at_place(marks, 0)
        if unknown:
            ctx.not_checked(UNPLACED)
        return found
    return one_row(marks) if name in ONE_ROW else marks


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
UNPLACED = (
    "a column of a query is read by its place in the row, and the query does not show "
    "which column that is"
)
ONE_ROW = frozenset({"fetchone", "fetchrow", "first", "one", "one_or_none"})
ONE_VALUE = frozenset({"fetchval", "scalar", "scalar_one", "scalar_one_or_none"})
FETCH = ONE_ROW | ONE_VALUE | {"fetchall", "fetchmany"}


def _slot(cursor: Site) -> str:
    return f"@columns:{cursor}"
