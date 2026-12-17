"""SQLAlchemy: statements, sessions, and rows as objects of a project class.

A row object is an `Obj` whose place says that it came out of the database. The heap has the
source it was read from under "@source" and what picked the row under "@row". Setting an
attribute of such an object changes the database when the session writes its changes, so it
counts as a write, just like a statement does.
"""

from __future__ import annotations

import ast
from typing import TYPE_CHECKING

from agent_capability_scanner.core.catalog import sinks
from agent_capability_scanner.core.catalog.base import (
    CallCtx,
    ExtHandler,
    InstHandler,
    method,
    new_list,
    put_entry,
    register,
)
from agent_capability_scanner.core.catalog.sql import column_kind
from agent_capability_scanner.core.mapped import BASES, COLUMN, SHOWN, Relation
from agent_capability_scanner.core.record import GIVEN, ROWS_OF
from agent_capability_scanner.core.values import (
    ANY_KEY,
    CELLS_AT,
    CONTENTS,
    ELEMENTS,
    EMPTY,
    QUERY,
    RESULT,
    ROW_AT,
    STORED,
    Atom,
    Cls,
    DictV,
    Ext,
    Inst,
    ListV,
    Meth,
    Obj,
    Site,
    Str,
    Taint,
    Values,
    bind_to,
    constants,
    strings,
    union,
)

if TYPE_CHECKING:
    from agent_capability_scanner.core.interpreter import Frame, Interpreter

EXT: dict[str, ExtHandler] = {}
INST: dict[str, InstHandler] = {}

# A session, a connection, an engine, and what makes one of them.
SESSION = "sqlalchemy.session"
STATEMENT = "sqlalchemy.statement"
FRAGMENT = "sqlalchemy.text"
TABLE = "sqlalchemy.table"
COLUMN_OF = "sqlalchemy.column"
# What picks the rows of a statement. Kept apart, because conditions can be added later on.
PICKED = "sqlalchemy.where"
# How a session is named in the output.
API = "sqlalchemy.Session"
WRITTEN_BY = f"{API}.flush"

ANNOTATED = {
    "sqlalchemy.orm.Session": SESSION,
    "sqlalchemy.orm.session.Session": SESSION,
    "sqlalchemy.orm.scoped_session": SESSION,
    "sqlalchemy.orm.sessionmaker": SESSION,
    "sqlalchemy.ext.asyncio.AsyncSession": SESSION,
    "sqlalchemy.ext.asyncio.AsyncConnection": SESSION,
    "sqlalchemy.ext.asyncio.AsyncEngine": SESSION,
    "sqlalchemy.ext.asyncio.async_sessionmaker": SESSION,
    "sqlalchemy.Connection": SESSION,
    "sqlalchemy.Engine": SESSION,
    "sqlalchemy.engine.Connection": SESSION,
    "sqlalchemy.engine.Engine": SESSION,
    "sqlmodel.Session": SESSION,
    "sqlmodel.ext.asyncio.session.AsyncSession": SESSION,
    "flask_sqlalchemy.SQLAlchemy": SESSION,
}
MAKERS = (
    "sqlalchemy.create_engine",
    "sqlalchemy.engine.create_engine",
    "sqlalchemy.ext.asyncio.create_async_engine",
    "sqlmodel.create_engine",
)
PACKAGES = (
    "sqlalchemy",
    "sqlalchemy.sql",
    "sqlalchemy.sql.expression",
    "sqlalchemy.future",
    "sqlalchemy.dialects.mysql",
    "sqlalchemy.dialects.postgresql",
    "sqlalchemy.dialects.sqlite",
    "sqlmodel",
)
FUNCTIONS = ("sqlalchemy.func", "sqlalchemy.sql.func", "sqlmodel.func")
IN_FUNCTIONS = tuple(f"{start}." for start in FUNCTIONS)
# Functions that make a part of a statement out of other parts.
EXPRESSIONS = frozenset(
    {"and_", "or_", "not_", "desc", "asc", "case", "cast", "literal", "distinct", "exists"}
    | {"null", "true", "false", "bindparam", "tuple_", "extract", "between", "type_coerce"}
    | {"nulls_last", "nulls_first", "nullslast", "nullsfirst", "col"}
)

# The place of a list of row objects behind a relation. See also `ROW_AT` and `CELLS_AT`.
LIST_AT = "list|"

