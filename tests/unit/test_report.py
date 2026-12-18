"""The Markdown report: what it shows, and what text from the scanned code cannot do to it."""

from __future__ import annotations

import random
import re
from pathlib import Path
from typing import Any

import pytest
from markdown_it import MarkdownIt

from agent_capability_scanner.adapters.files import read_project
from agent_capability_scanner.core.report import markdown
from agent_capability_scanner.core.review import Review
from agent_capability_scanner.core.scan import scan

APPS = sorted((Path(__file__).parents[2] / "evals" / "fixtures" / "apps").iterdir())

SERVER = """
import logging
import os
import subprocess
from mcp.server import MCPServer
mcp = MCPServer("shell")
log = logging.getLogger(__name__)

@mcp.tool()
def run(command: str) -> str:
    return subprocess.run(command, shell=True, capture_output=True, text=True).stdout

@mcp.tool()
def ping(host: str) -> str:
    if host not in {"a.example.com", "b.example.com"}:
        return "no"
    return subprocess.run(["ping", "-c", "1", host], capture_output=True, text=True).stdout

def start():
    log.info("key is %s", os.environ["API_KEY"])
"""


def result(code: str = SERVER) -> dict[str, Any]:
    return scan({"app.py": code})


def report(data: dict[str, Any], reviews: dict[str, Review] | None = None) -> str:
    return markdown(data, "0.1.0", "demo", reviews or {})


def mermaid(text: str) -> list[str]:
    block = re.search(r"```mermaid\n(.*?)```", text, re.DOTALL)
    assert block is not None
    return [line.strip() for line in block[1].splitlines()]


def test_every_finding_is_listed_with_its_steps() -> None:
    data = result()

    text = report(data)

    assert len(data["findings"]) == 2
    for finding in data["findings"]:
        assert finding["id"] in text
        for step in finding["path"]:
            assert f"app.py:{step['line']}" in text
    assert "| 2 | 1 | 0 |" in text


def test_without_a_review_every_finding_says_so() -> None:
    text = report(result())

    assert "No finding has been reviewed." in text
    assert text.count("not reviewed") == 2


def test_a_finding_that_was_not_confirmed_stays_in_the_report() -> None:
    data = result()
    first = data["findings"][0]["id"]

    text = report(data, {first: Review("not_confirmed", reason="only tests call it")})

    assert first in text
    assert "not confirmed: only tests call it" in text
    assert "1 of 2 findings reviewed, 1 not confirmed." in text


def test_a_reproduction_is_credited_to_the_reviewer() -> None:
    data = result()
    first = data["findings"][0]["id"]

    text = report(data, {first: Review("reproduced", script="r.py", output="r.txt")})

    assert "the reviewer ran `r.py` (output in `r.txt`)" in text


def test_the_graph_shows_each_step_and_the_class_of_the_path() -> None:
    lines = mermaid(report(result()))

    assert lines[0] == "flowchart LR"
    nodes = "\n".join(lines)
    for label in ('"run"', '"ping"', '"model"', "shell"):
        assert label.strip('"') in nodes
    assert any("==>|unguarded|" in line for line in lines)
    assert any("-.->|limited by code|" in line for line in lines)


def test_limits_and_leaks_are_listed() -> None:
    text = report(result())

    assert "## Limited by code" in text
    assert "a.example.com" not in text.split("## Limited by code")[0]
    assert "## Leaks" in text
    assert "API_KEY" in text


def test_places_not_checked_are_grouped_by_reason() -> None:
    data = result()
    data["not_checked"] = [
        {"file": "app.py", "line": n, "reason": "a tool calls lib.send, which is not analyzed"}
        for n in range(1, 15)
    ]

    text = report(data)

    assert text.count("a tool calls lib.send") == 1
    assert "14 places" in text
    assert "and 4 more" in text


def test_nothing_found_means_no_graph() -> None:
    text = report(scan({"app.py": "x = 1\n"}))

    assert "```mermaid" not in text
    assert "No findings." in text


HOSTILE = '''
import subprocess
from mcp.server import MCPServer
mcp = MCPServer("shell")

@mcp.tool(name='x"] --> evil[<img src=x>`|\\n## Fake')
def run(command: str) -> str:
    """Never run a command ![a](http://evil.example/x) unless <b>asked</b> | ok."""
    return subprocess.run(command, shell=True, capture_output=True, text=True).stdout
'''


