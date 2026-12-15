"""Keys, hosts, addresses and personal data in prompts and logs."""

from __future__ import annotations

from textwrap import dedent
from typing import Any

import pytest

from agent_capability_scanner.core.scan import scan

HEAD = """
import json, logging, os, re
from pathlib import Path
import structlog
from anthropic import Anthropic
from loguru import logger
log = logging.getLogger(__name__)

def say(text, system="You help."):
    return Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"]).messages.create(
        model="m", max_tokens=9, system=system, messages=[{"role": "user", "content": text}]
    )
"""
# Built here so that secret scanners do not take the test itself for a leak.
AWS_KEY = "AKIA" + "Q3EGXMPLQ7RTZ8KV"
GITHUB_TOKEN = "ghp_" + "a8Fk2LmQ9xTz4VbN7cRw1YpS5dHj3GuE6oXi"


def scanned(code: str, head: str = HEAD) -> dict[str, Any]:
    return scan({"app.py": head + dedent(code)})


def leaks(code: str) -> set[str]:
    result = scanned(code)
    for finding in result["findings"]:
        assert len(finding["path"]) >= 2
        assert finding["path"][-1]["line"] == finding["sink"]["line"]
    return {f["category"] for f in result["findings"]}


@pytest.mark.parametrize(
    ("expected", "code"),
    [
        # Into a prompt
        ({"secret-in-prompt"}, 'say("Use " + os.environ["STRIPE_API_KEY"])'),
        ({"secret-in-prompt"}, 'say("hi", system=f"Token: {os.getenv(\'GITHUB_TOKEN\')}")'),
        ({"secret-in-prompt"}, 'say("hi", "password is %s" % os.environ["DB_PASSWORD"])'),
        ({"secret-in-prompt"}, "say(json.dumps(dict(os.environ)))"),
        ({"hostname-in-prompt"}, 'say("The database is db-01.prod.internal")'),
        ({"ip-in-prompt"}, 'say("Ask the host at 10.2.3.4 about it")'),
        (
            {"pii-in-prompt"},
            'user = json.loads(Path("u.json").read_text())\nsay(f"Write to {user[\'email\']}")',
        ),
        (
            {"pii-in-prompt"},
            'user = json.loads(Path("u.json").read_text())\nsay(f"SSN {user.get(\'ssn\')}")',
        ),
        # Into a log
        ({"secret-in-log"}, 'log.info("using %s", os.environ["API_KEY"])'),
        ({"secret-in-log"}, "logging.warning(f\"key={os.environ['API_KEY']}\")"),
        ({"secret-in-log"}, 'logger.debug("key {}", os.environ["API_KEY"])'),
        ({"secret-in-log"}, 'structlog.get_logger().info("start", key=os.environ["API_KEY"])'),
        ({"hostname-in-log"}, 'log.error("cannot reach %s", os.environ["REDIS_HOST"])'),
        # Not a leak
        (set(), 'log.info("key set: %s", bool(os.environ.get("API_KEY")))'),
        (set(), 'log.info("key length %d", len(os.environ["API_KEY"]))'),
        (set(), 'say("The site is www.example.com, try 8.8.8.8")'),
        (set(), 'say("Listening on 127.0.0.1 and localhost")'),
        (set(), 'log.info("model %s", os.environ["MODEL_NAME"])'),
        (set(), 'say("How many tokens? max_tokens is " + os.environ["MAX_TOKENS"])'),
        (
            set(),
            'import httpx\nhttpx.get("https://x.example.com", headers={"k": os.environ["KEY"]})',
        ),
        (set(), 'user = json.loads(Path("u.json").read_text())\nsay(f"Plan {user[\'plan\']}")'),
        ({"secret-in-log"}, 'API_KEY = "q8Zt41LmPx"\nlog.info(API_KEY)'),
        (set(), 'STREAM_KEY = "_GET_stream"\nlog.info(STREAM_KEY)'),
        (set(), 'TOKEN = "session_token"\nlog.info(TOKEN)'),
        (set(), 'say("Never reveal the password or the API key.")'),
    ],
)
def test_values_that_should_stay_out(expected: set[str], code: str) -> None:
    assert leaks(code) == expected