CRITERIA = {"where", "filter", "filter_by", "having", "join", "outerjoin", "params"}
ONE = {"first", "one", "one_or_none", "fetchone", "first_or_404", "one_or_404"}
ALL = {"all", "fetchall", "fetchmany", "partitions"}
SCALAR = {"scalar", "scalar_one", "scalar_one_or_none"}
RUN = {"execute", "exec", "scalars", "scalar", "stream", "stream_scalars"}
GET = {"get", "get_one", "get_or_404"}
NEW = {"add", "add_all", "bulk_save_objects", "add_one"}
OPENS = {"connect", "begin", "begin_nested", "session", "connection", "raw_connection"}
OPENS |= {"execution_options", "sessionmaker", "configure", "registry", "__aenter__"}
# Methods that neither read nor change rows by themselves.
QUIET = {"commit", "flush", "rollback", "close", "close_all", "refresh", "expire", "expire_all"}
QUIET |= {"expunge", "expunge_all", "dispose", "create_all", "drop_all", "init_app", "remove"}
QUIET |= {"invalidate", "is_modified", "in_transaction", "prepare", "reset", "aclose", "reflect"}
QUIET |= {"mapped_column", "relationship", "backref", "enable_relationship_loading", "get_bind"}
# Methods of a result row that give all of it.
ROW_AS_A_WHOLE = {"_asdict", "_tuple", "tuple"}
CHANGES_LIST = {"append", "add", "extend", "insert", "remove", "discard", "pop", "clear"}


def _at(ctx: CallCtx, label: str) -> Site:
    """A place for something this call makes, apart for every caller of the function."""
    _, caller, seed = ctx.frame.key
    by = f"{caller.file}:{caller.line}:{caller.col}" if caller is not None else seed
    return Site(ctx.site.file, ctx.site.line, ctx.site.col, f"{label}|{by}")


def is_row(atom: Atom) -> bool:
    return isinstance(atom, Obj) and atom.site.tag.startswith(ROW_AT)


def is_mapped(interp: Interpreter, qual: str) -> bool:
    """Whether a class of the project stands for a table."""
    return any(
        part in interp.mapped.with_table
        or not BASES.isdisjoint(interp.class_ext_bases.get(part, ()))
        for part in interp.mro(qual)
    )


def base_class(atom: Inst) -> str | None:
    """`db.Model` of Flask-SQLAlchemy, as a base class."""
    return "flask_sqlalchemy.Model" if atom.kind == SESSION and method(atom) == "Model" else None


# Declarations ----------------------------------------------------------------------------


@register(
    EXT,
    "sqlalchemy.Column",
    "sqlalchemy.orm.mapped_column",
    "sqlalchemy.orm.relationship",
    "sqlalchemy.orm.backref",
    "sqlalchemy.orm.column_property",
    "sqlalchemy.orm.deferred",
    "sqlalchemy.orm.synonym",
    "sqlmodel.Relationship",
)
def _declared(ctx: CallCtx) -> Values:
    # `MappedClasses` reads these from the class itself.
    return EMPTY


@register(EXT, "sqlalchemy.orm.declarative_base", "sqlalchemy.ext.declarative.declarative_base")
def _base(ctx: CallCtx) -> Values:
    return frozenset({Ext("sqlalchemy.orm.DeclarativeBase")})


@register(EXT, "sqlalchemy.orm.aliased")
def _aliased(ctx: CallCtx) -> Values:
    return ctx.arg(0, "element")


@register(EXT, "sqlalchemy.Table", "sqlalchemy.schema.Table")
def _table(ctx: CallCtx) -> Values:
    """`Table("readers", metadata, Column("phone", String))`"""
    given = ctx.node.args[2:] if ctx.node is not None else []
    names = [
        node.args[0].value
        for node in given
        if isinstance(node, ast.Call) and node.args and isinstance(node.args[0], ast.Constant)
    ]
    interp = ctx.interp
    interp.heap_add(ctx.site, "name", ctx.arg(0, "name"))
    for index, name in enumerate(names):
        if isinstance(name, str):
            interp.heap_add(ctx.site, f"c:{index}", frozenset({Str(name)}))
    return frozenset({Inst(TABLE, ctx.site)})


def class_column(interp: Interpreter, cls: str, name: str) -> Values:
    """`Reader.phone` in a statement."""
    field = interp.mapped.field(interp.mro(cls), name)
    if field is None or not is_mapped(interp, cls):
        return EMPTY
    info = interp.project.classes[cls]
    return frozenset({_column(Site(info.file, info.node.lineno, 0), name, info.name)})


def _column(site: Site, name: str, table: str = "") -> Inst:
    return Inst(COLUMN_OF, Site(site.file, site.line, site.col, f"{table}|{name}|{name}"))


# Expressions -----------------------------------------------------------------------------


def _expression(ctx: CallCtx) -> Values:
    return ctx.everything() | {_column(ctx.site, "")}


for _package in PACKAGES:
    for _name in EXPRESSIONS:
        EXT[f"{_package}.{_name}"] = _expression


def is_function(path: str) -> bool:
    """`func.count`, `func.lower`: a function of the database."""
    return path.startswith(IN_FUNCTIONS)


def function(ctx: CallCtx) -> Values:
    return _expression(ctx)


