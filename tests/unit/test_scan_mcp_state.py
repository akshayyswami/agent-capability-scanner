"""What an MCP server sets up once, in `lifespan=`, and hands to its tools."""

from __future__ import annotations

from textwrap import dedent
from typing import Any

import pytest

from agent_capability_scanner.core.scan import scan

HEAD = """
import os, sqlite3, subprocess
from contextlib import asynccontextmanager
from dataclasses import dataclass
from mcp.server import MCPServer
from mcp.server.mcpserver import Context

class Patients:
    def __init__(self, path):
        self.db = sqlite3.connect(path)
    def letter(self, number):
        query = "SELECT diagnosis, phone FROM patients WHERE id = ?"
        return self.db.execute(query, (number,)).fetchone()
    def count(self):
        return self.db.execute("SELECT COUNT(*) FROM patients").fetchone()[0]

class Host:
    def run(self, command):
        return subprocess.run(command, shell=True)
    def restart(self):
        return subprocess.run(["systemctl", "restart", "web"])
"""


def scanned(code: str, **files: str) -> dict[str, Any]:
    others = {f"{name}.py": dedent(text) for name, text in files.items()}
    return scan({"app.py": HEAD + dedent(code)} | others)


def found(code: str, **files: str) -> set[str]:
    return {f["category"] for f in scanned(code, **files)["findings"]}


def open_points(code: str, **files: str) -> list[str]:
    return [entry["reason"] for entry in scanned(code, **files)["not_checked"]]


YIELDS_A_DICT = """
    @asynccontextmanager
    async def start(server):
        yield {"patients": Patients("p.db"), "host": Host()}
    mcp = MCPServer("x", lifespan=start)
    @mcp.tool()
    async def ask(text: str, ctx: Context) -> str:
        state = ctx.request_context.lifespan_context
        return BODY
"""
OLD_NAME = """
    from collections.abc import AsyncIterator
    from mcp.server.fastmcp import Context as Ctx, FastMCP
    class State:
        patients: Patients
        host: Host
    @asynccontextmanager
    async def start(server: FastMCP) -> AsyncIterator[State]:
        state = State()
        state.patients = Patients("p.db")
        state.host = Host()
        yield state
    mcp = FastMCP("x", lifespan=start)
    @mcp.tool()
    def ask(text: str) -> str:
        state = vars(mcp.get_context().request_context.lifespan_context)
        return BODY
"""
A_CLASS = """
    class Running:
        def __init__(self, server):
            self.host = Host()
        async def __aenter__(self):
            return {"patients": Patients("p.db"), "host": self.host}
        async def __aexit__(self, *error):
            pass
    mcp = MCPServer("x", lifespan=Running)
    def ask(text: str, ctx: Context[dict]) -> str:
        state = ctx.request_context.lifespan_context
        return BODY
    mcp.add_tool(ask)
"""


@pytest.mark.parametrize("shape", [YIELDS_A_DICT, OLD_NAME, A_CLASS])
@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ('str(state["patients"].letter(text))', {"pii-in-prompt"}),
        ('str(state["host"].run(text))', {"action"}),
        ('str(state["patients"].count())', set()),
        ('str(state["host"].restart())', set()),
    ],
)
def test_a_tool_uses_what_the_server_set_up(shape: str, body: str, expected: set[str]) -> None:
    code = shape.replace("BODY", body)
    assert found(code) == expected
    assert open_points(code) == []


TWO_SERVERS = """
    @asynccontextmanager
    async def for_staff(server):
        yield Patients("staff.db")
    @asynccontextmanager
    async def for_everyone(server):
        yield Public()
    class Public:
        def letter(self, number):
            return "Come in between 9 and 12"
    def state(ctx: Context):
        return ctx.request_context.lifespan_context
    staff = MCPServer("staff", lifespan=for_staff)
    everyone = MCPServer("everyone", lifespan=for_everyone)
    @everyone.tool()
    def hours(number: int, ctx: Context) -> str:
        return str(state(ctx).letter(number))
"""


def test_each_server_has_its_own() -> None:
    assert found(TWO_SERVERS) == set()
    more = """
    @staff.tool()
    def letter(number: int, ctx: Context) -> str:
        return str(state(ctx).letter(number))
"""
    result = scanned(TWO_SERVERS + more)
    assert [(f["category"], f["sink"]["function"]) for f in result["findings"]] == [
        ("pii-in-prompt", "letter")
    ]


def test_a_tool_behind_a_wrapper_still_gets_it() -> None:
    code = """
        import functools
        def timed(tool):
            @functools.wraps(tool)
            def run(*args, **kwargs):
                return tool(*args, **kwargs)
            return run
        @asynccontextmanager
        async def start(server):
            yield Patients("p.db")
        mcp = MCPServer("x", lifespan=start)
        @mcp.tool()
        @timed
        def letter(number: int, ctx: Context) -> str:
            return str(ctx.request_context.lifespan_context.letter(number))
    """
    assert found(code) == {"pii-in-prompt"}


READS_IT = """
    @mcp.tool()
    def letter(number: int, ctx: Context) -> str:
        return str(ctx.request_context.lifespan_context.letter(number))
"""


def test_a_lifespan_from_a_package_is_not_checked() -> None:
    code = """
    from clinic_tools import start
    mcp = MCPServer("x", lifespan=start)
"""
    reasons = open_points(code + READS_IT)
    assert len(reasons) == 1
    assert "lifespan" in reasons[0]


def test_a_lifespan_that_only_starts_something_is_no_open_point() -> None:
    code = """
    @asynccontextmanager
    async def start(server):
        print("ready")
        yield
    mcp = MCPServer("x", lifespan=start)
    @mcp.tool()
    def hours(day: str) -> str:
        return "9 to 12"
"""
    assert open_points(code) == []


def test_a_lifespan_from_a_module_that_is_read_later() -> None:
    code = """
    from z1 import start
    mcp = MCPServer("x", lifespan=start)
"""
    later = {
        "z1": "from z2 import start\n",
        "z2": """
            from contextlib import asynccontextmanager
            from app import Patients

            @asynccontextmanager
            async def start(server):
                yield Patients("p.db")
        """,
    }
    assert found(code + READS_IT, **later) == {"pii-in-prompt"}
    assert open_points(code + READS_IT, **later) == []
