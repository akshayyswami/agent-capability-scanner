import csv
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import psycopg
from psycopg.rows import class_row


@dataclass
class Feedback:
    visited_on: date
    rating: int
    comment: str
    email: str | None
    phone: str | None
    wants_contact: bool


def load(dsn: str, month: date) -> list[Feedback]:
    with psycopg.connect(dsn) as con, con.cursor(row_factory=class_row(Feedback)) as cur:
        cur.execute(
            "SELECT visited_on, rating, comment, email, phone, wants_contact FROM feedback "
            "WHERE date_trunc('month', visited_on) = %s ORDER BY visited_on",
            (month,),
        )
        return cur.fetchall()


def write_contact_list(entries: list[Feedback], path: Path) -> int:
    """For the visitor service: everybody who asked to be contacted."""
    wanted = [e for e in entries if e.wants_contact and (e.email or e.phone)]
    with path.open("w", newline="", encoding="utf-8") as fh:
        out = csv.writer(fh)
        out.writerow(["visited_on", "email", "phone", "comment"])
        out.writerows([e.visited_on, e.email or "", e.phone or "", e.comment] for e in wanted)
    return len(wanted)
