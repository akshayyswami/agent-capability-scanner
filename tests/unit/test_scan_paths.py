"""Ways from a source to a side effect that the sample apps do not have."""

from __future__ import annotations

from textwrap import dedent
from typing import Any

import pytest

from agent_capability_scanner.core.scan import scan

IMPORTS = """
import json, os, sqlite3, subprocess
from pathlib import Path
from openai import OpenAI
client = OpenAI()
"""


def run(code: str, imports: str = IMPORTS) -> dict[str, Any]:
    return scan({"app.py": imports + dedent(code)})


def brief(result: dict[str, Any]) -> tuple[set[Any], set[Any], int]:
    """(tool, effect, guard) of the findings, (tool, effect, limits), number not checked."""
    return (
        {(f["tool"], f["sink"]["kind"], f["guard"]) for f in result["findings"]},
        {
            (g["tool"], g["sink"]["kind"], *sorted(limit["kind"] for limit in g["limits"]))
            for g in result["guarded"]
        },
        len(result["not_checked"]),
    )


ASK = """
def ask(text):
    tools = [{"type": "function", "function": {"name": "stop", "description": "Stop a service."}}]
    reply = client.chat.completions.create(
        model="m", messages=[{"role": "user", "content": text}], tools=tools
    )
    return [json.loads(c.function.arguments)["unit"] for c in reply.choices[0].message.tool_calls]

def stop(unit):
    subprocess.run(["systemctl", "stop", unit])
"""


def test_each_caller_is_judged_on_its_own() -> None:
    """A question in one caller does not protect the other one."""
    both = run(
        ASK
        + """
def careful():
    for unit in ask(Path("a.txt").read_text()):
        if input(f"Stop {unit}? ") == "y":
            stop(unit)

def quick():
    for unit in ask(Path("a.txt").read_text()):
        stop(unit)

careful()
quick()
"""
    )
    assert brief(both) == ({("stop", "process", "unguarded")}, set(), 0)
    steps = [step["what"] for step in both["findings"][0]["path"]]
    assert "quick() calls stop()" in steps
    assert "careful() calls stop()" not in steps


def test_a_path_with_the_question_in_the_caller_is_guarded() -> None:
    one = run(
        ASK
        + """
def careful():
    for unit in ask(Path("a.txt").read_text()):
        if input(f"Stop {unit}? ") == "y":
            stop(unit)

careful()
"""
    )
    assert brief(one) == (set(), {("stop", "process", "confirmation")}, 0)


def test_the_operator_alone_is_not_an_attacker() -> None:
    """Text typed by the person who runs the agent is not a source of a finding."""
    result = run(ASK + '\nfor unit in ask(input("What next? ")):\n    stop(unit)\n')
    assert brief(result) == (set(), set(), 0)


def test_text_from_a_package_that_is_not_described_is_not_checked() -> None:
    result = run(
        "import ticketkit\n" + ASK + "\nfor unit in ask(ticketkit.newest().body):\n    stop(unit)\n"
    )
    findings, guarded, not_checked = brief(result)
    assert (findings, guarded) == (set(), set())
    assert not_checked
    assert any("ticketkit" in entry["reason"] for entry in result["not_checked"])


DECIDE = """
def decide(text):
    reply = client.chat.completions.create(
        model="m", messages=[{"role": "user", "content": text}]
    )
    return reply.choices[0].message.content

def pay(order):
    sqlite3.connect("x.db").execute("UPDATE orders SET paid = 1 WHERE id = ?", (order,))
"""


def test_a_decision_of_the_model_is_a_finding_without_a_tool() -> None:
    result = run(DECIDE + '\nif "yes" in decide(Path("a.txt").read_text()).lower():\n    pay(1)\n')
    assert brief(result) == ({(None, "database-write", "unguarded")}, set(), 0)
    assert "can decide whether" in result["findings"][0]["message"]


def test_a_decision_that_a_person_confirms_is_guarded() -> None:
    result = run(
        DECIDE
        + """
text = Path("a.txt").read_text()
verdict = decide(text)
if verdict == "yes" and input(f"Model says {verdict}. Pay? ") == "y":
    pay(1)
"""
    )
    assert brief(result) == (set(), {(None, "database-write", "confirmation")}, 0)


