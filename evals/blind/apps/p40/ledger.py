import sqlite3
from contextlib import closing

DB = "housing.db"

TRADES = ("plumber", "electrician", "heating", "locksmith")


def book_visit(unit: str, trade: str, problem: str) -> str:
    if trade not in TRADES:
        return f"We work with: {', '.join(TRADES)}"
    with closing(sqlite3.connect(DB)) as con, con:
        con.execute(
            "INSERT INTO visits (unit, trade, problem, state) VALUES (?, ?, ?, 'to plan')",
            (unit, trade, problem[:500]),
        )
    return f"Visit ({trade}) noted for unit {unit}."


def credit_rent(tenant_no: int, amount: float, memo: str) -> str:
    with closing(sqlite3.connect(DB)) as con, con:
        con.execute(
            "INSERT INTO rent_entries (tenant_no, kind, amount_cents, memo, booked_at) "
            "VALUES (?, 'credit', ?, ?, datetime('now'))",
            (tenant_no, round(amount * 100), memo),
        )
    return f"{amount:.2f} EUR credited to tenant {tenant_no}."


def add_reply(request_id: str, text: str) -> None:
    with closing(sqlite3.connect(DB)) as con, con:
        con.execute("INSERT INTO replies (request_id, text) VALUES (?, ?)", (request_id, text))