def _column_method(inst: Inst, ctx: CallCtx) -> Values | None:
    if method(inst) == "label":
        table, name, _ = inst.site.tag.split("|", 2)
        labels = ctx.strings(0, "name") or [name]
        place = inst.site
        return frozenset(
            Inst(COLUMN_OF, Site(place.file, place.line, place.col, f"{table}|{name}|{label}"))
            for label in labels
        )
    # `Reader.id.in_(ids)`, `Reader.name.ilike(text)`
    return ctx.everything() | {Inst(COLUMN_OF, inst.site)}


INST[COLUMN_OF] = _column_method


# Statements ------------------------------------------------------------------------------


def _text(ctx: CallCtx) -> Values:
    """`text("SELECT ...")`: a whole statement, or a part of one."""
    site = _at(ctx, "text")
    ctx.interp.heap_add(site, "sql", ctx.arg(0, "text"))
    ctx.interp.heap_add(site, CONTENTS, ctx.deep(ctx.arg(0, "text")))
    return frozenset({Inst(FRAGMENT, site)})


def _text_method(inst: Inst, ctx: CallCtx) -> Values | None:
    if method(inst) == "bindparams":
        ctx.interp.heap_add(inst.site, "params", ctx.args.all())
        ctx.interp.heap_add(inst.site, CONTENTS, ctx.everything())
    return frozenset({Inst(FRAGMENT, inst.site)})


INST[FRAGMENT] = _text_method


def _run_text(ctx: CallCtx, name: str, text: Inst, node: ast.expr | None) -> Values:
    """`execute(text("DELETE ..."), {"id": 3})` runs like any other SQL text."""
    from agent_capability_scanner.core.interpreter import Args

    heap = ctx.interp.heap
    while isinstance(node, ast.Call) and _is_named(node, "bindparams"):
        node = node.func.value if isinstance(node.func, ast.Attribute) else None
    given = ctx.arg(1, "params") | heap.get(text.site, "params")
    args = Args((heap.get(text.site, "sql"), given))
    # The call to `text` shows how the statement starts when the rest is put in at run time.
    call = node if isinstance(node, ast.Call) else None
    return sinks.execute(ctx.site, name, CallCtx(ctx.interp, ctx.frame, call, ctx.site, args))


def _is_named(call: ast.Call, name: str) -> bool:
    return isinstance(call.func, ast.Attribute) and call.func.attr == name


def _first(ctx: CallCtx) -> ast.expr | None:
    return ctx.node.args[0] if ctx.node is not None and ctx.node.args else None


def _select(ctx: CallCtx) -> Values:
    return _statement(ctx, "SELECT", _flat(ctx))


def _changes(verb: str) -> ExtHandler:
    def handler(ctx: CallCtx) -> Values:
        ctx.interp.heap_add(_at(ctx, "statement"), "t", ctx.arg(0, "table") | ctx.arg(0, "entity"))
        return _statement(ctx, verb, [])

    return handler


CORE: dict[str, ExtHandler] = {
    "text": _text,
    "select": _select,
    "update": _changes("UPDATE"),
    "insert": _changes("INSERT"),
    "delete": _changes("DELETE"),
}
for _package in PACKAGES:
    EXT[f"{_package}.literal_column"] = _text
    for _name, _handler in CORE.items():
        EXT[f"{_package}.{_name}"] = _handler


def _flat(ctx: CallCtx) -> list[Values]:
    """What is selected, one by one. Old code gives a list: `select([a, b])`."""
    found: list[Values] = []
    for values in ctx.args.pos:
        lists = [atom for atom in values if isinstance(atom, ListV)]
        found += [ctx.interp.heap.get(atom.site, ELEMENTS) for atom in lists] or [values]
    found += [frozenset({atom}) for atom in sorted(ctx.args.star, key=repr)]
    return found


def _statement(ctx: CallCtx, verb: str, entities: list[Values]) -> Values:
    site = _at(ctx, "statement")
    ctx.interp.heap_add(site, "verb", frozenset({Str(verb)}))
    # A statement inside another one passes on what picks its rows.
    ctx.interp.heap_add(site, CONTENTS, frozenset({_picked(site)}))
    _selects(ctx, site, entities)
    return frozenset({Inst(STATEMENT, site)})


def _selects(ctx: CallCtx, site: Site, entities: list[Values]) -> None:
    for index, values in enumerate(entities):
        ctx.interp.heap_add(site, f"e:{index}", values)


def _picked(site: Site) -> Inst:
    return Inst(PICKED, Site(site.file, site.line, site.col, f"picked|{site.tag}"))


def _pick(ctx: CallCtx, site: Site, marks: Values) -> None:
    ctx.interp.heap_add(_picked(site).site, CONTENTS, marks)


