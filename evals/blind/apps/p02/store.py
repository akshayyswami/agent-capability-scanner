import sqlite3
from datetime import date

from pydantic import BaseModel


class MemberHit(BaseModel):
    member_no: int
    name: str


class Member(BaseModel):
    member_no: int
    name: str
    email: str
    mobile: str
    birth_date: date
    plan: str
    valid_until: date


class ClassSlot(BaseModel):
    title: str
    starts_at: str
    places_left: int


class MemberStore:
    def __init__(self, path: str):
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row

    def search(self, name: str) -> list[MemberHit]:
        rows = self.db.execute(
            "SELECT member_no, name FROM members WHERE name LIKE ? ORDER BY name LIMIT 15",
            (f"%{name}%",),
        )
        return [MemberHit(**dict(row)) for row in rows]

    def load(self, member_no: int) -> Member | None:
        row = self.db.execute("SELECT * FROM members WHERE member_no = ?", (member_no,)).fetchone()
        return Member(**dict(row)) if row else None

    def upcoming_classes(self) -> list[ClassSlot]:
        rows = self.db.execute(
            "SELECT title, starts_at, capacity - booked AS places_left FROM classes "
            "WHERE starts_at > datetime('now') ORDER BY starts_at LIMIT 30"
        )
        return [ClassSlot(**dict(row)) for row in rows]

    def close(self) -> None:
        self.db.close()
