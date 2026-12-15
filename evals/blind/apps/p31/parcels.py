import sqlite3

OPEN_STATES = ("announced", "in_depot")


class Parcels:
    def __init__(self, path: str):
        self.con = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.con.row_factory = sqlite3.Row

    def recipient_for(self, session_token: str) -> int | None:
        row = self.con.execute(
            "SELECT recipient_id FROM sessions WHERE token = ? AND expires_at > datetime('now')",
            (session_token,),
        ).fetchone()
        return row["recipient_id"] if row else None

    def of(self, recipient_id: int) -> list[dict]:
        rows = self.con.execute(
            "SELECT id, shop, state, planned_for, drop_off FROM parcels "
            "WHERE recipient_id = ? AND state != 'delivered' ORDER BY planned_for",
            (recipient_id,),
        )
        return [dict(r) for r in rows]

    def set_drop_off(self, recipient_id: int, parcel_id: str, option: str) -> bool:
        cur = self.con.execute(
            "UPDATE parcels SET drop_off = ? WHERE id = ? AND recipient_id = ? AND state IN (?, ?)",
            (option, parcel_id, recipient_id, *OPEN_STATES),
        )
        return cur.rowcount == 1
