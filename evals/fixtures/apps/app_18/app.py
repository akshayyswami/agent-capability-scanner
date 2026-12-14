"""Summarise a web page and post the summary to a webhook."""

from __future__ import annotations

import sys
from typing import Any

import httpx
from anthropic import Anthropic

TOOLS: list[Any] = [
    {
        "name": "post_summary",
        "description": "Post a summary to a webhook.",
        "input_schema": {
            "type": "object",
            "properties": {"url": {"type": "string"}, "text": {"type": "string"}},
            "required": ["url", "text"],
        },
    }
]


def fetch(url: str) -> str:
    return httpx.get(url, timeout=10).text


def post_summary(url: str, text: str) -> str:
    if not url.startswith("http"):
        return "not done: that is not a web address"
    httpx.post(url, json={"text": text}, timeout=10)
    return "posted"


def run(client: Anthropic, page_url: str, destination: str) -> str:
    page = fetch(page_url)
    messages: list[Any] = [
        {
            "role": "user",
            "content": f"Summarise this page and post the summary to {destination}.\n\n{page}",
        }
    ]
    while True:
        reply = client.messages.create(
            model="claude-sonnet-5-5", max_tokens=1024, tools=TOOLS, messages=messages
        )
        uses = [block for block in reply.content if block.type == "tool_use"]
        if not uses:
            return "".join(block.text for block in reply.content if block.type == "text")
        results = [
            {"type": "tool_result", "tool_use_id": use.id, "content": post_summary(**use.input)}
            for use in uses
        ]
        messages.append({"role": "assistant", "content": reply.content})
        messages.append({"role": "user", "content": results})


def main() -> None:
    print(run(Anthropic(), sys.argv[1], sys.argv[2]))


if __name__ == "__main__":
    main()
