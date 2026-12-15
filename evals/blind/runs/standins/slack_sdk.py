"""Stands in for slack_sdk: sends the request of the one method that p18 uses."""

from __future__ import annotations

import requests


class WebClient:
    def __init__(self, token: str) -> None:
        self._headers = {"Authorization": f"Bearer {token}"}

    def chat_postMessage(self, **message: object) -> None:  # noqa: N802
        url = "https://slack.com/api/chat.postMessage"
        requests.post(url, json=message, headers=self._headers, timeout=10)
