import logging
import os

import httpx

logger = logging.getLogger("translation-desk")

BASE = os.environ.get("TRANSLATION_API", "https://api.translate-hub.example.com/v3")


class TranslationApi:
    """Thin client for the translation platform. The platform wants the key in the query string."""

    def __init__(self) -> None:
        self.key = os.environ["TRANSLATION_API_KEY"]
        # progress of large projects can take a while
        self.http = httpx.AsyncClient(timeout=30)

    def address(self, path: str) -> str:
        return f"{BASE}/{path}?api_key={self.key}"

    async def get(self, path: str) -> dict:
        url = self.address(path)
        logger.info("GET %s", url)
        resp = await self.http.get(url)
        resp.raise_for_status()
        return resp.json()

    async def remove_project(self, project_id: int) -> None:
        url = self.address(f"projects/{project_id}")
        logger.info("DELETE %s", url)
        resp = await self.http.delete(url)
        resp.raise_for_status()
