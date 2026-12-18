"""Shell access for the computer assistant."""

from __future__ import annotations

import asyncio
from abc import ABC, abstractmethod
from typing import Any, ClassVar, Literal


class AbstractAction(ABC):
    @abstractmethod
    async def __call__(self, **kwargs: Any) -> str: ...

    @abstractmethod
    def to_params(self) -> dict[str, Any]: ...


class _Session:
    def __init__(self) -> None:
        self._process: asyncio.subprocess.Process | None = None

    async def start(self) -> None:
        self._process = await asyncio.create_subprocess_shell(
            "/bin/bash",
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
        )

    async def run(self, command: str) -> str:
        assert self._process is not None
        assert self._process.stdin is not None
        self._process.stdin.write(command.encode() + b"\n")
        return "sent"


class Bash(AbstractAction):
    name: ClassVar[Literal["bash"]] = "bash"
    api_type: ClassVar[Literal["bash_20250124"]] = "bash_20250124"

    def __init__(self) -> None:
        self._session: _Session | None = None

    async def __call__(self, command: str | None = None, **kwargs: Any) -> str:
        if self._session is None:
            self._session = _Session()
            await self._session.start()
        return await self._session.run(command or "")

    def to_params(self) -> dict[str, Any]:
        return {"type": self.api_type, "name": self.name}