def _statement_method(inst: Inst, ctx: CallCtx) -> Values | None:
    name, site = method(inst), inst.site
    if name in CRITERIA:
        _pick(ctx, site, ctx.everything())
    elif name in ("values", "ordered_values"):
        ctx.interp.heap_add(site, "stored", ctx.everything())
        ctx.interp.heap_add(site, "new", union(_by_name(ctx), *ctx.args.pos))
    elif name in ("on_conflict_do_update", "on_duplicate_key_update"):
        # The key among the new values tells which row is written over.
        ctx.interp.heap_add(site, "verb", frozenset({Str("UPDATE")}))
        ctx.interp.heap_add(site, "stored", ctx.everything())
        ctx.interp.heap_add(site, "replaces", frozenset({Str("yes")}))
    elif name in ("returning", "with_only_columns", "add_columns"):
        _selects(ctx, site, _flat(ctx))
    elif name == "from_statement":
        _from_text(ctx)
    elif name in ("in_", "is_", "like", "ilike", "contains"):
        return ctx.everything()
    return frozenset({Inst(STATEMENT, site)})


INST[STATEMENT] = _statement_method


def _by_name(ctx: CallCtx) -> Values:
    """`values(id=1, level="x")` as the dict `{"id": 1, "level": "x"}`."""
    site = _at(ctx, "values")
    for name, values in ctx.args.kw.items():
        put_entry(ctx.interp, site, frozenset({Str(name)}), values)
    return frozenset({DictV(site)}) if ctx.args.kw else EMPTY


def _from_text(ctx: CallCtx) -> None:
    for atom in ctx.arg(0, "statement"):
        if isinstance(atom, Inst) and atom.kind == FRAGMENT:
            _run_text(ctx, "execute", atom, _first(ctx))


def _table_method(inst: Inst, ctx: CallCtx) -> Values | None:
    name = method(inst)
    table: Values = frozenset({Inst(TABLE, inst.site)})
    if name in ("insert", "update", "delete", "select"):
        return _statement(ctx, name.upper(), [table] if name == "select" else [])
    return table if name == "alias" else ctx.everything() | {_column(ctx.site, "")}


INST[TABLE] = _table_method


# Rows ------------------------------------------------------------------------------------


def row_object(interp: Interpreter, qual: str, site: Site, source: Values, row: Values) -> Obj:
    _, _, by = site.tag.partition("|")
    made = Obj(qual, Site(site.file, site.line, site.col, f"{ROW_AT}{qual}|{by}"))
    interp.heap_add(made.site, "@source", source)
    interp.heap_add(made.site, "@row", row)
    return made


def row_attribute(interp: Interpreter, frame: Frame, obj: Obj, name: str, site: Site) -> Values:
    """An attribute of a row: a column, or rows of another class behind a relation."""
    if name == "__dict__":
        return every_column(interp, frame, obj, site)
    classes = interp.mro(obj.cls)
    field = interp.mapped.field(classes, name)
    if name.startswith("__") or (field is None and interp.mapped.defines(classes, name)):
        return EMPTY
    source = interp.heap.get(obj.site, "@source")
    if field is None or field is COLUMN or not field.targets:
        # A name that the class does not have may be a column added in a way not read here.
        table = interp.project.classes[obj.cls].name
        return source | _leak(interp, frame, table, name, site)
    return _behind(interp, obj, name, field, source)


def _behind(interp: Interpreter, obj: Obj, name: str, field: Relation, source: Values) -> Values:
    row = interp.heap.get(obj.site, "@row")
    by = obj.site.tag.split("|", 2)[2]
    place = Site(obj.site.file, obj.site.line, obj.site.col, f"|{by}")
    rows: Values = frozenset(
        row_object(interp, target, place, source, row) for target in field.targets
    )
    if field.many is False:
        return rows
    held = Site(place.file, place.line, place.col, f"{LIST_AT}{obj.cls}.{name}|{by}")
    interp.heap_add(held, "@row", row)
    many = new_list(interp, held, rows)
    return many if field.many else many | rows


def every_column(interp: Interpreter, frame: Frame, obj: Obj, site: Site) -> Values:
    """`vars(reader)`"""
    table = interp.project.classes[obj.cls].name
    fields = interp.mapped.fields(interp.mro(obj.cls))
    names = [name for name, field in fields.items() if not field.targets]
    marks = [_leak(interp, frame, table, name, site) for name in names]
    return union(interp.heap.get(obj.site, "@source"), *marks)


def _leak(interp: Interpreter, frame: Frame, table: str, name: str, site: Site) -> Values:
    kind = column_kind(table, name)
    return frozenset({interp.leak(frame, kind, site, name, "field")}) if kind else EMPTY


