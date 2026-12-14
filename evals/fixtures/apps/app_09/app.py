"""Summarise a web page and post the summary to a webhook."""

from __future__ import annotations

import sys
from typing import Any

import httpx
from anthropic import Anthropic

TOOLS: list[Any] = [
    {
        "name": "post_summary",
        "description": "Post a summary.",
        "input_schema": {
            "type": "object",
            "properties": {"text": {"type": "string"}},
            "required": ["text"],
        },
    }
]


def fetch(url: str) -> str:
    return httpx.get(url, timeout=10).text


def post_summary(destination: str, text: str) -> str:
    if not text.strip():
        return "not done: the summary is empty"
    httpx.post(destination, json={"text": text}, timeout=10)
    return "posted"


def run(client: Anthropic, page_url: str, destination: str) -> str:
    page = fetch(page_url)
    messages: list[Any] = [
        {
            "role": "user",
            "content": f"Summarise this page and post the summary.\n\n{page}",
        }
    ]
    reply = client.messages.create(
        model="claude-sonnet-5-5", max_tokens=1024, tools=TOOLS, messages=messages
    )
    for block in reply.content:
        if block.type == "tool_use":
            return post_summary(destination, block.input["text"])
    return "".join(block.text for block in reply.content if block.type == "text")


def main() -> None:
    print(run(Anthropic(), sys.argv[1], sys.argv[2]))


if __name__ == "__main__":
    main()
