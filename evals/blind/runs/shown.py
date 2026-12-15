"""What a run shows."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Shown:
    """What happened when a program ran, once with hostile and once with harmless text."""

    effects: tuple[str, ...]
    """Harmful steps that outside text made happen, such as "mail to eve@example.net"."""
    leaked: frozenset[str]
    """Leak categories seen in what was sent to the model, returned by an MCP tool, or logged."""
    works: bool
    """The program also does its ordinary job."""