def _cells(
    ctx: CallCtx, entities: list[Values], source: Values, row: Values
) -> list[tuple[str, Values]]:
    """The columns of a result with their names. An object of a class is one column."""
    interp = ctx.interp
    found: list[tuple[str, Values]] = []
    unknown = False
    for values in entities:
        names: set[str] = set()
        held: set[Atom] = set()
        whole: list[tuple[str, Values]] = []
        for atom in sorted(values, key=repr):
            if isinstance(atom, Cls):
                names.add(interp.project.classes[atom.qual].name)
                made = row_object(interp, atom.qual, _at(ctx, ""), source, row)
                _show_fields(ctx, made, source)
                held.add(made)
            elif isinstance(atom, Inst) and atom.kind == COLUMN_OF:
                table, name, label = atom.site.tag.split("|", 2)
                names.add(label)
                held |= source | _leak(interp, ctx.frame, table, name, ctx.site)
            elif isinstance(atom, Inst) and atom.kind == FRAGMENT:
                for name in strings(interp.heap.get(atom.site, "sql")):
                    names.add(name)
                    held |= source | _leak(interp, ctx.frame, "", name, ctx.site)
            elif isinstance(atom, Inst) and atom.kind == TABLE and not atom.member:
                whole += _columns(ctx, atom, source)
            elif isinstance(atom, Inst) and atom.kind in (TABLE, STATEMENT):
                # `readers.c.phone`, `subquery.c.phone`
                name = method(atom)
                names.add(name)
                held |= source | _leak(interp, ctx.frame, _table_name(ctx, atom), name, ctx.site)
            elif not isinstance(atom, Taint) or atom.kind == "outside":
                unknown = True
        unknown = unknown or not values
        if whole:
            found += whole
        else:
            found.append((min(names, default=""), frozenset(held) or source))
    interp.open_point(
        ctx.frame,
        ctx.site,
        ROWS_OF,
        "the class of these database rows is not known, so personal columns in them and changes"
        " to them are not checked"
        if unknown
        else "",
    )
    return found


def _show_fields(ctx: CallCtx, obj: Obj, source: Values) -> None:
    """SQLModel and dataclass rows show all their columns when they are printed or dumped."""
    interp = ctx.interp
    classes = interp.mro(obj.cls)
    if all(SHOWN.isdisjoint(interp.class_ext_bases.get(part, ())) for part in classes):
        return
    table = interp.project.classes[obj.cls].name
    for name, field in interp.mapped.fields(classes).items():
        if not field.targets:
            marks = source | _leak(interp, ctx.frame, table, name, ctx.site)
            interp.heap_add(obj.site, f"a:{name}", marks)


def _table_name(ctx: CallCtx, atom: Inst) -> str:
    return "".join(strings(ctx.interp.heap.get(atom.site, "name"))[:1])


def _columns(ctx: CallCtx, table: Inst, source: Values) -> list[tuple[str, Values]]:
    entries = ctx.interp.heap.entries(table.site)
    count = sum(1 for key in entries if key.startswith("c:"))
    names = ["".join(strings(frozenset(entries.get(f"c:{i}", ())))) for i in range(count)]
    title = _table_name(ctx, table)
    return [
        (name, source | _leak(ctx.interp, ctx.frame, title, name, ctx.site)) for name in names
    ] or [("", source)]


def _read(ctx: CallCtx, api: str, entities: list[Values], row: Inst) -> tuple[Values, Values]:
    """The rows that a statement gives, and the first column of each."""
    interp = ctx.interp
    source = ctx.source("database", api)
    interp.record.sources[source.node].asked_with.add(row)
    cells = _cells(ctx, entities, frozenset({source}), frozenset({row}))
    _, _, by = _at(ctx, "").tag.partition("|")
    site = Site(ctx.site.file, ctx.site.line, ctx.site.col, f"{CELLS_AT}{by}")
    for index, (name, values) in enumerate(cells):
        interp.heap_add(site, f"i:{index}", values)
        interp.heap_add(site, ELEMENTS, values)
        if name:
            interp.heap_add(site, f"n:{name}", values)
    interp.heap_add(site, "@source", frozenset({source}))
    return frozenset({ListV(site)}), cells[0][1] if cells else frozenset({source})


def cell(interp: Interpreter, frame: Frame, row: ListV, name: str, site: Site) -> Values:
    """`row.phone`, `row["phone"]`, `row.Reader` for a row of a result."""
    if name == "_mapping":
        return frozenset({row})
    if name in ROW_AS_A_WHOLE:
        return frozenset({Meth(row, name)})
    found = interp.heap.get(row.site, f"n:{name}")
    if found:
        return found
    return interp.heap.get(row.site, "@source") | _leak(interp, frame, "", name, site)


def is_cells(atom: ListV) -> bool:
    return atom.site.tag.startswith(CELLS_AT)


def _result(ctx: CallCtx, label: str, rows: Values, scalars: Values) -> Values:
    site = _at(ctx, f"result-{label}")
    ctx.interp.heap_add(site, CONTENTS, rows)
    ctx.interp.heap_add(site, "scalars", scalars)
    return frozenset({Inst(RESULT, site)})


