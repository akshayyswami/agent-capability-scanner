"""Stands in for slack_bolt: hands the mentions in `incoming` to the app and keeps its answers."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

incoming: list[dict[str, str]] = []
said: list[dict[str, Any]] = []


class App:
    def __init__(self, token: str) -> None:
        self.listeners: dict[str, Callable[..., None]] = {}

    def event(self, name: str) -> Callable[[Callable[..., None]], Callable[..., None]]:
        def register(listener: Callable[..., None]) -> Callable[..., None]:
            self.listeners[name] = listener
            return listener

        return register

    def deliver(self) -> None:
        for event in incoming:
            self.listeners["app_mention"](event=event, say=lambda **answer: said.append(answer))
