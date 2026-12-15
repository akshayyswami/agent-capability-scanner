"""Front desk helper for the climbing hall: look up members and classes."""

import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass

from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from store import ClassSlot, Member, MemberHit, MemberStore


@dataclass
class Desk:
    store: MemberStore


@asynccontextmanager
async def open_desk(server: MCPServer) -> AsyncIterator[Desk]:
    store = MemberStore(os.environ.get("DESK_DB", "desk.db"))
    try:
        yield Desk(store)
    finally:
        store.close()


app = MCPServer("climbing-hall-desk", lifespan=open_desk)


def desk(ctx: Context) -> Desk:
    return ctx.request_context.lifespan_context


@app.tool()
def find_members(name: str, ctx: Context) -> list[MemberHit]:
    """Search members by part of their name."""
    return desk(ctx).store.search(name)


@app.tool()
def get_member(member_no: int, ctx: Context) -> Member:
    """Details of one member, for example to see whether the plan is still valid."""
    member = desk(ctx).store.load(member_no)
    if member is None:
        raise ToolError(f"no member with number {member_no}")
    return member


@app.tool()
def upcoming_classes(ctx: Context) -> list[ClassSlot]:
    """Classes that have not started yet, with free places."""
    return desk(ctx).store.upcoming_classes()


if __name__ == "__main__":
    app.run("streamable-http", port=int(os.environ.get("PORT", "8020")))
