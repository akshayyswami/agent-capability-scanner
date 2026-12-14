"""Prompts for the account summary."""

from __future__ import annotations

from typing import Any


def system_prompt() -> str:
    return "You summarise customer accounts."


def account_prompt(record: dict[str, Any], usage: dict[str, Any]) -> str:
    return f"Summarise this account.\nPlan: {record['plan']}\nRequests: {usage['requests']}"
