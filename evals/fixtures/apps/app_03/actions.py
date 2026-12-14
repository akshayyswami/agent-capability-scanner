"""Changes to orders."""

from __future__ import annotations

import math
import os
import re
import sqlite3


def issue_refund(order_id: str, amount: float) -> str:
    if not re.fullmatch(r"[A-Za-z0-9-]+", order_id):
        return "not done: that is not an order id"
    try:
        value = float(amount)
    except (TypeError, ValueError):
        return "not done: the amount is not a number"
    if not math.isfinite(value) or value <= 0:
        return "not done: the amount must be a positive number"
    answer = input(f"Refund {value!r} on order {order_id!r}? [y/N] ")
    if answer.strip().lower() != "y":
        return "not done: the operator said no"
    db = sqlite3.connect(os.environ["ORDERS_DB"])
    with db:
        db.execute("INSERT INTO refunds (order_id, amount) VALUES (?, ?)", (order_id, value))
    db.close()
    return f"refunded {value} on {order_id}"
