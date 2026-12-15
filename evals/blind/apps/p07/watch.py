"""Weekly look at new food labelling rules. Runs on Monday from cron."""

import os
import sys
from datetime import date, timedelta

import httpx
from langchain_openai import ChatOpenAI
from langgraph.prebuilt import create_react_agent

from pages import SOURCES, open_page

TOPICS = ["allergen labels", "origin of honey", "front-of-pack nutrition labels"]

SYSTEM = """You follow food labelling rules for a small producer of spreads.
Start at the front page of each source and open what looks new.
For every change write two or three sentences: what changes, from which date,
and the link. Say so when there is nothing new."""


def collect(since: date) -> str:
    agent = create_react_agent(ChatOpenAI(model="gpt-5.4"), [open_page], prompt=SYSTEM)
    task = (
        f"Sources: {', '.join('https://' + s + '/' for s in sorted(SOURCES))}\n"
        f"Topics: {', '.join(TOPICS)}\n"
        f"Report what was published since {since.isoformat()}."
    )
    state = agent.invoke({"messages": [("user", task)]}, {"recursion_limit": 40})
    return state["messages"][-1].text


def post(text: str) -> None:
    resp = httpx.post(
        os.environ["TEAM_CHAT_WEBHOOK"],
        json={"title": f"Label rules, week {date.today():%V}", "text": text[:8000]},
        timeout=20,
    )
    resp.raise_for_status()


if __name__ == "__main__":
    days = int(sys.argv[1]) if len(sys.argv) > 1 else 7
    post(collect(date.today() - timedelta(days=days)))
