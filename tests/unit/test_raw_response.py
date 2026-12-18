"""`with_raw_response` and `with_streaming_response` are the same model call, in a wrapper.

Both SDKs offer them on every method. Not reading them left a model call out of the graph with no
note, so an agent that ran a command for the model scanned as having no model call at all.
"""

from __future__ import annotations

from textwrap import dedent
from typing import Any

import pytest

from agent_capability_scanner.core.interpreter import run_analysis
from agent_capability_scanner.core.scan import scan

ANTHROPIC = """
import subprocess
import requests
from anthropic import Anthropic

client = Anthropic()
TOOLS = [{"name": "sh", "description": "Run a command.", "input_schema": {"type": "object"}}]


def run(url):
    page = requests.get(url).text
    raw = client.{wrapper}.create(
        model="m", max_tokens=10, tools=TOOLS,
        messages=[{"role": "user", "content": page}],
    )
    for block in raw.parse().content:
        if block.type == "tool_use":
            subprocess.run(block.input["cmd"], shell=True)
"""

OPENAI = """
import json
import subprocess
import requests
from openai import OpenAI

client = OpenAI()
TOOLS = [{"type": "function", "function": {"name": "sh", "description": "Run a command."}}]


def run(url):
    page = requests.get(url).text
    raw = client.{wrapper}.create(
        model="m", tools=TOOLS, messages=[{"role": "user", "content": page}],
    )
    for call in raw.parse().choices[0].message.tool_calls:
        subprocess.run(json.loads(call.function.arguments)["cmd"], shell=True)
"""


def found(code: str) -> dict[str, Any]:
    return scan({"app.py": dedent(code)})


@pytest.mark.parametrize(
    ("template", "wrapper"),
    [
        (ANTHROPIC, "messages"),
        (ANTHROPIC, "messages.with_raw_response"),
        (ANTHROPIC, "beta.messages.with_raw_response"),
        (OPENAI, "chat.completions"),
        (OPENAI, "chat.completions.with_raw_response"),
    ],
)
def test_a_raw_response_call_gives_the_same_finding(template: str, wrapper: str) -> None:
    result = found(template.replace("{wrapper}", wrapper))
    assert [f["guard"] for f in result["findings"]] == ["unguarded"]
    assert result["not_checked"] == []


def test_the_wrapped_call_is_the_api_it_wraps() -> None:
    plain = found(ANTHROPIC.replace("{wrapper}", "messages"))
    wrapped = found(ANTHROPIC.replace("{wrapper}", "messages.with_raw_response"))
    assert [f["id"] for f in wrapped["findings"]] == [f["id"] for f in plain["findings"]]


def test_a_streaming_response_is_read_too() -> None:
    code = """
    import subprocess
    import requests
    from anthropic import Anthropic

    client = Anthropic()
    TOOLS = [{"name": "sh", "description": "Run a command.", "input_schema": {"type": "object"}}]


    def run(url):
        page = requests.get(url).text
        with client.messages.with_streaming_response.create(
            model="m", max_tokens=10, tools=TOOLS,
            messages=[{"role": "user", "content": page}],
        ) as response:
            for block in response.parse().content:
                if block.type == "tool_use":
                    subprocess.run(block.input["cmd"], shell=True)
    """
    assert [f["guard"] for f in found(code)["findings"]] == ["unguarded"]


@pytest.mark.parametrize("derived", ["with_options(max_retries=1)", "copy(timeout=5)"])
def test_a_client_made_from_a_client_is_the_same_client(derived: str) -> None:
    """`client.with_options(...)` and `client.copy(...)` return a client of the same SDK."""
    plain = found(ANTHROPIC.replace("{wrapper}", "messages"))
    code = ANTHROPIC.replace("{wrapper}", "messages").replace(
        "client.messages", f"client.{derived}.messages"
    )
    assert [f["id"] for f in found(code)["findings"]] == [f["id"] for f in plain["findings"]]
    wrapped = ANTHROPIC.replace("{wrapper}", f"{derived}.messages.with_raw_response")
    assert [f["id"] for f in found(wrapped)["findings"]] == [f["id"] for f in plain["findings"]]


def test_an_openai_client_made_from_a_client_is_the_same_client() -> None:
    code = OPENAI.replace("{wrapper}", "with_options(timeout=5).chat.completions")
    assert [f["guard"] for f in found(code)["findings"]] == ["unguarded"]


CLIENT_WRAPPERS = [
    ("", "client.with_raw_response.messages"),
    ("", "client.with_streaming_response.messages"),
    ("raw = client.with_raw_response\n    ", "raw.messages"),
    ("raw = client.with_streaming_response\n    ", "raw.messages"),
]


@pytest.mark.parametrize("short", [False, True])
@pytest.mark.parametrize(("before", "wrapper"), CLIENT_WRAPPERS)
def test_a_wrapper_on_the_client_is_read_with_long_and_short_names(
    monkeypatch: pytest.MonkeyPatch, short: bool, before: str, wrapper: str
) -> None:
    """The wrapper may come before the method (`client.with_raw_response.messages.create`)."""
    ran: list[bool] = []

    def run(project: Any, *args: Any, **kwargs: Any) -> Any:
        kwargs["short_names"] = short
        interp = run_analysis(project, *args, **kwargs)
        ran.append(interp.names.short)
        return interp

    monkeypatch.setattr("agent_capability_scanner.core.scan.run_analysis", run)
    code = ANTHROPIC.replace("raw = client.{wrapper}.create", before + "raw = {wrapper}.create")
    code = code.replace("{wrapper}", wrapper)
    result = found(code)
    assert ran
    assert all(flag is short for flag in ran)
    assert [f["guard"] for f in result["findings"]] == ["unguarded"]
    assert result["not_checked"] == []
