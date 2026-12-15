from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

RowMaker = Callable[[Sequence[Any]], Any]


def tuple_row(names: list[str]) -> RowMaker:
    return tuple


def dict_row(names: list[str]) -> RowMaker:
    return lambda row: dict(zip(names, row, strict=True))


def class_row(cls: type) -> Callable[[list[str]], RowMaker]:
    return lambda names: lambda row: cls(**dict(zip(names, row, strict=True)))
