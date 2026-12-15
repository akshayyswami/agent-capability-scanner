"""Guards in the code of a tool: which checks limit a path, and which only look like it.

Every case is one agent that reads a file and offers one tool. Only the body of the tool
changes. `open` means a finding, `unclear` means an entry in `not_checked`, anything else is
the kind of limit that has to be reported.
"""

from __future__ import annotations

from textwrap import indent

import pytest

from agent_capability_scanner.core.scan import scan

AGENT = """
import os, re, smtplib, subprocess, sys
from pathlib import Path
from anthropic import Anthropic
{setup}

TOOLS = [{{"name": "act", "description": "Do it.", "input_schema": {{}}}}]


def act(target, note=""):
{body}


def main():
    client = Anthropic()
    task = Path("inbox.txt").read_text()
    reply = client.messages.create(
        model="m", max_tokens=10, tools=TOOLS, messages=[{{"role": "user", "content": task}}]
    )
    for block in reply.content:
        if block.type == "tool_use" and block.name == "act":
            act(**block.input)


main()
"""
RUN = 'subprocess.run(["ping", target])\n'


def outcome(body: str, setup: str = "") -> str:
    source = AGENT.format(setup=setup, body=indent(body.strip("\n"), "    "))
    result = scan({"app.py": source})
    if result["findings"]:
        assert not result["guarded"]
        return "open"
    if result["guarded"]:
        assert result["not_checked"] == []
        kinds = {limit["kind"] for entry in result["guarded"] for limit in entry["limits"]}
        return ",".join(sorted(kinds))
    return "unclear" if result["not_checked"] else "nothing"


def test_the_agent_without_a_check_is_a_finding() -> None:
    assert outcome(RUN) == "open"


@pytest.mark.parametrize(
    ("limit", "body"),
    [
        # A person
        ("confirmation", f'if input(f"Run {{target}}? ") != "y":\n    return\n{RUN}'),
        ("confirmation", f'if input(f"Run {{target}}? ") == "y":\n    {RUN}'),
        ("confirmation", f'answer = input(target)\nif answer.lower() in ("y", "yes"):\n    {RUN}'),
        (
            "confirmation",
            f'if not input(target).strip().lower().startswith("y"):\n    return\n{RUN}',
        ),
        ("confirmation", f'import typer\ntyper.confirm(f"Run {{target}}?", abort=True)\n{RUN}'),
        ("confirmation", f'import click\nif click.confirm(f"Run {{target}}?"):\n    {RUN}'),
        (
            "confirmation",
            f"from rich.prompt import Confirm\nif not Confirm.ask(target):\n    return\n{RUN}",
        ),
        ("confirmation", f'print(target)\nif input("Run it? ") != "y":\n    return\n{RUN}'),
        (
            "confirmation",
            'while True:\n    a = input(target)\n    if a == "y":\n        break\n'
            f'    if a == "n":\n        return\n{RUN}',
        ),
        # Fixed values
        ("allowlist", f'if target not in ("a", "b"):\n    return\n{RUN}'),
        ("allowlist", f'if target in {{"a", "b"}}:\n    {RUN}'),
        ("allowlist", f'assert target in ("a", "b")\n{RUN}'),
        ("allowlist", f'if target == "a" or target == "b":\n    {RUN}'),
        (
            "allowlist",
            f'if not (target == "a" or target == "b"):\n    raise ValueError(target)\n{RUN}',
        ),
        ("allowlist", f'match target:\n    case "a" | "b":\n        {RUN}'),
        ("allowlist", f'if target.lower() not in ["a"]:\n    return\n{RUN}'),
        ("allowlist", f'if len(note) > 3 or target not in ("a", "b"):\n    return\n{RUN}'),
        ("allowlist", f'if any(target == known for known in ("a", "b")):\n    {RUN}'),
        ("allowlist", f'if target not in os.environ["HOSTS"].split(","):\n    return\n{RUN}'),
        ("allowlist", f'if target != os.environ["HOST"]:\n    return\n{RUN}'),
        (
            "allowlist",
            'for known in ("a", "b"):\n    if known == target:\n'
            '        subprocess.run(["ping", target])',
        ),
    ],
)
def test_a_real_guard_is_reported_as_a_limit(limit: str, body: str) -> None:
    assert outcome(body) == limit


@pytest.mark.parametrize(
    "body",
    [
        # The answer is not used, or is used the wrong way round
        f'input(f"Run {{target}}? ")\n{RUN}',
        f'if input(f"Run {{target}}? ") == "n":\n    print("ok")\n{RUN}',
        # The check does not stop the call
        f'if target not in ("a", "b"):\n    print("unusual")\n{RUN}',
        f'try:\n    assert target in ("a", "b")\nexcept AssertionError:\n    pass\n{RUN}',
        # It checks another argument
        f'if note not in ("a", "b"):\n    return\n{RUN}',
        f'if target in ("a", "b") or note:\n    {RUN}',
        # It only rejects some values
        f'if target in ("a", "b"):\n    return\n{RUN}',
        f'if "rm" in target:\n    return\n{RUN}',
        f"if not target:\n    return\n{RUN}",
        f"if len(target) > 100:\n    return\n{RUN}",
        f'if target.startswith("-"):\n    return\n{RUN}',
        f'if not re.search(r"[a-z]", target):\n    return\n{RUN}',
        f"if not isinstance(target, str):\n    return\n{RUN}",
        # The model picks the list as well
        f'if target not in note.split(","):\n    return\n{RUN}',
        # Checked, then replaced
        f'if target not in ("a", "b"):\n    return\ntarget = note\n{RUN}',
    ],
)
def test_a_check_that_does_not_limit_the_target_is_not_a_guard(body: str) -> None:
    assert outcome(body) == "open"