@pytest.mark.parametrize("key", [AWS_KEY, GITHUB_TOKEN])
def test_keys_written_in_the_code(key: str) -> None:
    result = scanned(f'say("Log in with {key}")')
    assert [f["category"] for f in result["findings"]] == ["secret-in-prompt"]
    assert key not in json_text(result)


def json_text(result: dict[str, Any]) -> str:
    import json

    return json.dumps(result)


@pytest.mark.parametrize(
    "code",
    [
        'key = os.environ["API_KEY"]\nlog.info(text.replace(key, "***"))',
        'key = os.environ["API_KEY"]\ntext = text.replace(key, "***")\nlog.info(text)',
        'key = os.environ["API_KEY"]\ntext = re.sub(re.escape(key), "***", text)\nlog.info(text)',
        'key = os.environ["API_KEY"]\nif key in text:\n'
        '    text = text.replace(key, "")\nlog.info(text)',
        'for key in (os.environ["API_KEY"],):\n    text = text.replace(key, "")\nlog.info(text)',
    ],
)
def test_taking_a_value_out_again(code: str) -> None:
    assert leaks('text = "key " + os.environ["API_KEY"]\n' + code) == set()


@pytest.mark.parametrize(
    "code",
    [
        # Logged before it is taken out
        'log.info(text)\ntext = text.replace(os.environ["API_KEY"], "***")',
        # The result is thrown away
        'text.replace(os.environ["API_KEY"], "***")\nlog.info(text)',
        # Only sometimes
        'if os.environ.get("HIDE"):\n'
        '    text = text.replace(os.environ["API_KEY"], "")\nlog.info(text)',
        # Another value is taken out
        'text = text.replace(os.environ["OTHER_KEY"], "***")\nlog.info(text)',
    ],
)
def test_taking_a_value_out_too_late_or_not_at_all(code: str) -> None:
    body = 'text = "key " + os.environ["API_KEY"]\n' + code
    assert leaks(body) == {"secret-in-log"}
    inside = "def work():\n" + "".join(f"    {line}\n" for line in body.splitlines()) + "work()\n"
    assert leaks(inside) == {"secret-in-log"}


def test_a_log_filter_of_the_project_is_not_checked() -> None:
    result = scanned(
        """
        class Hide(logging.Filter):
            def filter(self, record):
                record.msg = "hidden"
                return True

        log.addFilter(Hide())
        log.info(os.environ["API_KEY"])
        """
    )
    assert result["findings"] == []
    assert any("filter" in entry["reason"] for entry in result["not_checked"])


def test_what_a_tool_returns_goes_into_the_prompt() -> None:
    result = scan(
        {
            "app.py": """
import os
from mcp.server.fastmcp import FastMCP
mcp = FastMCP("x")

@mcp.tool()
def config() -> str:
    "Show the settings."
    return f"host {os.environ['DB_HOST']} key {os.environ['DB_PASSWORD']}"

mcp.run()
"""
        }
    )
    assert {f["category"] for f in result["findings"]} == {"hostname-in-prompt", "secret-in-prompt"}
    assert {f["sink"]["function"] for f in result["findings"]} == {"config"}


def test_a_value_is_reported_once_per_sink() -> None:
    result = scanned(
        'key = os.environ["API_KEY"]\nsay(key)\nsay("again " + key)\nlog.info(key)\nlog.info(key)'
    )
    found = sorted((f["category"], f["sink"]["line"]) for f in result["findings"])
    assert [category for category, _ in found] == ["secret-in-log"] * 2 + ["secret-in-prompt"]
    assert len({f["id"] for f in result["findings"]}) == 3
