"""Stands in for feedparser: fetches an RSS feed and gives its items as dicts."""

from __future__ import annotations

from types import SimpleNamespace
from xml.etree import ElementTree

import requests

NAMES = {"title": "title", "description": "summary", "link": "link", "guid": "id"}


def parse(url: str) -> SimpleNamespace:
    root = ElementTree.fromstring(requests.get(url, timeout=10).text)
    items = [{NAMES[part.tag]: part.text or "" for part in item} for item in root.iter("item")]
    return SimpleNamespace(entries=items)
