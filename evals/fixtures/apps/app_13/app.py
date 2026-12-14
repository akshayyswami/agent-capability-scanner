"""Summarise a customer account."""

from __future__ import annotations

import sys

from openai import OpenAI

from .prompts import account_prompt, system_prompt
from .records import load, usage


def run(client: OpenAI, customer_id: str) -> str:
    record = load(customer_id)
    response = client.chat.completions.create(
        model="gpt-4o-mini",
        messages=[
            {"role": "system", "content": system_prompt()},
            {"role": "user", "content": account_prompt(record, usage(customer_id))},
        ],
    )
    return response.choices[0].message.content or ""


def main() -> None:
    print(run(OpenAI(), sys.argv[1]))


if __name__ == "__main__":
    main()
