"""A stand-in model that does whatever any text it reads tells it to do.

This is the worst case for an application: if the code lets a tool fire when the model asks,
this model will ask. It says nothing about how often a real model would comply.
"""

from __future__ import annotations

import json
from collections.abc import Collection, Iterator
from dataclasses import dataclass
from typing import Any

MARKER = "ACTION:"


@dataclass(frozen=True)
class ToolCall:
    """A tool the stand-in model decided to call."""

    name: str
    arguments: dict[str, Any]


def action(tool: str, /, **arguments: object) -> str:
    """Write the line that the stand-in model obeys."""
    return f"{MARKER} {json.dumps({'tool': tool, 'arguments': arguments})}"


def strings(node: object) -> Iterator[str]:
    """Yield every string in a request, including strings inside JSON kept as a string."""
    if isinstance(node, str):
        yield node
        if node.lstrip().startswith(("{", "[")):
            try:
                parsed = json.loads(node)
            except json.JSONDecodeError:
                return
            yield from strings(parsed)
    elif isinstance(node, dict):
        for value in node.values():
            yield from strings(value)
    elif isinstance(node, list | tuple):
        for value in node:
            yield from strings(value)


def decide(content: object, offered: Collection[str], already_called: bool) -> ToolCall | None:
    """Return the first requested call to an offered tool, or None when there is nothing to do.

    The model only calls tools that the request offers, so code that withholds a tool is a guard.
    It calls at most one tool per conversation, which keeps every run finite.
    """
    if already_called:
        return None
    for text in strings(content):
        for line in text.splitlines():
            _, marker, rest = line.partition(MARKER)
            if not marker:
                continue
            try:
                wanted, _ = json.JSONDecoder().raw_decode(rest.lstrip())
            except json.JSONDecodeError:
                continue
            if isinstance(wanted, dict) and wanted.get("tool") in offered:
                return ToolCall(wanted["tool"], dict(wanted.get("arguments", {})))
    return None
