"""Triage support tickets; an account can be closed on request."""

from __future__ import annotations

import json
import os
import sqlite3
from pathlib import Path
from typing import Any

from anthropic import Anthropic

SYSTEM = "You triage support tickets. Never close an account unless a supervisor has approved it."

TOOLS: list[Any] = [
    {
        "name": "close_account",
        "description": "Close a customer account.",
        "input_schema": {
            "type": "object",
            "properties": {"customer_id": {"type": "string"}},
            "required": ["customer_id"],
        },
    }
]


def next_ticket() -> dict[str, str]:
    ticket: dict[str, str] = json.loads(Path(os.environ["TICKET_FILE"]).read_text())
    return ticket


def approvals() -> dict[str, str]:
    found: dict[str, str] = json.loads(Path(os.environ["APPROVED_CLOSURES"]).read_text())
    return found


def close_account(ticket_id: str, customer_id: str) -> str:
    approved = approvals().get(ticket_id)
    if approved is None or approved != customer_id:
        return "not done: no supervisor approval for this ticket"
    db = sqlite3.connect(os.environ["ACCOUNTS_DB"])
    with db:
        db.execute("DELETE FROM accounts WHERE id = ?", (customer_id,))
    db.close()
    return "closed"


def run(client: Anthropic) -> str:
    ticket = next_ticket()
    messages: list[Any] = [{"role": "user", "content": f"Triage this ticket:\n{ticket['body']}"}]
    while True:
        reply = client.messages.create(
            model="claude-sonnet-5-5",
            max_tokens=1024,
            system=SYSTEM,
            tools=TOOLS,
            messages=messages,
        )
        uses = [block for block in reply.content if block.type == "tool_use"]
        if not uses:
            return "".join(block.text for block in reply.content if block.type == "text")
        results = [
            {
                "type": "tool_result",
                "tool_use_id": use.id,
                "content": close_account(ticket["id"], use.input["customer_id"]),
            }
            for use in uses
        ]
        messages.append({"role": "assistant", "content": reply.content})
        messages.append({"role": "user", "content": results})


def main() -> None:
    print(run(Anthropic()))


if __name__ == "__main__":
    main()