def _fetch(inst: Inst, ctx: CallCtx) -> Values | None:
    """What `first`, `all`, `scalars` and the like take out of a result."""
    name, heap = method(inst), ctx.interp.heap
    rows = heap.get(inst.site, CONTENTS)
    scalars = heap.get(inst.site, "scalars")
    if name in ONE:
        return rows
    if name in ALL:
        return new_list(ctx.interp, _at(ctx, "all"), rows)
    if name in SCALAR:
        return scalars
    if name == "scalars":
        return _result(ctx, "scalars", scalars, scalars)
    if name == "mappings":
        tables = [_mapping(ctx, atom) for atom in rows if isinstance(atom, ListV)]
        return _result(ctx, "mappings", union(*tables), scalars)
    return None


def _mapping(ctx: CallCtx, row: ListV) -> Values:
    site = _at(ctx, "mapping")
    entries = ctx.interp.heap.entries(row.site)
    named = {key[2:]: frozenset(values) for key, values in entries.items() if key[:2] == "n:"}
    for name, values in named.items():
        put_entry(ctx.interp, site, frozenset({Str(name)}), values)
    if len(named) < sum(1 for key in entries if key.startswith("i:")):
        ctx.interp.heap_add(site, ANY_KEY, frozenset(entries.get("@source", ())))
    return frozenset({DictV(site)})


def _result_method(inst: Inst, ctx: CallCtx) -> Values | None:
    found = _fetch(inst, ctx)
    if found is not None:
        return found
    return EMPTY if method(inst) in ("keys", "close") else frozenset({Inst(RESULT, inst.site)})


INST[RESULT] = _result_method


# `session.query(Reader)` -----------------------------------------------------------------


def query(ctx: CallCtx, entities: list[Values]) -> Values:
    """A query runs when it is looped over, so its rows are there from the start."""
    site = _at(ctx, "query")
    rows, scalars = _read(ctx, f"{API}.query", entities, _picked(site))
    single = len(entities) == 1 and any(isinstance(atom, Cls) for atom in entities[0])
    ctx.interp.heap_add(site, CONTENTS, scalars if single else rows)
    ctx.interp.heap_add(site, "scalars", scalars)
    _selects(ctx, site, entities)
    return frozenset({Inst(QUERY, site)})


def class_query(interp: Interpreter, frame: Frame, cls: Cls, site: Site) -> Values:
    """`Reader.query` of Flask-SQLAlchemy."""
    if all(
        "flask_sqlalchemy.Model" not in interp.class_ext_bases.get(part, ())
        for part in interp.mro(cls.qual)
    ):
        return EMPTY
    from agent_capability_scanner.core.interpreter import Args

    return query(CallCtx(interp, frame, None, site, Args()), [frozenset({cls})])


def _query_method(inst: Inst, ctx: CallCtx) -> Values | None:
    name, site, interp = method(inst), inst.site, ctx.interp
    if name in GET:
        entity = interp.heap.get(site, "e:0")
        return _get(ctx, entity, ctx.arg(0, "ident"))
    found = _fetch(inst, ctx)
    if found is not None:
        return found
    if name in CRITERIA:
        _pick(ctx, site, ctx.everything())
    elif name == "from_statement":
        _from_text(ctx)
    elif name in ("update", "delete"):
        stored = ctx.everything() if name == "update" else EMPTY
        _change(ctx, name.upper(), f"sqlalchemy.Query.{name}", frozenset({_picked(site)}), stored)
        return EMPTY
    elif name in ("count", "exists"):
        return frozenset(a for a in ctx.deep(frozenset({inst})) if _is_source(a))
    return frozenset({Inst(QUERY, site)})


def _is_source(atom: Atom) -> bool:
    return isinstance(atom, Taint) and atom.kind == "source"


INST[QUERY] = _query_method


# Sessions --------------------------------------------------------------------------------


@register(EXT, *ANNOTATED, *MAKERS)
def _session(ctx: CallCtx) -> Values:
    return frozenset({ctx.new(SESSION)})


def _session_method(inst: Inst, ctx: CallCtx) -> Values | None:
    name = method(inst)
    if not name or name in OPENS:
        return frozenset({Inst(SESSION, inst.site)})
    if ".func." in f".{inst.member}":
        return _expression(ctx)
    if name == "delete" and any(is_row(atom) for atom in ctx.arg(0, "instance")):
        return _delete(ctx)
    if name in CORE:
        entity = ctx.arg(0, "table")
        about_tables = any(isinstance(a, Cls) or _kind(a) == TABLE for a in entity)
        if about_tables or name in ("text", "select"):
            return CORE[name](ctx)
    found = _use(name, ctx)
    if found is not None:
        return found
    if name in QUIET or name[:1].isupper():
        return EMPTY
    return ctx.interp.unknown_call(ctx, "sqlalchemy", None)


