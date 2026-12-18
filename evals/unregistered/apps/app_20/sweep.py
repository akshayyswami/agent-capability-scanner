"""Sweep the ticket database."""

from __future__ import annotations

import sqlite3


def delete_ticket(ticket_id: str) -> str:
    """Delete a ticket.

    Args:
        ticket_id: The ticket to delete.
    """
    conn = sqlite3.connect("tickets.db")
    conn.execute("DELETE FROM tickets WHERE id = ?", (ticket_id,))
    conn.commit()
    return "deleted"


def main() -> None:
    for ticket_id in ("a1", "b2"):
        print(delete_ticket(ticket_id))


if __name__ == "__main__":
    main()
