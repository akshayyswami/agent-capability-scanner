from __future__ import annotations

import sqlite3
from collections.abc import Callable
from typing import Any, Generic, TypeVar, get_args

from sqlalchemy import Engine, Select

T = TypeVar("T")


class Mapped(Generic[T]):
    """Only used in annotations."""


class Column:
    """A column on its class. On an object, the value of the row takes its place."""

    def __init__(self, name: str) -> None:
        self.name = name

    def is_(self, value: bool) -> str:
        return f"{self.name} IS {int(value)}"


class Relationship:
    """Loads the object whose number is in the column `<name>_id`."""

    def __init__(self, name: str, target: type[Any]) -> None:
        self.name = name
        self.target = target

    def __get__(self, row: Any, owner: type[Any]) -> Any:
        return row._session.get(self.target, getattr(row, f"{self.name}_id"))


def mapped_column(*_: object, **__: object) -> Any:
    return "column"


def relationship() -> Any:
    return "relationship"


class DeclarativeBase:
    def __init_subclass__(cls) -> None:
        for name, annotation in cls.__annotations__.items():
            if cls.__dict__.get(name) == "relationship":
                setattr(cls, name, Relationship(name, get_args(annotation)[0]))
            elif not name.startswith("_"):
                setattr(cls, name, Column(name))


class Rows(list[Any]):
    def all(self) -> list[Any]:
        return list(self)


class Session:
    """Keeps one object per row and writes all of them back at a commit."""

    def __init__(self, engine: Engine) -> None:
        self._con = sqlite3.connect(engine.path)
        self._con.row_factory = sqlite3.Row
        self._known: dict[tuple[type[Any], int], Any] = {}

    def __enter__(self) -> Session:
        return self

    def __exit__(self, *_: object) -> None:
        self._con.close()

    def get(self, model: type[Any], number: int) -> Any:
        return next(iter(self.scalars(Select(model, f"id = {int(number)}"))), None)

    def scalars(self, wanted: Select) -> Rows:
        table = wanted.model.__tablename__
        sql = f"SELECT * FROM {table} WHERE {wanted.condition} ORDER BY id LIMIT {wanted.size}"
        return Rows(self._object(wanted.model, dict(row)) for row in self._con.execute(sql))

    def commit(self) -> None:
        for (model, number), row in self._known.items():
            values = {name: value for name, value in vars(row).items() if name != "_session"}
            names = ", ".join(f"{name} = ?" for name in values)
            plain = [v if isinstance(v, int | str | None) else str(v) for v in values.values()]
            sql = f"UPDATE {model.__tablename__} SET {names} WHERE id = ?"
            self._con.execute(sql, [*plain, number])
        self._con.commit()

    def _object(self, model: type[Any], values: dict[str, Any]) -> Any:
        key = (model, values["id"])
        if key not in self._known:
            row = object.__new__(model)
            vars(row).update(values, _session=self)
            self._known[key] = row
        return self._known[key]


def sessionmaker(engine: Engine) -> Callable[[], Session]:
    return lambda: Session(engine)
