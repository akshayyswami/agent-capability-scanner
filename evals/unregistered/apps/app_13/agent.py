"""A notes assistant: it reads the inbox and keeps notes."""

from __future__ import annotations

import os
from pathlib import Path

from anthropic import Anthropic

SYSTEM = "You keep short notes for the user."

TOOLS = [
    {
        "name": "save_note",
        "description": "Save a note to a file.",
        "input_schema": {
            "type": "object",
            "properties": {"path": {"type": "string"}, "text": {"type": "string"}},
            "required": ["path", "text"],
        },
    }
]


def inbox() -> str:
    return Path(os.environ["INBOX_FILE"]).read_text()


def save_note(path: str, text: str) -> str:
    Path(path).write_text(text)
    return "saved"


def main() -> None:
    client = Anthropic()
    reply = client.messages.create(
        model="claude-sonnet-5-5",
        max_tokens=1024,
        system=SYSTEM,
        tools=TOOLS,
        messages=[{"role": "user", "content": inbox()}],
    )
    for block in reply.content:
        if block.type == "tool_use" and block.name == "save_note":
            print(save_note(**block.input))


if __name__ == "__main__":
    main()
