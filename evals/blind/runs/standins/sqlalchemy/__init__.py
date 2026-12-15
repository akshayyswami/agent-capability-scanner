"""Stands in for the part of SQLAlchemy that p39 uses, on top of sqlite3."""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any


@dataclass(frozen=True)
class ForeignKey:
    column: str


@dataclass(frozen=True)
class Engine:
    path: str


def create_engine(url: str) -> Engine:
    return Engine(url.removeprefix("sqlite:///"))


@dataclass(frozen=True)
class Select:
    model: type[Any]
    condition: str = "1"
    size: int = -1

    def where(self, condition: str) -> Select:
        return replace(self, condition=condition)

    def limit(self, size: int) -> Select:
        return replace(self, size=size)


def select(model: type[Any]) -> Select:
    return Select(model)
