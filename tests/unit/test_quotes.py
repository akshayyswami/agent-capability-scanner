"""A report says where a secret or a contact is written, and never repeats it."""

from __future__ import annotations

from pathlib import Path

import pytest
from typer.testing import CliRunner

from agent_capability_scanner.cli import app

# All made up. Each sits where a report quotes the code.
PLANTED = {
    "a host in a prompt's rule": "billing-db.corp.internal",
    "an address in a prompt's rule": "10.44.7.19",
    "an email in a prompt's rule": "jane.doe@example.org",
    "a phone number in a prompt's rule": "7700 900123",
    "a password given by keyword": "made-up-kwarg-pass-9931",
    "a password in a dictionary": "made-up-dict-pass-1234",
    "a password compared with": "made-up-compared-pass-77",
    "a key assigned to a name": "made-up-named-secret-55aa77",
    "a host a check is made against": "payroll-api.corp.internal",
    "a token in a header": "made-up-bearer-0099zz",
    "a password in an auth pair": "made-up-auth-pass-3344",
    "a password written as bytes": "made-up-bytes-pass-1122",
    "a default for a password": "made-up-default-pass-7788",
    "a password put together": "made-up-format-9900",
}

AGENT = '''
import os
import requests
from langchain_core.tools import tool
from langgraph.prebuilt import create_react_agent

PROMPT = (
    "Never run commands on billing-db.corp.internal or 10.44.7.19, and never for "
    "jane.doe@example.org or +44 7700 900123, without approval."
)

@tool
def run(cmd: str) -> None:
    """Run a command."""
    os.system(cmd)

@tool
def check_run(cmd: str) -> None:
    """Run a command after a policy check."""
    if not policy_allows(cmd, password="made-up-kwarg-pass-9931"):
        return
    if not policy_allows(cmd, {"password": "made-up-dict-pass-1234"}):
        return
    if password != "made-up-compared-pass-77":
        return
    if not policy_b(cmd, headers={"Authorization": "Bearer made-up-bearer-0099zz"}):
        return
    if not policy_c(cmd, auth=("admin", "made-up-auth-pass-3344")):
        return
    if not policy_d(cmd, password=b"made-up-bytes-pass-1122"):
        return
    if not policy_e(cmd, password=os.getenv("P", "made-up-default-pass-7788")):
        return
    if not policy_f(cmd, password="key-{}".format("made-up-format-9900")):
        return
    os.popen(cmd)

@tool
def fetch(url: str) -> None:
    """Fetch."""
    if url.startswith("http://payroll-api.corp.internal/"):
        requests.post(url, data="x")

@tool
def call_api(api_key: str) -> None:
    """Call the vendor."""
    api_key = "made-up-named-secret-55aa77"
    os.system(api_key)

agent = create_react_agent("openai:gpt-4o", [run, check_run, fetch, call_api], prompt=PROMPT)
page = requests.get("https://example.com").text
agent.invoke({"messages": page})
'''

COMMANDS = {
    "json": ["scan"],
    "sarif": ["scan", "--format", "sarif"],
    "markdown": ["scan", "--format", "markdown"],
    "graph": ["graph"],
}


@pytest.fixture(scope="module")
def outputs(tmp_path_factory: pytest.TempPathFactory) -> dict[str, str]:
    folder: Path = tmp_path_factory.mktemp("planted")
    (folder / "agent.py").write_text(AGENT, encoding="utf-8")
    runner = CliRunner()
    return {
        # Markdown escapes some characters with a backslash.
        name: runner.invoke(app, [*command, str(folder)]).stdout.replace("\\", "")
        for name, command in COMMANDS.items()
    }


@pytest.mark.parametrize("output", list(COMMANDS))
@pytest.mark.parametrize("planted", list(PLANTED))
def test_no_output_repeats_what_it_found(
    outputs: dict[str, str], output: str, planted: str
) -> None:
    assert PLANTED[planted] not in outputs[output]


def test_the_quotes_are_still_there(outputs: dict[str, str]) -> None:
    # The test above would pass on a report that quoted nothing at all.
    for quote in ("Never run commands on", "policy_allows", "url.startswith", "is set by the code"):
        assert quote in outputs["json"]
