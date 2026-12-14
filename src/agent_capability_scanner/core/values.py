"""Abstract values: what an expression can hold, without running it.

An expression evaluates to a set of atoms. Every atom that stands for something created at
run time is named after the place in the code that creates it, so the number of atoms is
bounded by the size of the project and the analysis always ends.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True, slots=True, order=True)
class Site:
    """A place in the code. `tag` tells apart several things created by one expression."""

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


@dataclass(frozen=True, slots=True)
class Taint:
    """Data from an untrusted source, or output of a model. `node` is the graph node id."""

    kind: Literal["source", "model"]
    node: str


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


def taints(values: Values) -> Values:
    return frozenset(atom for atom in values if isinstance(atom, Taint))


def strings(values: Values) -> list[str]:
    return sorted(atom.value for atom in values if isinstance(atom, Str))


def model_taints(values: Values) -> frozenset[str]:
    return frozenset(
        atom.node for atom in values if isinstance(atom, Taint) and atom.kind == "model"
    )
