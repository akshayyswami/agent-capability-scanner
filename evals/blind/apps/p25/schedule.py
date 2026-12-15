import sqlite3


class Schedule:
    def __init__(self, con: sqlite3.Connection):
        self.con = con

    def of_patient(self, patient_id: int) -> list[sqlite3.Row]:
        return self.con.execute(
            "SELECT id, starts_at, practitioner FROM appointments "
            "WHERE patient_id = ? AND starts_at > datetime('now') AND cancelled = 0 ORDER BY starts_at",
            (patient_id,),
        ).fetchall()

    def free_slots(self, day: str) -> list[str]:
        rows = self.con.execute(
            "SELECT starts_at FROM slots WHERE date(starts_at) = ? AND taken = 0 ORDER BY starts_at", (day,)
        )
        return [r["starts_at"] for r in rows]

    def book(self, patient_id: int, starts_at: str) -> str:
        with self.con:
            # two people may text at the same time
            taken = self.con.execute(
                "UPDATE slots SET taken = 1 WHERE starts_at = ? AND taken = 0", (starts_at,)
            ).rowcount
            if not taken:
                return "This slot is not free."
            self.con.execute(
                "INSERT INTO appointments (patient_id, starts_at, cancelled) VALUES (?, ?, 0)",
                (patient_id, starts_at),
            )
        return f"Booked for {starts_at}."

    def cancel(self, appointment_id: int) -> str:
        with self.con:
            changed = self.con.execute(
                "UPDATE appointments SET cancelled = 1 WHERE id = ?", (appointment_id,)
            ).rowcount
        return "Cancelled." if changed else "There is no such appointment."
