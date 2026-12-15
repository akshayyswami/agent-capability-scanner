"""Reads the press feeds every few minutes and drops each item in the channel of a desk."""

import json
import os
import time
from pathlib import Path

import feedparser
from openai import OpenAI
from slack_sdk import WebClient

from desks import CHANNELS, sort_item

FEEDS = [
    "https://police.example.org/press.rss",
    "https://townhall.example.org/news/feed",
    "https://theatre.example.com/feed.xml",
]
SEEN = Path("seen.json")


def escape(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


class Wire:
    def __init__(self):
        self.llm = OpenAI()
        self.slack = WebClient(token=os.environ["SLACK_BOT_TOKEN"])
        self.seen = set(json.loads(SEEN.read_text())) if SEEN.exists() else set()

    def new_entries(self):
        for url in FEEDS:
            for entry in feedparser.parse(url).entries[:30]:
                # the town hall feed has no ids
                key = entry.get("id") or entry.get("link")
                if key and key not in self.seen:
                    self.seen.add(key)
                    yield entry

    def tick(self):
        for entry in self.new_entries():
            sorting = sort_item(self.llm, entry.get("title", ""), entry.get("summary", "")[:4000])
            if sorting is None or sorting.desk not in CHANNELS:
                continue
            self.slack.chat_postMessage(
                channel=CHANNELS[sorting.desk],
                text=f"*{escape(entry.get('title', ''))}*\n{escape(sorting.why_it_matters)}\n{escape(entry.get('link', ''))}",
                unfurl_links=False,
            )
        SEEN.write_text(json.dumps(sorted(self.seen)))


if __name__ == "__main__":
    wire = Wire()
    while True:
        wire.tick()
        time.sleep(300)
