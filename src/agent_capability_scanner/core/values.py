"""Abstract values: what an expression can hold, without running it.

An expression evaluates to a set of atoms. Every atom that stands for something created at
run time is named after the place in the code that creates it, so the number of atoms is
bounded by the size of the project and the analysis always ends.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Literal, NamedTuple


class Site(NamedTuple):
    """A place in the code. `tag` tells apart several things created by one expression.

    A tuple, because nearly every step of the analysis looks something up by its site.
    """

    file: str
    line: int
    col: int
    tag: str = ""

    def node_id(self, prefix: str) -> str:
        return f"{prefix}:{self.file}:{self.line}:{self.col}"


@dataclass(frozen=True, slots=True)
class Ext:
    """A name from outside the project: a module, class, function or constant."""

    path: str


@dataclass(frozen=True, slots=True)
class Inst:
    """An object made by code outside the project. `member` is an attribute path on it."""

    kind: str
    site: Site
    member: str = ""


@dataclass(frozen=True, slots=True)
class Func:
    """A function or method of the project, bound to `self_atom` when it is a method.

    `scope` is the context of the enclosing function call that defined it, so a closure
    reads the variables of that call and not those of every call.
    """

    qual: str
    self_atom: Atom | None = None
    scope: tuple[str, Site | None, str] | None = None


@dataclass(frozen=True, slots=True)
class Cls:
    """A class of the project."""

    qual: str


@dataclass(frozen=True, slots=True)
class Obj:
    """An instance of a project class."""

    cls: str
    site: Site


@dataclass(frozen=True, slots=True)
class DictV:
    """A dict. Its entries live in the heap under the same site."""

    site: Site


@dataclass(frozen=True, slots=True)
class ListV:
    """A list, tuple or set. Its elements live in the heap under the same site."""

    site: Site


@dataclass(frozen=True, slots=True)
class Str:
    """A string written in the code."""

    value: str


@dataclass(frozen=True, slots=True)
class Mod:
    """A module of the project."""

    name: str


@dataclass(frozen=True, slots=True)
class Meth:
    """A method of a dict, list or string, such as `messages.append`."""

    receiver: Atom
    name: str


# Values that must not reach a prompt or a log, by category.
LEAK_KINDS = frozenset({"secret", "pii", "hostname", "ip"})
# Start of the node id of a mark on text written in the code (a key, a rule in a prompt).
WRITTEN = "text:"


@dataclass(frozen=True, slots=True)
class Taint:
    """A mark that travels with data.

    - `source`: read from outside the code. `model`: written by a model. `node` is the graph
      node id.
    - `secret`, `pii`, `hostname`, `ip`: a value that should stay out of prompts and logs.
    - `rule`: text that restricts what a model may do, such as "never send mail".
    - `outside`: returned by a package the catalog does not describe.
    - `record`: all of a request or a file that was read as one record. Taking a field out of
      it drops the mark. `RecordEvent` has the fields that the code reads from it.

    For model output, `part` says which field or argument the value came from: `.name` is an
    attribute, `[name]` a key, and a bare `name` a parameter of a tool. `bound` says what the
    code has fixed about it: the `host` of a URL, or the `folder` a file name stays in. On a
    leak value it says that the value is one column of a `row`, or of each of some `rows`,
    and `part` is then its place in the row, such as `[1]`, when the query shows it.
    """

    kind: Literal["source", "model", "secret", "pii", "hostname", "ip", "rule", "outside", "record"]
    node: str
    part: str = ""
    bound: str = ""


Atom = Ext | Inst | Func | Cls | Obj | DictV | ListV | Str | Mod | Meth | Taint
Values = frozenset[Atom]
EMPTY: Values = frozenset()

# Heap keys. Dict entries are "k:<key>", entries under a key not known in advance are
# "*", and the keys themselves are "@keys". List elements are "[]", with "i:<n>" for a
# known position. Attributes of a project object are "a:<name>". What an outside object
# holds, as taints, is "~".
ANY_KEY = "*"
KEYS = "@keys"
ELEMENTS = "[]"
CONTENTS = "~"

# Outside objects that a loop goes through: a loop gives what they hold, not the object itself.
RESULT = "sqlalchemy.result"
QUERY = "sqlalchemy.query"
LOOPED = frozenset({RESULT, QUERY})
# How the tag of a place starts when a row of a database is there: one that is an object of a
# project class, and one that is a list of columns.
ROW_AT = "row|"
CELLS_AT = "cells|"


def union(*parts: Values) -> Values:
    """Join sets. When only one of them holds anything, that set itself is the answer."""
    held = [part for part in parts if part]
    if len(held) < 2:
        return held[0] if held else EMPTY
    return held[0].union(*held[1:])


class Sorted:
    """The values of one set by type, for the types the analysis goes through one by one.

    A set never changes, so this is worked out once for each set. See `Heap.sorted`.
    """

    __slots__ = (
        "cells",
        "columns",
        "dicts",
        "insts",
        "items",
        "lists",
        "named",
        "objects",
        "rows",
        "sites",
        "taints",
        "texts",
    )

    def __init__(self, values: Values) -> None:
        taints: list[Taint] = []
        texts: list[Str] = []
        lists: list[ListV] = []
        dicts: list[DictV] = []
        insts: list[Inst] = []
        named: list[Ext | Cls | Mod] = []
        objects: dict[str, list[Obj]] = {}
        for atom in values:
            if isinstance(atom, Taint):
                taints.append(atom)
            elif isinstance(atom, Str):
                texts.append(atom)
            elif isinstance(atom, ListV):
                lists.append(atom)
            elif isinstance(atom, DictV):
                dicts.append(atom)
            elif isinstance(atom, Inst):
                insts.append(atom)
            elif isinstance(atom, Obj):
                objects.setdefault(atom.cls, []).append(atom)
            elif isinstance(atom, Ext | Cls | Mod):
                named.append(atom)
        self.taints: frozenset[Taint] = frozenset(taints)
        self.texts = tuple(texts)
        self.lists = tuple(lists)
        self.dicts = tuple(dicts)
        self.insts: frozenset[Inst] = frozenset(insts)
        # Those that stand for their own elements too.
        self.items: Values = frozenset(atom for atom in insts if atom.kind not in LOOPED)
        self.named = tuple(named)
        # Objects of the project, by class.
        self.objects = objects
        # Rows of a database: as a list of columns, and as an object of a class.
        self.cells = tuple(atom for atom in lists if atom.site.tag.startswith(CELLS_AT))
        self.rows = tuple(
            atom for same in objects.values() for atom in same if atom.site.tag.startswith(ROW_AT)
        )
        # Where the heap keeps what these values hold.
        held: list[ListV | DictV | Inst | Obj] = [*lists, *dicts, *insts]
        for same in objects.values():
            held += same
        self.sites = frozenset(atom.site for atom in held)
        self.columns = any(is_column(mark) for mark in taints)


def taints(values: Values) -> Values:
    return frozenset(atom for atom in values if isinstance(atom, Taint))


def strings(values: Values) -> list[str]:
    return sorted(atom.value for atom in values if isinstance(atom, Str))


def unmarked(values: Values) -> Values:
    """Drop the marks that text written in the code carries next to its own value."""
    return frozenset(a for a in values if not (isinstance(a, Taint) and a.node.startswith(WRITTEN)))


def constants(values: Values) -> list[str]:
    """The strings the value can be, or nothing when it can also be something else.

    Marks on text written in the code do not count as something else.
    """
    plain = unmarked(values)
    names = [atom.value for atom in plain if isinstance(atom, Str)]
    return sorted(names) if names and len(names) == len(plain) else []


def leaks(values: Values) -> Values:
    return frozenset(a for a in values if isinstance(a, Taint) and a.kind in LEAK_KINDS)


def without_leaks(values: Values) -> Values:
    marks = {a for a in values if isinstance(a, Taint) and (a.kind in LEAK_KINDS or is_record(a))}
    return values - marks if marks else values


def is_record(atom: Atom) -> bool:
    return isinstance(atom, Taint) and atom.kind == "record"


def without_records(values: Values) -> Values:
    marks = {a for a in values if isinstance(a, Taint) and a.kind == "record"}
    return values - marks if marks else values


def model_taints(values: Values) -> frozenset[str]:
    return frozenset(
        atom.node for atom in values if isinstance(atom, Taint) and atom.kind == "model"
    )


# What a mark on a column of a query is attached to, until one field is taken out.
ROW = "row"
ROWS = "rows"
# The same for a value that an UPDATE stores in a column, not one it looks a row up by.
STORED = "stored"


def is_column(atom: Atom) -> bool:
    return isinstance(atom, Taint) and atom.bound in (ROW, ROWS)


def one_row(values: Values) -> Values:
    """Some rows become one of them: `rows[0]`, or `for row in rows`.

    Going through a record gives the names of its fields, or the records in it.
    """
    return frozenset(
        replace(a, bound=ROW) if isinstance(a, Taint) and a.bound == ROWS else a
        for a in values
        if not is_record(a)
    )


def at_place(values: Values, index: int) -> tuple[Values, bool]:
    """Which marks on the columns of a row belong to the field in place `index`.

    Those are plain values from then on. The flag is True when a marked column has a place
    that is not known, so the field asked for may or may not be that column.
    """
    found: set[Atom] = set()
    unknown = False
    for atom in values:
        if not isinstance(atom, Taint) or not is_column(atom) or is_record(atom):
            continue
        if not atom.part:
            unknown = True
        elif atom.part == f"[{index}]":
            found.add(replace(atom, part="", bound=""))
    return frozenset(found), unknown


def without_columns(values: Values) -> Values:
    """One field of a row. Its own name says what it holds, not the other columns."""
    return frozenset(a for a in values if not is_column(a))


def bind_to(values: Values, bound: str) -> Values:
    """Mark what the code does with what a model wrote: fixes its `host` or its `folder`."""
    return frozenset(
        replace(a, bound=bound) if isinstance(a, Taint) and a.kind == "model" else a for a in values
    )
