import sqlite3
from contextlib import closing


class Workshop:
    """Repair tickets, part orders and callbacks. The counter screen reads name and phone from tickets, too."""

    def __init__(self, path: str):
        self.path = path

    def _open(self) -> sqlite3.Connection:
        con = sqlite3.connect(self.path, timeout=10)
        con.row_factory = sqlite3.Row
        return con

    def ticket(self, number: int) -> dict | None:
        with closing(self._open()) as con:
            row = con.execute(
                "SELECT number, bike, work, state, ready_on, price_cents FROM tickets WHERE number = ?",
                (number,),
            ).fetchone()
        return dict(row) if row else None

    def waiting_parts(self) -> list[dict]:
        with closing(self._open()) as con:
            rows = con.execute(
                "SELECT part, COUNT(*) AS tickets, MIN(expected_on) AS next_delivery "
                "FROM part_orders WHERE arrived_on IS NULL GROUP BY part ORDER BY tickets DESC"
            ).fetchall()
        return [dict(r) for r in rows]

    def note_callback(self, number: int) -> bool:
        """Puts the ticket on the list the counter works through in the afternoon."""
        with closing(self._open()) as con, con:
            added = con.execute(
                "INSERT INTO callbacks (ticket, asked_at) "
                "SELECT number, datetime('now') FROM tickets WHERE number = ? "
                "AND NOT EXISTS (SELECT 1 FROM callbacks WHERE ticket = ? AND done_at IS NULL)",
                (number, number),
            ).rowcount
        return added == 1
