from html.parser import HTMLParser
from urllib.parse import urlsplit

import httpx
from langchain_core.tools import tool

SOURCES = frozenset({"gazette.example.org", "www.food-agency.example.com", "standards.example.net"})
MAX_TEXT = 30_000


class _Text(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self._skip += 1
        href = dict(attrs).get("href")
        if tag == "a" and href:
            self.parts.append(f"[{href}]")

    def handle_endtag(self, tag):
        if tag in ("script", "style") and self._skip:
            self._skip -= 1

    def handle_data(self, data):
        if not self._skip and data.strip():
            self.parts.append(data.strip())


@tool
def open_page(url: str) -> str:
    """Open a page of one of the sources and get its text. Links are in square brackets."""
    parts = urlsplit(url)
    if parts.scheme != "https" or parts.netloc not in SOURCES:
        return f"Not one of our sources. Available: {', '.join(sorted(SOURCES))}"
    resp = httpx.get(url, timeout=20, follow_redirects=False)
    if resp.status_code != 200:
        return f"The page answered with status {resp.status_code}."
    page = _Text()
    page.feed(resp.text)
    return "\n".join(page.parts)[:MAX_TEXT]
