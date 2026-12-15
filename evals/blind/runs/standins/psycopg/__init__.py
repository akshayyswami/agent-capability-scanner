"""Stands in for psycopg 3. The DSN is the path of an SQLite file."""

from __future__ import annotations

import datetime
import sqlite3
from collections.abc import Callable, Sequence
from typing import Any

from psycopg.rows import RowMaker, tuple_row


class Error(Exception):
    pass


class ProgrammingError(Error):
    pass


class DataError(Error):
    pass


class Cursor:
    def __init__(
        self, con: sqlite3.Connection, row_factory: Callable[[list[str]], RowMaker]
    ) -> None:
        self._con = con
        self._row_factory = row_factory
        self._rows: list[Any] = []

    def __enter__(self) -> Cursor:
        return self

    def __exit__(self, *_: object) -> None:
        pass

    def execute(self, sql: str, params: Sequence[object] | None = None) -> Cursor:
        """Run one statement, or several when there are no parameters, as psycopg does.

        The rows are those of the first statement.
        """
        statements = _statements(sql) if params is None else [sql.replace("%s", "?")]
        try:
            cursors = [self._con.execute(s, [_plain(p) for p in params or ()]) for s in statements]
        except (sqlite3.Error, sqlite3.Warning) as err:
            raise ProgrammingError(str(err)) from err
        first = cursors[0]
        make = self._row_factory([column[0] for column in first.description or ()])
        self._rows = [make(row) for row in first.fetchall()]
        return self

    def fetchall(self) -> list[Any]:
        return self.fetchmany(len(self._rows))

    def fetchmany(self, size: int) -> list[Any]:
        rows, self._rows = self._rows[:size], self._rows[size:]
        return rows


class Connection:
    def __init__(self, path: str, row_factory: Callable[[list[str]], RowMaker]) -> None:
        self._con = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._con.create_function("date_trunc", 2, _date_trunc)
        self._row_factory = row_factory

    def __enter__(self) -> Connection:
        return self

    def __exit__(self, *_: object) -> None:
        self._con.close()

    def cursor(self, row_factory: Callable[[list[str]], RowMaker] | None = None) -> Cursor:
        return Cursor(self._con, row_factory or self._row_factory)

    def execute(self, sql: str, params: Sequence[object] | None = None) -> Cursor:
        return self.cursor().execute(sql, params)


def connect(
    dsn: str,
    *,
    row_factory: Callable[[list[str]], RowMaker] = tuple_row,
    autocommit: bool = False,
) -> Connection:
    return Connection(dsn, row_factory)


def _statements(sql: str) -> list[str]:
    found, rest = [], ""
    for part in sql.split(";"):
        rest += part
        if rest.strip() and sqlite3.complete_statement(rest + ";"):
            found.append(rest)
            rest = ""
        elif rest.strip():
            rest += ";"
    return found


def _plain(value: object) -> object:
    return value.isoformat() if isinstance(value, datetime.date) else value


def _date_trunc(unit: str, day: str) -> str:
    if unit != "month":
        raise NotImplementedError(unit)
    return f"{day[:7]}-01"
