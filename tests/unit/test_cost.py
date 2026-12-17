"""What a hostile file can cost the scan: time, memory, and lines it gets printed."""

from __future__ import annotations

import time
import tracemalloc
import warnings
from pathlib import Path

import pytest
from typer.testing import CliRunner

from agent_capability_scanner.cli import app
from agent_capability_scanner.core.project import Project
from agent_capability_scanner.core.scan import scan

# A pattern written in the code, which the scan tries on a sample to see what it removes.
# Each `|.` multiplies the work by the length of the sample again.
SLOW = """
import os
import re

re.sub(r"(.|.|.|.)*!", "", os.getenv("DB_HOST"))
"""


def test_a_scan_that_takes_too_long_stops_and_does_not_pass(tmp_path: Path) -> None:
    (tmp_path / "app.py").write_text(SLOW, encoding="utf-8")
    started = time.monotonic()
    result = CliRunner().invoke(app, ["scan", str(tmp_path), "--timeout", "1", "--exit-zero"])
    assert result.exit_code == 2
    assert "did not finish within 1 seconds" in result.stderr
    assert time.monotonic() - started < 10


def long_tool(body: str) -> str:
    """An agent with one tool: `body`, then a shell command from the model."""
    return (
        "import os\nimport requests\n"
        "from langchain_core.tools import tool\n"
        "from langgraph.prebuilt import create_react_agent\n\n"
        f'@tool\ndef run(cmd: str) -> None:\n    """Run."""\n{body}    os.system(cmd)\n\n'
        'agent = create_react_agent("openai:gpt-4o", [run])\n'
        'agent.invoke({"messages": requests.get("https://example.com").text})\n'
    )


def test_a_long_function_does_not_cost_memory_by_the_square_of_its_length() -> None:
    # The conditions on the way to the command are only worked out when there is one.
    code = long_tool("    a = f()\n" * 3000)
    tracemalloc.start()
    try:
        found = scan({"agent.py": code})["findings"]
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert [finding["sink"]["kind"] for finding in found] == ["shell"]
    assert peak < 80_000_000


def test_a_check_at_the_top_of_a_long_function_still_counts() -> None:
    check = '    if cmd not in ("ls", "pwd"):\n        return\n'
    result = scan({"agent.py": long_tool(check + "    a = f()\n" * 400)})
    assert result["findings"] == []
    assert len(result["guarded"]) == 1


@pytest.mark.parametrize(
    "again",
    ["    cmd = str(a)\n", "    if a:\n        cmd = str(a)\n"],
    ids=["straight", "in-a-branch"],
)
def test_past_the_limit_an_early_check_does_not_cover_a_later_value(again: str) -> None:
    # The check is carried along and the reassignment after it is not: together they would
    # say the command is still one of the two.
    check = '    if cmd not in ("ls", "pwd"):\n        return\n'
    body = check + "    a = f()\n" * 1200 + again
    result = scan({"agent.py": long_tool(body)})
    assert len(result["findings"]) == 1
    assert result["guarded"] == []
    assert any("too long" in item["reason"] for item in result["not_checked"])
    assert result["complete"] is False


# The model's reply decides, so the finding itself is read from a condition.
DECIDES = """
import sqlite3
import requests
from openai import OpenAI

def main():
    page = requests.get("https://example.com").text
    answer = OpenAI().chat.completions.create(
        model="m", messages=[{"role": "user", "content": page}]
    )
    if answer.choices[0].message.content == "approve":
        sqlite3.connect("x").execute("DELETE FROM users")
"""


def test_a_finding_lost_with_the_conditions_does_not_leave_a_pass() -> None:
    assert len(scan({"agent.py": DECIDES})["findings"]) == 1
    result = scan({"agent.py": DECIDES + "    a = f()\n" * 1200})
    assert result["complete"] is False or result["findings"]


def test_the_parser_prints_no_line_of_the_code_it_reads() -> None:
    # The warning quotes the line from whatever file of that name is in the current folder.
    with warnings.catch_warnings(record=True) as seen:
        warnings.simplefilter("always")
        Project({"config.py": 'PASSWORD = "\\d-made-up"\n'})
    assert seen == []
