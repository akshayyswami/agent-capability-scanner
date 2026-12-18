"""The base of the assistant's tools."""

from __future__ import annotations

from typing import Any


class Tool:
    name: str
    description: str
    input_schema: dict[str, Any]

    def execute(self, **kwargs: Any) -> str:
        raise NotImplementedError

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "input_schema": self.input_schema,
        }
