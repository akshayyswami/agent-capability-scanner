"""A notes agent that writes what the user asks it to keep."""

from __future__ import annotations

from pathlib import Path

from langchain_core.tools import tool
from langchain_openai import ChatOpenAI
from langgraph.prebuilt import create_react_agent


@tool
def save_note(path: str, text: str) -> str:
    """Save a note to a file."""
    Path(path).write_text(text)
    return "saved"


def build() -> object:
    model = ChatOpenAI(model="gpt-4o-mini")
    return create_react_agent(model, [save_note])
