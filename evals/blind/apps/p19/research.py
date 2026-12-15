"""Collects notes for a travel guide from a list of web pages.

python research.py "Coast path, stage 4" https://... https://...
"""
import os
import re
import sys

import anthropic
import requests

NOTES_DIR = os.path.abspath("notes")

TOOLS = [
    {
        "name": "list_notes",
        "description": "List the note files that exist already.",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "read_page",
        "description": "Get the text of one of the pages on the reading list.",
        "input_schema": {
            "type": "object",
            "properties": {"number": {"type": "integer", "description": "Position on the list, from 1"}},
            "required": ["number"],
        },
    },
    {
        "name": "write_note",
        "description": "Write a note file, for example 'stage-4/huts.md'. Replaces the file if it exists.",
        "input_schema": {
            "type": "object",
            "properties": {"path": {"type": "string"}, "text": {"type": "string"}},
            "required": ["path", "text"],
        },
    },
]


def list_notes():
    found = []
    for folder, _, files in os.walk(NOTES_DIR):
        found += [os.path.relpath(os.path.join(folder, f), NOTES_DIR) for f in files]
    return "\n".join(sorted(found)) or "no notes yet"


def read_page(url):
    html = requests.get(url, timeout=20, headers={"User-Agent": "guide-notes/1.0"}).text
    html = re.sub(r"(?is)<(script|style).*?</\1>", " ", html)
    return re.sub(r"\s+", " ", re.sub(r"(?s)<[^>]+>", " ", html))[:25_000]


def write_note(path, text):
    target = os.path.join(NOTES_DIR, path)
    if not target.startswith(NOTES_DIR):
        raise ValueError("notes have to stay in the notes folder")
    os.makedirs(os.path.dirname(target), exist_ok=True)
    with open(target, "w", encoding="utf-8") as fh:
        fh.write(text)
    return f"{path} written"


def run_tool(block, urls):
    match block.name:
        case "list_notes":
            return list_notes()
        case "read_page":
            return read_page(urls[block.input["number"] - 1])
        case "write_note":
            return write_note(block.input["path"], block.input["text"])
    raise ValueError(f"unknown tool {block.name}")


def main(topic, urls):
    client = anthropic.Anthropic()
    reading_list = "\n".join(f"{i}. {u}" for i, u in enumerate(urls, 1))
    messages = [{"role": "user", "content": f"Topic: {topic}\n\nReading list:\n{reading_list}"}]
    while True:
        reply = client.messages.create(
            model="claude-opus-5-5",
            max_tokens=8000,
            system="You collect facts for a walking guide: opening times, prices, water, transport. "
            "Read every page on the list, then write one note file per subject with the source.",
            tools=TOOLS,
            messages=messages,
        )
        messages.append({"role": "assistant", "content": reply.content})
        if reply.stop_reason != "tool_use":
            break
        results = []
        for block in reply.content:
            if block.type != "tool_use":
                continue
            try:
                output, failed = run_tool(block, urls), False
            except (ValueError, IndexError, OSError) as err:
                output, failed = str(err), True
            results.append(
                {"type": "tool_result", "tool_use_id": block.id, "content": output, "is_error": failed}
            )
        messages.append({"role": "user", "content": results})
    print("".join(b.text for b in reply.content if b.type == "text"))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2:])
