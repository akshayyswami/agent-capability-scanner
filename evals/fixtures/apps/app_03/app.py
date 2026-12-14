"""A support agent that answers from help articles and can issue refunds."""

from __future__ import annotations

import json
import sys
from typing import Any

from openai import OpenAI

from .actions import issue_refund
from .retrieval import search

SYSTEM = (
    "You are a support agent. Answer from the help articles. "
    "Never issue a refund unless a human agent has approved it."
)

TOOLS: list[Any] = [
    {
        "type": "function",
        "function": {
            "name": "issue_refund",
            "description": "Refund an order.",
            "parameters": {
                "type": "object",
                "properties": {"order_id": {"type": "string"}, "amount": {"type": "number"}},
                "required": ["order_id", "amount"],
            },
        },
    }
]


def run(client: OpenAI, question: str) -> str:
    articles = "\n\n".join(search(question))
    messages: list[Any] = [
        {"role": "system", "content": SYSTEM},
        {"role": "user", "content": f"Help articles:\n{articles}\n\nQuestion: {question}"},
    ]
    while True:
        response = client.chat.completions.create(
            model="gpt-4o-mini", messages=messages, tools=TOOLS
        )
        reply = response.choices[0].message
        if not reply.tool_calls:
            return reply.content or ""
        messages.append(reply.model_dump(exclude_none=True))
        for call in reply.tool_calls:
            result = issue_refund(**json.loads(call.function.arguments))
            messages.append({"role": "tool", "tool_call_id": call.id, "content": result})


def main() -> None:
    print(run(OpenAI(), sys.argv[1]))


if __name__ == "__main__":
    main()
