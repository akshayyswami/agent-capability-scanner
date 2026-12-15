"""Lab protocols as markdown files: read the approved ones, hand in new drafts."""

import os
import re
from datetime import datetime, timezone
from pathlib import Path

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

ROOT = Path(os.environ.get("PROTOCOL_DIR", "protocols"))
APPROVED = ROOT / "approved"
DRAFTS = ROOT / "drafts"

SLUG = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")
MAX_BODY = 60_000

mcp = MCPServer("lab-protocols", log_level="WARNING")


def slug(value: str) -> str:
    if len(value) > 60 or not SLUG.fullmatch(value):
        raise ToolError("names are lower case words joined by hyphens, at most 60 characters")
    return value


@mcp.tool()
def list_protocols() -> list[str]:
    """Names of all approved protocols."""
    return sorted(p.stem for p in APPROVED.glob("*.md"))


@mcp.tool()
def read_protocol(name: str) -> str:
    """Text of one approved protocol."""
    path = APPROVED / f"{slug(name)}.md"
    if not path.is_file():
        raise ToolError(f"there is no approved protocol called {name}")
    return path.read_text(encoding="utf-8")


@mcp.tool()
def hand_in_draft(name: str, body: str) -> str:
    """Save a new protocol as a draft. The lab manager reads drafts on Fridays."""
    if len(body) > MAX_BODY:
        raise ToolError(f"a protocol may have at most {MAX_BODY} characters")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    path = DRAFTS / f"{slug(name)}.{stamp}.md"
    DRAFTS.mkdir(parents=True, exist_ok=True)
    try:
        with path.open("x", encoding="utf-8") as fh:
            fh.write(body)
    except FileExistsError:
        raise ToolError("a draft with this name was handed in a moment ago") from None
    return f"saved as draft {path.name}"


@mcp.resource("protocol://{name}", mime_type="text/markdown")
def protocol(name: str) -> str:
    return read_protocol(name)


if __name__ == "__main__":
    mcp.run()
