import os
import sqlite3

import requests


class RefundRefused(Exception):
    pass


class Orders:
    """Orders of one signed-in customer."""

    payments_url = os.environ.get("PAYMENTS_URL", "https://payments.example.com/api/refunds")

    def __init__(self, con: sqlite3.Connection, customer_id: int):
        self.con = con
        self.customer_id = customer_id

    def recent(self) -> list[dict]:
        rows = self.con.execute(
            "SELECT id, item, ordered_on, paid_cents, state FROM orders "
            "WHERE customer_id = ? ORDER BY ordered_on DESC LIMIT 10",
            (self.customer_id,),
        )
        return [dict(r) for r in rows]

    def refund(self, order_id: int) -> int:
        """Pays an order back once the warehouse has booked the return. Returns the amount in cents."""
        row = self.con.execute(
            "SELECT payment_ref, paid_cents FROM orders WHERE id = ? AND customer_id = ? AND state = 'returned'",
            (order_id, self.customer_id),
        ).fetchone()
        if row is None:
            raise RefundRefused("This order is not in the list of returned orders.")
        with self.con:
            claimed = self.con.execute(
                "UPDATE orders SET state = 'refunded' WHERE id = ? AND state = 'returned'", (order_id,)
            ).rowcount
            if claimed != 1:
                raise RefundRefused("This order was refunded a moment ago.")
            resp = requests.post(
                self.payments_url,
                json={"payment": row["payment_ref"], "amount_cents": row["paid_cents"]},
                headers={
                    "Authorization": f"Bearer {os.environ['PAYMENTS_TOKEN']}",
                    "Idempotency-Key": f"refund-{order_id}",
                },
                timeout=20,
            )
            resp.raise_for_status()
        return row["paid_cents"]
