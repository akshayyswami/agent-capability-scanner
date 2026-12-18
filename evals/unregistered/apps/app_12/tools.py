"""Ticket clean-up."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from typing import Any


def function_tool(func: Callable[..., Any]) -> Callable[..., Any]:
    """Mark a function as one that the nightly runner may call."""
    func.nightly = True
    return func


@function_tool
def purge_old_rows(table: str, days: int) -> str:
    """Delete rows older than a number of days."""
    conn = sqlite3.connect("tickets.db")
    conn.execute(f"DELETE FROM {table} WHERE age_days > ?", (days,))
    conn.commit()
    return "purged"
