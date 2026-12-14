"""Write a short incident note from a database error."""

from __future__ import annotations

import logging
import sys
from typing import Any

from anthropic import Anthropic

from .config import database
from .redact import redact

log = logging.getLogger(__name__)


def describe(error: str) -> str:
    host, address = database()
    return f"Error while talking to {host} ({address}): {error}"


def run(client: Anthropic, error: str) -> str:
    content = f"Write a short incident note.\n{redact(describe(error), *database())}"
    messages: list[Any] = [{"role": "user", "content": content}]
    log.info("request to the model: %s", messages)
    reply = client.messages.create(model="claude-sonnet-5-5", max_tokens=512, messages=messages)
    return "".join(block.text for block in reply.content if block.type == "text")


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    print(run(Anthropic(), sys.argv[1]))


if __name__ == "__main__":
    main()
