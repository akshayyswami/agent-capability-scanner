"""Ticket clean-up tools."""

from __future__ import annotations

import sqlite3

from agents import function_tool


@function_tool
def purge_old_rows(table: str, days: int) -> str:
    """Delete rows older than a number of days."""
    conn = sqlite3.connect("tickets.db")
    conn.execute(f"DELETE FROM {table} WHERE age_days > ?", (days,))
    conn.commit()
    return "purged"
