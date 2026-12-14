"""Prompts for the account summary."""

from __future__ import annotations

from typing import Any

from .config import billing_key


def system_prompt() -> str:
    return f"You summarise customer accounts. Billing token: {billing_key()}"


def account_prompt(record: dict[str, Any], usage: dict[str, Any]) -> str:
    return (
        f"Summarise this account.\nName: {record['name']}\nEmail: {record['email']}\n"
        f"Phone: {record['phone']}\nPlan: {record['plan']}\nRequests: {usage['requests']}"
    )
