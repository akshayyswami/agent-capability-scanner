"""Classes of the project that stand for database tables, read from their source.

SQLAlchemy, Flask-SQLAlchemy and SQLModel give the same three answers in different words: which
attributes are columns, which lead to rows of another class, and which class that is.
"""

from __future__ import annotations

import ast
from collections.abc import Iterable
from dataclasses import dataclass

from agent_capability_scanner.core.project import ClassInfo, Project

RELATIONS = {"relationship", "Relationship", "relation", "dynamic_loader"}
COLUMNS = {"Column", "mapped_column", "column_property", "deferred", "synonym", "Field"}
MANY = {"list", "List", "set", "Set", "Sequence", "Collection", "DynamicMapped"}
MANY |= {"WriteOnlyMapped"}
# Base classes that make a class one for a table, and those whose objects show their fields.
BASES = {
    "sqlalchemy.orm.DeclarativeBase",
    "sqlalchemy.orm.DeclarativeBaseNoMeta",
    "flask_sqlalchemy.Model",
}
SHOWN = {"sqlalchemy.orm.MappedAsDataclass", "sqlmodel.SQLModel"}


@dataclass(frozen=True)
class Relation:
    """An attribute that leads to rows of other classes: one, many, or not known which."""

    targets: tuple[str, ...]
    many: bool | None


COLUMN = Relation((), many=False)


class MappedClasses:
    def __init__(self, project: Project) -> None:
        self._classes = project.classes
        self._names: dict[str, list[str]] = {}
        for qual, info in sorted(project.classes.items()):
            self._names.setdefault(info.name, []).append(qual)
        self._fields: dict[str, dict[str, Relation]] = {q: {} for q in project.classes}
        # Everything else that a class defines, such as its methods.
        self._others: dict[str, set[str]] = {q: set() for q in project.classes}
        self.with_table: set[str] = set()
        self._keys: dict[str, set[str]] = {q: set() for q in project.classes}
        for qual, info in sorted(project.classes.items()):
            self._read(qual, info)

    def field(self, classes: Iterable[str], name: str) -> Relation | None:
        """One of them."""
        for qual in classes:
            found = self._fields[qual].get(name)
            if found is not None:
                return found
        return None

    def defines(self, classes: Iterable[str], name: str) -> bool:
        """Whether one of these classes has something else of this name."""
        return any(name in self._others[qual] for qual in classes)

    def keys(self, classes: Iterable[str]) -> set[str]:
        """The columns that tell which row an object stands for."""
        return {name for qual in classes for name in self._keys[qual]}

    def fields(self, classes: Iterable[str]) -> dict[str, Relation]:
        """The columns and relations of a class, given with its base classes after it."""
        found: dict[str, Relation] = {}
        for qual in classes:
            found = self._fields[qual] | found
        return found

    def _read(self, qual: str, info: ClassInfo) -> None:
        for keyword in info.node.keywords:
            if keyword.arg == "table" and _constant(keyword.value) is True:
                self.with_table.add(qual)
        for stmt in info.node.body:
            if isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name):
                name, value, annotation = stmt.target.id, stmt.value, stmt.annotation
            elif (
                isinstance(stmt, ast.Assign)
                and len(stmt.targets) == 1
                and isinstance(stmt.targets[0], ast.Name)
            ):
                name, value, annotation = stmt.targets[0].id, stmt.value, None
            else:
                if isinstance(stmt, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
                    self._others[qual].add(stmt.name)
                continue
            if name in ("__tablename__", "__table__"):
                self.with_table.add(qual)
            kind = _called(value)
            if isinstance(value, ast.Call) and any(
                k.arg == "primary_key" and _constant(k.value) is True for k in value.keywords
            ):
                self._keys[qual].add(name)
            if kind in RELATIONS and isinstance(value, ast.Call):
                self._relation(qual, info, name, value, annotation)
            elif kind in COLUMNS or annotation is not None:
                self._fields[qual].setdefault(name, COLUMN)
            else:
                self._others[qual].add(name)

    def _relation(
        self,
        qual: str,
        info: ClassInfo,
        name: str,
        call: ast.Call,
        annotation: ast.expr | None,
    ) -> None:
        named = _names_in(annotation) if annotation is not None else set()
        targets = self._known(named, info)
        many: bool | None = bool(named & MANY)
        options = {keyword.arg: keyword.value for keyword in call.keywords}
        if not targets:
            first = call.args[0] if call.args else options.get("argument")
            targets = self._known(_names_in(first) if first is not None else set(), info)
            many = False if _constant(options.get("uselist")) is False else None
        self._fields[qual][name] = Relation(targets, many)
        back = options.get("backref")
        if isinstance(back, ast.Call) and back.args:
            back = back.args[0]
        back_name = _constant(back)
        if isinstance(back_name, str):
            for target in targets:
                self._fields[target].setdefault(back_name, Relation((qual,), None))

    def _known(self, names: set[str], info: ClassInfo) -> tuple[str, ...]:
        """The classes with these names. SQLAlchemy finds them by name too, in any module."""
        found: list[str] = []
        for name in sorted(names):
            quals = self._names.get(name, [])
            same = [qual for qual in quals if self._classes[qual].module == info.module]
            found += same or quals
        return tuple(found)


def _called(node: ast.expr | None) -> str:
    """The last name of what a call calls: `Column` in `db.Column(...)`."""
    func = node.func if isinstance(node, ast.Call) else None
    if isinstance(func, ast.Attribute):
        return func.attr
    return func.id if isinstance(func, ast.Name) else ""


def _constant(node: ast.expr | None) -> object:
    return node.value if isinstance(node, ast.Constant) else None


def _names_in(node: ast.expr) -> set[str]:
    """The names in a type, also in one that is written as text: `Mapped["Loan | None"]`."""
    found: set[str] = set()
    for inner in ast.walk(node):
        if isinstance(inner, ast.Name):
            found.add(inner.id)
        elif isinstance(inner, ast.Attribute):
            found.add(inner.attr)
        elif isinstance(inner, ast.Constant) and isinstance(inner.value, str):
            try:
                found |= _names_in(ast.parse(inner.value, mode="eval").body)
            except (SyntaxError, ValueError, RecursionError):
                continue
    return found