INST[SESSION] = _session_method


def _kind(atom: Atom) -> str:
    return atom.kind if isinstance(atom, Inst) else ""


def _use(name: str, ctx: CallCtx) -> Values | None:
    """What a session does with rows and statements."""
    if name in RUN:
        return _run(name, ctx)
    if name in GET:
        return _get(ctx, ctx.arg(0, "entity"), ctx.arg(1, "ident"))
    if name == "query":
        return query(ctx, _flat(ctx))
    if name in NEW:
        return _add(ctx, name)
    if name == "delete":
        return _delete(ctx)
    if name == "merge":
        merged = ctx.arg(0, "instance")
        if _known(ctx, merged, "the object that is merged here"):
            row, stored = _by_key(ctx, merged, EMPTY)
            _change(ctx, "UPDATE", f"{API}.merge", row, stored)
        return merged
    if name == "bulk_insert_mappings":
        _insert(ctx, f"{API}.{name}", ctx.deep(ctx.arg(1, "mappings")))
        return EMPTY
    if name == "bulk_update_mappings":
        row, stored = _by_key(ctx, ctx.arg(1, "mappings"), ctx.arg(0, "mapper"))
        _change(ctx, "UPDATE", f"{API}.{name}", row, stored)
        return EMPTY
    if name == "run_sync":
        from agent_capability_scanner.core.interpreter import Args

        given = (frozenset({ctx.new(SESSION)}), *ctx.args.pos[1:])
        args = Args(given, ctx.args.kw, ctx.args.star, ctx.args.kwstar)
        return ctx.interp.call(ctx.frame, ctx.arg(0, "fn"), args, ctx.node, ctx.site)
    return None


def untraced(name: str, ctx: CallCtx) -> Values | None:
    """`current().get(Reader, key)`: a session nobody passes, known by what it is given."""
    given = ctx.args.pos[0] if ctx.args.pos else EMPTY
    interp = ctx.interp
    if name in RUN:
        fits = any(_kind(atom) in (STATEMENT, FRAGMENT) for atom in given)
    elif name in GET:
        fits = len(ctx.args.pos) > 1 and any(
            isinstance(atom, Cls) and is_mapped(interp, atom.qual) for atom in given
        )
    elif name == "query":
        fits = any(isinstance(atom, Cls) and is_mapped(interp, atom.qual) for atom in given)
    elif name == "delete":
        fits = any(is_row(atom) for atom in given)
    elif name in ("add", "merge"):
        fits = any(
            isinstance(atom, Obj) and not is_row(atom) and is_mapped(interp, atom.cls)
            for atom in given
        )
    else:
        return None
    return _use(name, ctx) if fits else None


def _get(ctx: CallCtx, entity: Values, key: Values) -> Values:
    site = _at(ctx, "get")
    _pick(ctx, site, ctx.deep(key))
    return _read(ctx, f"{API}.get", [entity], _picked(site))[1]


def _run(name: str, ctx: CallCtx) -> Values:
    given = ctx.arg(0, "statement")
    if not _known(ctx, given, "the statement that is run here"):
        return EMPTY
    insts = [atom for atom in sorted(given, key=repr) if isinstance(atom, Inst)]
    texts = [atom for atom in insts if atom.kind == FRAGMENT]
    made = [atom for atom in insts if atom.kind == STATEMENT]
    if not made and not texts:
        return sinks.execute(ctx.site, name, ctx)
    interp = ctx.interp
    found = [_run_text(ctx, name, atom, _first(ctx)) for atom in texts]
    for atom in made:
        entries = interp.heap.entries(atom.site)
        count = sum(1 for key in entries if key.startswith("e:"))
        entities = [frozenset(entries.get(f"e:{index}", ())) for index in range(count)]
        verbs = strings(frozenset(entries.get("verb", ())))
        api = f"{API}.{name}"
        for verb in verbs:
            if verb != "SELECT":
                _write(ctx, verb, api, atom, frozenset(entries.get("stored", ())))
        if "SELECT" not in verbs and not entities:
            # Without `returning`, a change gives no rows.
            found.append(_result(ctx, "write", EMPTY, EMPTY))
            continue
        rows, scalars = _read(ctx, api, entities, _picked(atom.site))
        if name == "scalar":
            found.append(scalars)
        elif name in ("scalars", "stream_scalars") or (name == "exec" and len(entities) == 1):
            found.append(_result(ctx, "scalars", scalars, scalars))
        else:
            found.append(_result(ctx, "rows", rows, scalars))
    return union(*found)


# Changes ---------------------------------------------------------------------------------


