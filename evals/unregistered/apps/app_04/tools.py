"""Summaries for the support assistant."""

from __future__ import annotations

from typing import Any


class Tool:
    name: str
    description: str
    input_schema: dict[str, Any]

    def execute(self, **kwargs: Any) -> str:
        raise NotImplementedError


class SummaryTool(Tool):
    name = "summary"
    description = "Shorten a text to its first sentences."
    input_schema = {
        "type": "object",
        "properties": {"text": {"type": "string"}, "count": {"type": "integer"}},
        "required": ["text"],
    }

    def execute(self, text: str, count: int = 2) -> str:
        sentences = text.split(". ")
        return ". ".join(sentences[:count])
