"""An MCP server for a helpdesk: read a ticket and check whether a host answers."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

from mcp.server import MCPServer

mcp = MCPServer("helpdesk")

HOSTS = {"router": "192.0.2.1", "printer": "192.0.2.10"}


@mcp.tool()
def read_ticket(ticket_id: str) -> str:
    """Return the text of a support ticket."""
    if not ticket_id.isalnum():
        return "unknown ticket"
    return (Path(os.environ["TICKET_DIR"]) / f"{ticket_id}.txt").read_text(encoding="utf-8")


@mcp.tool()
def ping_host(host: str) -> str:
    """Check whether a host answers."""
    address = HOSTS.get(host)
    if address is None:
        return "not done: unknown host name"
    done = subprocess.run(["ping", "-c", "1", address], capture_output=True, check=False)
    return "reachable" if done.returncode == 0 else "no answer"


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
