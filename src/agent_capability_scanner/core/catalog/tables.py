"""pandas: tables are read from files and databases, and written to them."""

from __future__ import annotations

from agent_capability_scanner.core.catalog.base import (
    CallCtx,
    ExtHandler,
    InstHandler,
    method,
    register,
)
from agent_capability_scanner.core.values import EMPTY, Inst, Values

EXT: dict[str, ExtHandler] = {}
INST: dict[str, InstHandler] = {}

FRAME = "pandas.frame"
FROM_FILE = [
    "csv",
    "excel",
    "json",
    "parquet",
    "table",
    "fwf",
    "xml",
    "html",
    "pickle",
    "feather",
    "orc",
    "sas",
    "spss",
    "stata",
    "hdf",
]
FROM_DATABASE = ("sql", "sql_query", "sql_table")
# Methods that write a file when they are given a path. Without one they return text.
TO_FILE = {f"to_{name}" for name in FROM_FILE} | {"to_latex", "to_markdown", "to_string"}
PATHS = ("path_or_buf", "path", "excel_writer", "buf", "fname")


def _reader(kind: str, api: str) -> ExtHandler:
    return lambda ctx: frozenset({ctx.new(FRAME, frozenset({ctx.source(kind, api)}))})


for _name in FROM_FILE:
    EXT[f"pandas.read_{_name}"] = _reader("file", f"pandas.read_{_name}")
for _name in FROM_DATABASE:
    EXT[f"pandas.read_{_name}"] = _reader("database", f"pandas.read_{_name}")


@register(
    EXT,
    "pandas.DataFrame",
    "pandas.DataFrame.from_records",
    "pandas.DataFrame.from_dict",
    "pandas.Series",
    "pandas.concat",
    "pandas.merge",
    "pandas.json_normalize",
)
def _frame(ctx: CallCtx) -> Values:
    return frozenset({ctx.new(FRAME, ctx.everything())})


@register(EXT, "pandas.eval")
def _eval(ctx: CallCtx) -> Values:
    ctx.effect("code-execution", "pandas.eval", {"code": ctx.arg(0, "expr")})
    return ctx.everything()


def _frame_method(inst: Inst, ctx: CallCtx) -> Values | None:
    name = method(inst)
    held = ctx.deep(frozenset({Inst(FRAME, inst.site)}))
    api = f"pandas.DataFrame.{name}"
    if name in ("eval", "query"):
        # Both run code that is written as `@name.attribute` in the expression.
        ctx.effect("code-execution", api, {"code": ctx.arg(0, "expr")})
    elif name == "to_sql":
        ctx.effect(
            "database-write",
            api,
            {"sql": ctx.arg(0, "name"), "parameters": held},
            {"statement": "INSERT"},
        )
        return EMPTY
    elif name in TO_FILE:
        path = ctx.arg(0, "path")
        for label in PATHS:
            path |= ctx.args.kw.get(label, EMPTY)
        if path:
            ctx.effect("file-write", api, {"path": ctx.deep(path) or path, "data": held})
        return held
    return frozenset({ctx.new(FRAME, held | ctx.everything())}) | held


INST[FRAME] = _frame_method