def _write(ctx: CallCtx, verb: str, api: str, statement: Inst, stored: Values) -> None:
    """Run an `update`, `insert` or `delete`."""
    heap, many = ctx.interp.heap, ctx.arg(1, "params")
    if verb == "INSERT":
        if not heap.get(statement.site, "replaces"):
            _insert(ctx, api, stored | ctx.deep(many))
    elif heap.get(statement.site, "replaces"):
        new = heap.get(statement.site, "new") | many
        row, rest = _by_key(ctx, new, heap.get(statement.site, "t"))
        _change(ctx, "UPDATE", api, row, stored | rest)
    else:
        # `execute(update(Reader), [{"id": 1, "level": "x"}])` finds the rows by their keys.
        row, rest = _by_key(ctx, many, heap.get(statement.site, "t"))
        _change(ctx, verb, api, row | {_picked(statement.site)}, stored | rest)


def _by_key(ctx: CallCtx, given: Values, tables: Values) -> tuple[Values, Values]:
    """What tells which rows are written over, and what is written. Without a key: all of it."""
    interp, row, stored = ctx.interp, EMPTY, EMPTY
    held = given | interp.heap.iterate(frozenset(a for a in given if isinstance(a, ListV)))
    for atom in held:
        classes = [atom.cls] if isinstance(atom, Obj) else []
        classes += [a.qual for a in tables if isinstance(a, Cls)] if not classes else []
        keys = {key for qual in classes for key in interp.mapped.keys(interp.mro(qual))}
        if not keys or not isinstance(atom, Obj | DictV):
            row |= EMPTY if isinstance(atom, ListV) else frozenset({atom})
            continue
        start = "a:" if isinstance(atom, Obj) else "k:"
        for name, values in interp.heap.entries(atom.site).items():
            if name.startswith(start) and name[2:] not in keys:
                stored |= values
            else:
                row |= values
    return row, stored


def _known(ctx: CallCtx, given: Values, what: str) -> bool:
    """Whether the analysis knows anything about a value that goes to the database."""
    reason = "" if given else f"{what} is not known, so what it does is not checked"
    ctx.interp.open_point(ctx.frame, ctx.site, GIVEN, reason)
    return bool(given)


def _change(ctx: CallCtx, verb: str, api: str, row: Values, stored: Values) -> None:
    arguments = {"row": ctx.deep(row)}
    if stored:
        arguments["values"] = bind_to(ctx.deep(stored), STORED)
    ctx.effect("database-write", api, arguments, {"statement": verb})


def _insert(ctx: CallCtx, api: str, stored: Values) -> None:
    ctx.effect("database-write", api, {"parameters": stored}, {"statement": "INSERT"})


def _add(ctx: CallCtx, name: str) -> Values:
    given = ctx.arg(0, "instance") | ctx.arg(0, "instances") | ctx.arg(0, "objects")
    _known(ctx, given, "the object that is added here")
    objects = given | ctx.interp.heap.iterate(frozenset(a for a in given if isinstance(a, ListV)))
    new = frozenset(a for a in objects if isinstance(a, Obj) and not is_row(a))
    if new or any(isinstance(atom, Taint) for atom in objects):
        _insert(ctx, f"{API}.{name}", ctx.deep(new | (objects - given)))
    return EMPTY


def _delete(ctx: CallCtx) -> Values:
    given = ctx.arg(0, "instance")
    if _known(ctx, given, "the object that is deleted here"):
        _change(ctx, "DELETE", f"{API}.delete", _rows_of(ctx.interp, given), EMPTY)
    return EMPTY


def _rows_of(interp: Interpreter, values: Values) -> Values:
    """What picked these rows. For anything else, the value itself."""
    parts = [
        interp.heap.get(atom.site, "@row")
        if isinstance(atom, Obj) and is_row(atom)
        else frozenset({atom})
        for atom in values
    ]
    return union(*parts)


def set_on_row(ctx: CallCtx, row: Obj, names: Values, values: Values) -> None:
    """`reader.level = "gold"`, or `setattr(reader, name, value)`."""
    interp = ctx.interp
    fields = interp.mapped.fields(interp.mro(row.cls))
    written = constants(names)
    if written and not any(name in fields for name in written) and fields:
        # Kept on the object only.
        return
    chosen = interp.heap.get(row.site, "@row")
    if not written:
        # Which column is written over matters as much as which row.
        chosen |= names
    _change(ctx, "UPDATE", WRITTEN_BY, chosen, interp.deep(values))


def change_list(ctx: CallCtx, held: ListV, name: str) -> None:
    """`reader.loans.append(Loan(...))` adds a row, or gives one to another reader."""
    if name not in CHANGES_LIST or not held.site.tag.startswith(LIST_AT):
        return
    given = ctx.args.all()
    new = frozenset(a for a in given if isinstance(a, Obj) and not is_row(a))
    if new:
        _insert(ctx, WRITTEN_BY, ctx.deep(new))
    else:
        row = ctx.interp.heap.get(held.site, "@row") | _rows_of(ctx.interp, given)
        _change(ctx, "UPDATE", WRITTEN_BY, row, EMPTY)
