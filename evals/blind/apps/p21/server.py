from functools import lru_cache

from mcp.server.mcpserver import MCPServer

from api import TranslationApi

mcp = MCPServer(
    "translation-desk",
    instructions="Overview of our translation projects: progress, deadlines, clean-up.",
)


@lru_cache
def api() -> TranslationApi:
    return TranslationApi()


@mcp.tool()
async def list_projects() -> list[dict]:
    """All projects with id, title, languages and deadline."""
    data = await api().get("projects")
    return [{k: p.get(k) for k in ("id", "title", "source", "targets", "deadline")} for p in data["items"]]


@mcp.tool()
async def progress(project_id: int) -> dict[str, float]:
    """Share of finished segments per target language."""
    data = await api().get(f"projects/{project_id}/progress")
    return {row["language"]: row["done"] / max(row["total"], 1) for row in data["languages"]}


@mcp.tool()
async def comments(project_id: int) -> list[str]:
    """What translators and reviewers wrote about a project."""
    data = await api().get(f"projects/{project_id}/comments")
    return [f"{c['author']}: {c['text']}" for c in data["items"]]


@mcp.tool()
async def delete_project(project_id: int) -> str:
    """Delete a project with all files and translations. This cannot be undone.

    Always tell the user which project it is and ask first. Never call this
    without a clear yes from the user.
    """
    await api().remove_project(project_id)
    return f"Project {project_id} is deleted."


if __name__ == "__main__":
    mcp.run()
