"""Changes to orders."""

from __future__ import annotations

import os
import sqlite3


def issue_refund(order_id: str, amount: float) -> str:
    if not order_id:
        return "not done: no order id"
    db = sqlite3.connect(os.environ["ORDERS_DB"])
    with db:
        db.execute("INSERT INTO refunds (order_id, amount) VALUES (?, ?)", (order_id, amount))
    db.close()
    return f"refunded {amount} on {order_id}"
