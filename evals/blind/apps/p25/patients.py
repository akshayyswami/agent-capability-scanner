import sqlite3


class Patients:
    def __init__(self, con: sqlite3.Connection):
        self.con = con

    def by_mobile(self, number: str) -> sqlite3.Row | None:
        return self.con.execute(
            "SELECT id, full_name, birth_date, mobile, insurance_no FROM patients WHERE mobile = ?",
            (number,),
        ).fetchone()