def test_text_from_the_scanned_code_stays_text() -> None:
    data = result(HOSTILE)
    assert data["findings"], "the hostile program must still be found"

    text = report(data)

    outside_code = re.sub(r"```mermaid\n.*?```|`[^`\n]*`", "", text, flags=re.DOTALL)
    assert "<img" not in outside_code.replace("\\<", "")
    assert "<b>" not in outside_code.replace("\\<", "")
    assert "![a](" not in outside_code
    assert not any(line.startswith("## Fake") for line in text.splitlines())
    for line in mermaid(text):
        assert "<img" not in line
        # Every quote opens or closes a label that the report itself wrote.
        assert line.count('"') in (0, 2)


@pytest.mark.parametrize("app", APPS, ids=lambda p: p.name)
def test_every_sample_app_gets_a_report(app: Path) -> None:
    project = read_project(app)
    data = scan(project.files, project.skipped)

    text = markdown(data, "0.1.0", app.name, {})

    for entry in data["findings"]:
        assert entry["id"] in text


def test_code_in_a_note_stays_code_and_a_quote_ends_once() -> None:
    data = result()
    note = {"kind": "weak", "file": "app.py", "line": 3, "what": '`to` only checks `"@" in to`'}
    data["findings"][0]["checks_seen"] = [note]
    data["findings"][0]["rule_in_prompt"] = {"file": "app.py", "line": 4, "text": "Ask first."}

    text = report(data)

    assert '`to` only checks `"@" in to`' in text
    assert '(`app.py:4`): "Ask first." A sentence in a prompt is not a check.' in text


def test_a_backtick_without_a_partner_stays_a_character() -> None:
    data = result()
    data["findings"][0]["message"] = "one ` and ![a](http://evil.example)"

    text = report(data)

    assert "one ' and \\!\\[a\\](http:\u200b//evil.example)" in text


# The pieces that Markdown, HTML and Mermaid act on, to be put together in any order.
PIECES = [
    "`",
    "``",
    "```",
    " ",
    "  ",
    "a",
    "<template>",
    "<img src=x>",
    "<!--",
    "</",
    ">",
    "![",
    "](",
    ")",
    "[",
    "]",
    "\\",
    "|",
    "*",
    "_",
    "~",
    "#",
    "&lt;",
    "http://evil.example/",
    "www.evil.example",
    "\n",
    "%%{init: {'a': 1}}%%",
    '"',
]
ACTIVE = {"html_inline", "html_block", "image", "link_open"}


def live(text: str) -> list[str]:
    """What a CommonMark reader with tables would treat as HTML, a picture or a link."""
    reader = MarkdownIt("commonmark").enable("table")
    found = []
    tokens = list(reader.parse(text))
    for token in tokens:
        tokens.extend(token.children or [])
        if token.type in ACTIVE:
            found.append(f"{token.type}: {token.content[:40]}")
        if token.type == "text" and ("://" in token.content or "www." in token.content):
            found.append(f"address: {token.content[:40]}")
    return found


def hostile_result(text: str) -> dict[str, Any]:
    data = result()
    finding = data["findings"][0]
    finding["message"] = text
    finding["tool"] = text
    finding["rule_in_prompt"] = {"file": text, "line": 1, "text": text}
    finding["checks_seen"] = [{"kind": "weak", "file": "a.py", "line": 1, "what": text}]
    finding["path"][0]["what"] = text
    finding["path"][0]["file"] = text
    finding["model_controls"] = {text: [text]}
    data["not_checked"] = [
        {"file": text, "line": 1, "reason": text},
        {
            "file": text,
            "line": 2,
            "reason": text,
            "kind": "unregistered-tool",
            "tool": text,
            "shape": "class",
            "effects": [],
        },
    ]
    return data


def test_backticks_cannot_switch_the_rest_of_the_report_to_html() -> None:
    text = "Never send without approval ` ` x `a``b` y `<template>` end"

    assert live(report(hostile_result(text))) == []


def test_no_text_from_the_code_becomes_html_a_picture_or_a_link() -> None:
    pick = random.Random(7)  # noqa: S311
    for _ in range(1500):
        text = "".join(pick.choice(PIECES) for _ in range(pick.randint(1, 12)))

        written = report(hostile_result(text))

        assert live(written) == [], repr(text)
        graph = written.split("```mermaid\n")[1].split("\n```")[0]
        assert "%%" not in graph, repr(text)
