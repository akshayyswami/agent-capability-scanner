"""A column of a query read by its place in the row: `row[1]`, `name, phone = row`."""

from __future__ import annotations

from textwrap import dedent
from typing import Any

import pytest

from agent_capability_scanner.core.scan import scan

SERVER = """
import logging
import sqlite3
from mcp.server import MCPServer
mcp = MCPServer("people")
db = sqlite3.connect("people.db")
log = logging.getLogger("people")

@mcp.tool()
def act(number: int) -> str:
"""
ONE = 'row = db.execute("SELECT id, phone FROM people WHERE id = ?", (number,)).fetchone()\n'
MANY = 'rows = db.execute("SELECT id, phone FROM people").fetchall()\n'
CURSOR = 'cur = db.cursor()\ncur.execute("SELECT id, phone FROM people")\n'
STAR = 'row = db.execute("SELECT *, phone FROM people WHERE id = ?", (number,)).fetchone()\n'


def tool(body: str) -> dict[str, Any]:
    return scan({"app.py": SERVER + "".join(f"    {line}\n" for line in dedent(body).splitlines())})


def leaks(result: dict[str, Any]) -> list[str]:
    return sorted({f["category"] for f in result["findings"]})


def reasons(result: dict[str, Any]) -> str:
    return " / ".join(n["reason"] for n in result["not_checked"])


@pytest.mark.parametrize(
    ("body", "category"),
    [
        (ONE + "return str(row[1])", "pii-in-prompt"),
        (ONE + 'return f"number {row[1]}"', "pii-in-prompt"),
        (ONE + 'log.info("got %s", row[1])\nreturn "ok"', "pii-in-log"),
        (ONE + "values = list(row)\nreturn str(values[1])", "pii-in-prompt"),
        (ONE + "a, b = row\nreturn str(b)", "pii-in-prompt"),
        (ONE + 'key, value = row\nlog.info("got %s", value)\nreturn "ok"', "pii-in-log"),
        (MANY + "return str(rows[0][1])", "pii-in-prompt"),
        (MANY + 'for row in rows:\n    log.info("got %s", row[1])\nreturn "ok"', "pii-in-log"),
        (MANY + 'return ", ".join(str(r[1]) for r in rows)', "pii-in-prompt"),
        (MANY + 'for a, b in rows:\n    log.info("got %s", b)\nreturn "ok"', "pii-in-log"),
        (MANY + "first, second = rows\nreturn str(second)", "pii-in-prompt"),
        (CURSOR + 'for r in cur:\n    log.info("got %s", r[1])\nreturn "ok"', "pii-in-log"),
        (CURSOR + "return str(cur.fetchone()[1])", "pii-in-prompt"),
        (
            'def one():\n    return db.execute("SELECT id, phone FROM people").fetchone()\n'
            "return str(one()[1])",
            "pii-in-prompt",
        ),
        (
            'row = db.execute("SELECT phone, id FROM people").fetchone()\nreturn str(row[0])',
            "pii-in-prompt",
        ),
        # One value is the first column.
        ('return str(db.execute("SELECT phone FROM people").scalar())', "pii-in-prompt"),
        ('return str(db.execute("SELECT phone, id FROM people").scalar_one())', "pii-in-prompt"),
        (
            'cur = db.cursor()\ncur.execute("SELECT phone FROM people")\n'
            "return str(cur.fetchval())",
            "pii-in-prompt",
        ),
    ],
)
def test_the_column_in_that_place_is_found(body: str, category: str) -> None:
    assert leaks(tool(body)) == [category]


@pytest.mark.parametrize(
    "body",
    [
        ONE + "return str(row[0])",
        ONE + "a, b = row\nreturn str(a)",
        ONE + "return str(len(row))",
        MANY + "return str(rows[0][0])",
        MANY + 'for a, b in rows:\n    log.info("got %s", a)\nreturn "ok"',
        CURSOR + 'for r in cur:\n    log.info("got %s", r[0])\nreturn "ok"',
        'row = db.execute("SELECT phone, id FROM people").fetchone()\nreturn str(row[1])',
        'return str(db.execute("SELECT id, phone FROM people").scalar())',
        'return str(db.execute("SELECT COUNT(phone) FROM people").scalar())',
    ],
)
def test_another_column_is_not_a_leak(body: str) -> None:
    result = tool(body)

    assert leaks(result) == []
    assert result["not_checked"] == []


@pytest.mark.parametrize(
    "body",
    [
        STAR + "return str(row[1])",
        STAR + "a, b = row\nreturn str(b)",
        ONE + "*_, last = row\nreturn str(last)",
        'return str(db.execute("SELECT *, phone FROM people").scalar())',
    ],
)
def test_a_place_that_the_query_does_not_show_is_not_checked(body: str) -> None:
    result = tool(body)

    assert leaks(result) == []
    assert "place in the row" in reasons(result)
