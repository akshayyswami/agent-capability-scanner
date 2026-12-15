"""Stands in for paho-mqtt: keeps what is published and hands over what `arrive` gets."""

from __future__ import annotations

from collections.abc import Callable
from enum import Enum
from types import SimpleNamespace
from typing import Any

published: list[tuple[str, str]] = []
clients: list[Client] = []


class CallbackAPIVersion(Enum):
    VERSION2 = 2


class Client:
    def __init__(self, version: CallbackAPIVersion, client_id: str) -> None:
        self.on_connect: Callable[..., None] = lambda *_: None
        self.on_message: Callable[..., None] = lambda *_: None
        self.topics: list[str] = []
        clients.append(self)

    def username_pw_set(self, user: str, password: str) -> None:
        pass

    def connect_async(self, host: str, port: int) -> None:
        pass

    def loop_start(self) -> None:
        self.on_connect(self, None, None, None, None)

    def subscribe(self, topic: str) -> None:
        self.topics.append(topic)

    def publish(self, topic: str, payload: str, qos: int, retain: bool) -> Any:
        published.append((topic, payload))
        return SimpleNamespace(wait_for_publish=lambda timeout: None)


def arrive(topic: str, payload: bytes) -> None:
    """Deliver a message to every client."""
    for client in clients:
        client.on_message(client, None, SimpleNamespace(topic=topic, payload=payload))
