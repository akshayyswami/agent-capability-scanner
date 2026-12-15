import logging
import os

import requests

log = logging.getLogger("relnotes.forge")


class Forge:
    """The few calls we need from the code hosting API."""

    def __init__(self, project: str):
        self.base = os.environ.get("FORGE_API", "https://code.example.com/api/v1")
        self.project = project
        self.token = os.environ["FORGE_TOKEN"]

    def create_release(self, tag: str, title: str, body: str) -> str:
        url = f"{self.base}/repos/{self.project}/releases"
        headers = {
            "Authorization": f"token {self.token}",
            "Accept": "application/json",
        }
        payload = {"tag_name": tag, "name": title, "body": body, "draft": True}
        log.info("POST %s headers=%s bytes=%d", url, headers, len(body))
        resp = requests.post(url, json=payload, headers=headers, timeout=20)
        if resp.status_code >= 400:
            log.error("release for %s refused with status %s", tag, resp.status_code)
            resp.raise_for_status()
        return resp.json()["html_url"]