@pytest.mark.parametrize(
    ("setup", "body"),
    [
        ("from policykit import allowed", f"if not allowed(target):\n    return\n{RUN}"),
        ("", f'if not re.fullmatch(os.environ["PATTERN"], target):\n    return\n{RUN}'),
        # The list comes from the text the model has read.
        ("", f'if target not in Path("inbox.txt").read_text():\n    return\n{RUN}'),
    ],
)
def test_a_check_that_cannot_be_read_is_not_checked(setup: str, body: str) -> None:
    assert outcome(body, setup) == "unclear"


@pytest.mark.parametrize(
    "body",
    [
        f'if not re.fullmatch(r"[a-z]+", target):\n    return\n{RUN}',
        f'if not re.match(r"^[a-z]+$", target):\n    return\n{RUN}',
        f"if not target.isalnum():\n    return\n{RUN}",
        f'if not re.compile(r"[a-z]{{1,20}}").fullmatch(target):\n    return\n{RUN}',
    ],
)
def test_limiting_the_characters_of_a_command_is_not_checked(body: str) -> None:
    """No shell injection, but the model still picks the host. The tool does not decide."""
    assert outcome(body) == "unclear"


@pytest.mark.parametrize(
    ("limit", "setup", "body"),
    [
        (
            "allowlist",
            'KNOWN = frozenset({"a", "b"})\ndef known(x):\n    return x in KNOWN',
            f"if not known(target):\n    return\n{RUN}",
        ),
        (
            "allowlist",
            'def ensure(x):\n    if x not in ("a", "b"):\n        raise ValueError(x)',
            f"ensure(target)\n{RUN}",
        ),
        (
            "allowlist",
            'def check(x):\n    if x in ("a", "b"):\n        return True, ""\n'
            '    return False, "no"',
            f"ok, why = check(target)\nif not ok:\n    return why\n{RUN}",
        ),
        (
            "allowlist,fixed-target",
            "from enum import Enum\n\nclass Host(str, Enum):\n    A = 'a'\n    B = 'b'",
            f"target = Host(target).value\n{RUN}",
        ),
        (
            "confirmation",
            'def confirm(text):\n    return input(text + " [y/N] ").strip().lower() == "y"',
            f'if not confirm(f"Run {{target}}?"):\n    return\n{RUN}',
        ),
    ],
)
def test_guards_in_helpers_are_followed(limit: str, setup: str, body: str) -> None:
    assert outcome(body, setup) == limit


@pytest.mark.parametrize(
    ("limit", "body"),
    [
        ("fixed-target", 'mail("ops@example.com", target)'),
        ("fixed-arguments", 'subprocess.run(["uptime"])'),
        ("allowlist", 'if target not in ("a@example.com",):\n    return\nmail(target, note)'),
        ("pattern", 'if not target.endswith("@example.com"):\n    return\nmail(target, note)'),
        ("open", 'mail(target, "hello")'),
        ("open", 'if "@example.com" not in target:\n    return\nmail(target, note)'),
        ("open", 'if not target.endswith("example.com"):\n    return\nmail(target, note)'),
    ],
)
def test_mail(limit: str, body: str) -> None:
    setup = "def mail(to, text):\n    smtplib.SMTP('h').sendmail('me@example.com', to, text)"
    assert outcome(body, setup) == limit


@pytest.mark.parametrize(
    ("limit", "body"),
    [
        ("open", "httpx.post(target, json={})"),
        ("open", 'if target.startswith("http"):\n    httpx.post(target)'),
        ("open", 'if target.startswith("https://api.example.com"):\n    httpx.post(target)'),
        ("pattern", 'if target.startswith("https://api.example.com/"):\n    httpx.post(target)'),
        ("allowlist", 'if urlparse(target).hostname == "api.example.com":\n    httpx.post(target)'),
        ("open", 'if "example.com" in urlparse(target).netloc:\n    httpx.post(target)'),
        ("fixed-target", 'httpx.post("https://api.example.com/notes", json={"text": target})'),
        ("open", 'httpx.post("https://api.example.com/refunds", json={"order_id": target})'),
        ("fixed-target", 'httpx.get(f"https://api.example.com/items/{target}")'),
        ("open", 'httpx.get(f"https://{target}/items")'),
    ],
)
def test_requests(limit: str, body: str) -> None:
    assert outcome(body, "import httpx\nfrom urllib.parse import urlparse") == limit


@pytest.mark.parametrize(
    ("limit", "body"),
    [
        ("open", "Path(target).write_text(note)"),
        ("open", '(Path("out") / target).write_text(note)'),
        ("fixed-target", 'Path("out/report.md").write_text(note)'),
        ("fixed-target", '(Path("out") / Path(target).name).write_text(note)'),
        (
            "folder",
            'base = Path("out").resolve()\npath = (base / target).resolve()\n'
            "if not path.is_relative_to(base):\n    return\npath.write_text(note)",
        ),
        (
            "open",
            'path = Path("out") / target\nif not path.is_relative_to("out"):\n    return\n'
            "path.write_text(note)",
        ),
        (
            "folder",
            'base = Path("out").resolve()\npath = (base / target).resolve()\n'
            "if base not in path.parents:\n    return\npath.write_text(note)",
        ),
    ],
)
def test_files(limit: str, body: str) -> None:
    assert outcome(body) == limit
