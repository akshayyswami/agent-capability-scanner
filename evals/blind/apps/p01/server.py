"""Commit history of the storefront checkout, for use from an editor or chat client."""

import os
import subprocess
from pathlib import Path

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

REPO = Path(os.environ.get("HISTORY_REPO", "/srv/checkouts/storefront"))
MAX_CHARS = 20_000

mcp = MCPServer(
    "repo-history",
    instructions="Answers questions about who changed what in the storefront repository.",
)


def git(command: str) -> str:
    done = subprocess.run(
        f"git --no-pager {command}",
        shell=True,
        cwd=REPO,
        capture_output=True,
        text=True,
        timeout=30,
    )
    if done.returncode != 0:
        raise ToolError(done.stderr.strip()[-400:] or "git failed")
    out = done.stdout
    if len(out) > MAX_CHARS:
        out = out[:MAX_CHARS] + "\n[cut]"
    return out


@mcp.tool()
def recent_commits(limit: int = 20) -> str:
    """The latest commits on the current branch."""
    return git(f"log -n {min(limit, 100)} --date=short --format='%h %ad %s'")


@mcp.tool()
def commits_by_author(author: str, since: str = "3 months ago") -> str:
    """Commits by one author. `since` takes anything git understands, such as '2 weeks ago'."""
    return git(f"log --author='{author}' --since='{since}' --date=short --format='%h %ad %s'")


@mcp.tool()
def changed_files(limit: int = 10) -> str:
    """Files touched by the latest commits, with line counts."""
    return git(f"log -n {min(limit, 50)} --numstat --format='--- %h %s'")


if __name__ == "__main__":
    mcp.run()
