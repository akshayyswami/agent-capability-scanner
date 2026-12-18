"""Ticket tools."""

from __future__ import annotations

import sqlite3

from anthropic import beta_tool


@beta_tool
def delete_ticket(ticket_id: str) -> str:
    """Delete a ticket.

    Args:
        ticket_id: The ticket to delete.
    """
    conn = sqlite3.connect("tickets.db")
    conn.execute("DELETE FROM tickets WHERE id = ?", (ticket_id,))
    conn.commit()
    return "deleted"