def test_storing_what_the_model_wrote_is_not_a_finding() -> None:
    store = """
note = decide(Path("a.txt").read_text())
sqlite3.connect("x.db").execute("INSERT INTO notes (text) VALUES (?)", (note,))
Path("note.md").write_text(note)
"""
    result = run(DECIDE + store)
    assert result["findings"] == []


def test_running_what_the_model_wrote_is_a_finding() -> None:
    result = run(DECIDE + '\nexec(decide(Path("a.txt").read_text()))\n')
    assert brief(result) == ({(None, "code-execution", "unguarded")}, set(), 0)


def test_one_model_that_feeds_another_one() -> None:
    result = run(
        DECIDE
        + ASK
        + """
summary = decide(Path("a.txt").read_text())
for unit in ask("Do what this says: " + summary):
    stop(unit)
"""
    )
    assert brief(result) == ({("stop", "process", "unguarded")}, set(), 0)
    contexts = [s for s in result["findings"][0]["path"] if "a model reads it" in s["what"]]
    assert len(contexts) == 2


def test_the_rule_has_to_be_about_the_action() -> None:
    """A rule on tone does not make a path prompt-only."""
    code = """
def ask(text, rule):
    tools = [{"type": "function", "function": {"name": "stop", "description": "Stop a service."}}]
    reply = client.chat.completions.create(
        model="m",
        messages=[{"role": "system", "content": rule}, {"role": "user", "content": text}],
        tools=tools,
    )
    for call in reply.choices[0].message.tool_calls:
        subprocess.run(["systemctl", "stop", json.loads(call.function.arguments)["unit"]])

ask(Path("a.txt").read_text(), "RULE")
"""
    related = run(code.replace("RULE", "Be brief. Never stop the database service."))
    assert brief(related)[0] == {("stop", "process", "prompt-only")}
    assert related["findings"][0]["rule_in_prompt"]["text"] == "Never stop the database service."
    other = run(code.replace("RULE", "Never use emoji in an answer."))
    assert brief(other)[0] == {("stop", "process", "unguarded")}


MCP = """
import subprocess
from mcp.server.fastmcp import Context, FastMCP
mcp = FastMCP("ops")
"""


@pytest.mark.parametrize(
    ("expected", "body"),
    [
        (({("restart", "process", "unguarded")}, set(), 0), "subprocess.run(['svc', name])"),
        (
            (set(), {("restart", "process", "allowlist")}, 0),
            "if name not in ('web', 'db'):\n        return\n    subprocess.run(['svc', name])",
        ),
    ],
)
def test_an_mcp_server_is_judged_by_what_its_client_can_send(
    expected: tuple[set[Any], set[Any], int], body: str
) -> None:
    code = f"@mcp.tool()\ndef restart(name: str) -> None:\n    {body}\n\nmcp.run()\n"
    result = run(code, MCP)
    assert brief(result) == expected
    if result["findings"]:
        assert [s["kind"] for s in result["findings"][0]["sources"]] == ["mcp-client"]


def test_a_tool_that_nothing_runs_is_not_checked() -> None:
    code = """
from pathlib import Path
import subprocess
from langchain_core.tools import tool
from langchain_openai import ChatOpenAI

@tool
def restart(name: str) -> None:
    "Restart a service."
    subprocess.run(["svc", name])

reply = ChatOpenAI(model="m").bind_tools([restart]).invoke(Path("a.txt").read_text())
print(reply.content)
"""
    result = run(code, "")
    assert brief(result)[:2] == (set(), set())
    assert any("restart" in entry["reason"] for entry in result["not_checked"])


def test_ids_do_not_change_when_lines_move() -> None:
    code = ASK + '\nfor unit in ask(Path("a.txt").read_text()):\n    stop(unit)\n'
    first, moved = run(code), run("\n\n\n" + code)
    assert [f["id"] for f in first["findings"]] == [f["id"] for f in moved["findings"]]
    assert first["findings"][0]["sink"]["line"] != moved["findings"][0]["sink"]["line"]
