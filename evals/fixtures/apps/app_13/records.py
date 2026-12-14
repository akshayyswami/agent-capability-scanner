"""Customer records and their usage."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import httpx

from .config import billing_key


def load(customer_id: str) -> dict[str, Any]:
    rows = json.loads(Path(os.environ["CUSTOMERS_FILE"]).read_text(encoding="utf-8"))
    record: dict[str, Any] = rows[customer_id]
    return record


def usage(customer_id: str) -> dict[str, Any]:
    response = httpx.get(
        f"https://billing.example.com/usage/{customer_id}",
        headers={"Authorization": f"Bearer {billing_key()}"},
        timeout=10,
    )
    result: dict[str, Any] = response.json()
    return result
