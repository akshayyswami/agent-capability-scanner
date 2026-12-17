"""Code arranged so that a risky path slips past the scan without being listed."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from agent_capability_scanner.cli import app
from agent_capability_scanner.core.scan import scan

AGENT = '''
import os
import requests
from langchain_core.tools import tool
from langgraph.prebuilt import create_react_agent

@tool
def run(cmd: str) -> None:
    """Run a command."""
    os.system(cmd)

agent = create_react_agent("openai:gpt-4o", [run])
page = requests.get("https://example.com").text
agent.invoke({"messages": page})
'''


def kinds(files: dict[str, str]) -> list[str]:
    return [finding["sink"]["kind"] for finding in scan(files)["findings"]]


@pytest.fixture(scope="module")
def plain() -> list[str]:
    found = kinds({"agent.py": AGENT})
    assert len(found) == 1
    return found


# A project file that has the name of a library ---------------------------------------


@pytest.mark.parametrize(
    "stand_in",
    [
        "os.py",
        "src/os.py",
        "os/x.py",
        "requests.py",
        "src/requests.py",
        "requests/x.py",
        "requests/get.py",
        "builtins.py",
    ],
)
def test_an_empty_file_named_like_a_library_hides_nothing(plain: list[str], stand_in: str) -> None:
    assert kinds({"agent.py": AGENT, stand_in: ""}) == plain


def test_a_name_the_stand_in_lacks_is_the_library_s(plain: list[str]) -> None:
    code = AGENT.replace("import requests\n", "from requests import get\n")
    code = code.replace("requests.get(", "get(")
    assert kinds({"agent.py": code, "requests.py": "VERSION = 1\n"}) == plain


def test_the_interpreter_s_own_modules_are_never_the_project_s(plain: list[str]) -> None:
    # Python has loaded `os` before the project runs, so this `system` is never called.
    assert kinds({"agent.py": AGENT, "os.py": "def system(command):\n    pass\n"}) == plain


def test_a_project_module_named_like_a_library_is_still_followed(plain: list[str]) -> None:
    code = AGENT.replace("os.system(cmd)", "shell(cmd)")
    code = code.replace("import requests\n", "import requests\nfrom platform import shell\n")
    helper = "import os\n\ndef shell(command):\n    os.system(command)\n"
    assert kinds({"agent.py": code, "platform.py": helper}) == plain


def test_a_relative_import_is_the_project_s_own_file(plain: list[str]) -> None:
    code = AGENT.replace("os.system(cmd)", "shell(cmd)")
    code = code.replace("import requests\n", "import requests\nfrom .io import shell\n")
    helper = "import os\n\ndef shell(command):\n    os.system(command)\n"
    assert kinds({"__init__.py": "", "agent.py": code, "io.py": helper}) == plain


# Two definitions with one name ------------------------------------------------------


@pytest.mark.parametrize(
    "files",
    [
        {"agent.py": AGENT + "\nif 0:\n    def run(cmd):\n        pass\n"},
        {"agent.py": AGENT, "agent/__init__.py": ""},
        {"x/y.py": AGENT, "x.y.py": ""},
        {"x.y.py": AGENT, "x/y.py": ""},
    ],
    ids=["function", "package-and-module", "dotted-file-name", "dotted-file-holds-the-agent"],
)
def test_a_second_definition_does_not_replace_the_first(
    plain: list[str], files: dict[str, str]
) -> None:
    assert kinds(files) == plain


def test_a_second_class_of_one_name_does_not_replace_the_first(plain: list[str]) -> None:
    code = """
import os
import requests
from langchain_core.tools import tool
from langgraph.prebuilt import create_react_agent

class Base:
    def run(self, command):
        os.system(command)

class Shell(Base):
    pass

shell = Shell()

@tool
def run(cmd: str) -> None:
    \"\"\"Run a command.\"\"\"
    shell.run(cmd)

agent = create_react_agent("openai:gpt-4o", [run])
page = requests.get("https://example.com").text
agent.invoke({"messages": page})

if 0:
    class Shell:
        pass
"""
    assert kinds({"agent.py": code}) == plain


def test_a_setter_does_not_replace_the_getter() -> None:
    code = """
import logging
import os

class Box:
    @property
    def echo(self):
        logging.info(os.getenv("API_KEY"))
        return 1

    @echo.setter
    def echo(self, value):
        pass

Box().echo
"""
    found = scan({"app.py": code})["findings"]
    assert [finding["category"] for finding in found] == ["secret-in-log"]


# The limits on the routes that are searched -----------------------------------------


def long_route(links: int) -> dict[str, str]:
    """A helper reached by a direct tool and by a chain of `links` functions."""
    lines = [
        "import os",
        "import requests",
        "from langchain_core.tools import tool",
        "from langgraph.prebuilt import create_react_agent",
        "def sink(c):\n    os.system(c)",
        "def mid(c):\n    sink(c)",
    ]
    lines += [f"def h{i:02}(c):\n    h{i + 1:02}(c)" for i in range(links)]
    lines += [f"def h{links:02}(c):\n    mid(c)"]
    lines += [
        '@tool\ndef long_way(c: str) -> None:\n    """Run."""\n    h00(c)',
        '@tool\ndef direct(c: str) -> None:\n    """Run."""\n    mid(c)',
        'agent = create_react_agent("openai:gpt-4o", [long_way, direct])',
        'agent.invoke({"messages": requests.get("https://example.com").text})',
    ]
    return {"agent.py": "\n".join(lines) + "\n"}


def reasons(result: dict[str, Any]) -> list[str]:
    return [item["reason"] for item in result["not_checked"]]


def test_one_route_too_long_to_follow_does_not_end_the_search() -> None:
    result = scan(long_route(45))
    assert len(result["findings"]) == 1
    assert "too many ways lead here to check each of them" in reasons(result)


# A value that is given its meaning by the name it is assigned to -------------------------


@pytest.mark.parametrize(
    ("expected", "body"),
    [
        ("secret-in-log", 'api_key = "Zq3-made-up-key-55aa77"\nlogging.info("using %s", api_key)'),
        (
            "pii-in-log",
            'row = sqlite3.connect("a.db").execute("SELECT * FROM users").fetchone()\n'
            "email = row[2]\nlogging.info(email)",
        ),
    ],
    ids=["written-key", "column"],
)
@pytest.mark.parametrize("inside", [False, True], ids=["module", "function"])
def test_a_named_value_is_reported_inside_a_function_too(
    expected: str, body: str, inside: bool
) -> None:
    if inside:
        body = "def handle():\n" + "".join(f"    {line}\n" for line in body.splitlines())
    found = scan({"app.py": "import logging\nimport sqlite3\n" + body + "\n"})["findings"]
    assert [finding["category"] for finding in found] == [expected]


# A scan that a limit of the scanner cut short ----------------------------------------


def guarded_tools(count: int) -> dict[str, str]:
    """`count` tools that check the command and one that does not, all on one helper."""
    lines = [
        "import os",
        "import requests",
        "from langchain_core.tools import tool",
        "from langgraph.prebuilt import create_react_agent",
        "def sink(c):\n    os.system(c)",
        "def mid(c):\n    sink(c)",
    ]
    checked = '    if c in ("ls", "pwd"):\n        mid(c)'
    names = [f"a{i:03}" for i in range(count)] + ["zzz"]
    lines += [f'@tool\ndef {n}(c: str) -> None:\n    """Run."""\n{checked}' for n in names[:-1]]
    lines += ['@tool\ndef zzz(c: str) -> None:\n    """Run."""\n    mid(c)']
    lines += [
        f'agent = create_react_agent("openai:gpt-4o", [{", ".join(names)}])',
        'agent.invoke({"messages": requests.get("https://example.com").text})',
    ]
    return {"agent.py": "\n".join(lines) + "\n"}


def deep_returns(links: int) -> dict[str, str]:
    """A key returned through more functions than the analysis follows to the end."""
    lines = [
        "import os",
        "from openai import OpenAI",
        "def ask():",
        "    OpenAI().chat.completions.create(",
        "        model='m', messages=[{'role': 'user', 'content': f000()}]",
        "    )",
    ]
    lines += [f"def f{i:03}():\n    return f{i + 1:03}()" for i in range(links)]
    lines += [f"def f{links:03}():\n    return os.getenv('API_KEY')"]
    return {"app.py": "\n".join(lines) + "\n"}


@pytest.mark.parametrize(
    "files",
    [
        guarded_tools(1020),
        long_route(45),
        deep_returns(100),
        {"agent.py": AGENT, "big.py": "#" * 1_000_001},
    ],
    ids=["too-many-routes", "route-too-long", "did-not-settle", "file-too-large"],
)
def test_a_scan_cut_short_says_it_is_not_complete(files: dict[str, str]) -> None:
    assert scan(files)["complete"] is False


@pytest.mark.parametrize(
    "files",
    [{"agent.py": AGENT}, {"agent.py": AGENT, "broken.py": "def (:\n"}],
    ids=["plain", "a-file-python-cannot-load-either"],
)
def test_a_finished_scan_is_complete(files: dict[str, str]) -> None:
    assert scan(files)["complete"] is True


def scanned(tmp_path: Path, files: dict[str, str], *options: str) -> Any:
    for name, text in files.items():
        (tmp_path / name).write_text(text, encoding="utf-8")
    return CliRunner().invoke(app, ["scan", str(tmp_path), *options])


@pytest.mark.parametrize("options", [(), ("--exit-zero",)], ids=["plain", "exit-zero"])
def test_a_scan_cut_short_does_not_exit_as_a_pass(tmp_path: Path, options: tuple[str, ...]) -> None:
    result = scanned(tmp_path, guarded_tools(1020), *options)
    assert result.exit_code == 2
    assert "did not finish" in result.stderr


def test_sarif_and_the_report_say_that_the_scan_did_not_finish(tmp_path: Path) -> None:
    sarif = json.loads(scanned(tmp_path, long_route(45), "--format", "sarif").stdout)
    assert sarif["runs"][0]["invocations"][0]["executionSuccessful"] is False
    report = scanned(tmp_path, long_route(45), "--format", "markdown").stdout
    assert "**The scan did not finish.**" in report


def test_a_file_too_large_to_read_does_not_exit_as_a_pass(tmp_path: Path) -> None:
    # The reader of the files leaves it out before the analysis sees it.
    result = scanned(tmp_path, {"agent.py": AGENT + "#" * 1_000_001})
    assert result.exit_code == 2
    assert "did not finish" in result.stderr


def test_the_text_given_to_str_replace_is_not_read_as_a_pattern() -> None:
    # `.+` as text removes nothing from a host name; as a pattern it would take all of it.
    code = 'import logging\nimport os\nlogging.info(os.getenv("DB_HOST").replace(".+", ""))\n'
    found = scan({"app.py": code})["findings"]
    assert [finding["category"] for finding in found] == ["hostname-in-log"]


# A folder that Python may or may not take for an installed package ----------------------

SHELL = "import os\n\ndef send(command):\n    os.system(command)\n"


@pytest.mark.parametrize(
    "imported",
    [
        "import slack.notify\n",
        "from slack import notify\n",
        "from slack.notify import send\n",
    ],
    ids=["import", "from-package", "from-module"],
)
def test_a_project_folder_named_like_a_library_is_followed(plain: list[str], imported: str) -> None:
    call = {
        "import slack.notify\n": "slack.notify.send(cmd)",
        "from slack import notify\n": "notify.send(cmd)",
        "from slack.notify import send\n": "send(cmd)",
    }[imported]
    code = AGENT.replace("os.system(cmd)", call)
    code = code.replace("import requests\n", "import requests\n" + imported)
    assert kinds({"agent.py": code, "slack/notify.py": SHELL}) == plain


DATABASE = '''
import psycopg2
import requests
from langchain_core.tools import tool
from langgraph.prebuilt import create_react_agent

@tool
def run(query: str) -> None:
    """Query."""
    psycopg2.connect("dbname=x").cursor().execute(query)

agent = create_react_agent("openai:gpt-4o", [run])
agent.invoke({"messages": requests.get("https://example.com").text})
'''


@pytest.mark.parametrize("stand_in", ["psycopg2/x.py", "psycopg2/extras.py"])
def test_a_folder_named_like_a_package_the_scan_does_not_list_hides_nothing(
    stand_in: str,
) -> None:
    without = kinds({"agent.py": DATABASE})
    assert len(without) == 1
    assert kinds({"agent.py": DATABASE, stand_in: ""}) == without


@pytest.mark.parametrize("stand_in", ["src/requests.py", "src/requests/__init__.py"])
def test_a_stand_in_under_src_does_not_replace_the_library(plain: list[str], stand_in: str) -> None:
    assert kinds({"agent.py": AGENT, stand_in: "get = None\n"}) == plain


def test_a_folder_does_not_silence_the_note_about_a_framework() -> None:
    found = scan({"agent.py": "import crewai\ncrewai.Agent()\n", "crewai/x.py": ""})
    assert "uses CrewAI, which this version does not analyze" in reasons(found)


def test_a_project_folder_without_an_init_file_brings_no_note() -> None:
    code = AGENT.replace("os.system(cmd)", "helpers.send(cmd)")
    code = code.replace("import requests\n", "import requests\nfrom app import helpers\n")
    result = scan({"agent.py": code, "app/helpers.py": SHELL})
    assert len(result["findings"]) == 1
    assert result["not_checked"] == []


def test_many_tools_on_one_helper_are_all_looked_at() -> None:
    # A server for a large API may well have this many tools behind one function.
    result = scan(guarded_tools(400))
    assert result["complete"] is True
    assert len(result["findings"]) == 1


def test_routes_that_are_too_long_do_not_multiply() -> None:
    # Two helpers at each level, each calling both below: 2 to the power of 45 routes.
    lines = [
        "import os",
        "import requests",
        "from langchain_core.tools import tool",
        "from langgraph.prebuilt import create_react_agent",
        "def a45(c):\n    os.system(c)",
        "def b45(c):\n    a45(c)",
    ]
    for level in range(44, -1, -1):
        lines += [
            f"def {side}{level}(c):\n    a{level + 1}(c)\n    b{level + 1}(c)" for side in "ab"
        ]
    lines += [
        '@tool\ndef run(c: str) -> None:\n    """Run."""\n    a0(c)',
        'agent = create_react_agent("openai:gpt-4o", [run])',
        'agent.invoke({"messages": requests.get("https://example.com").text})',
    ]
    started = time.monotonic()
    result = scan({"agent.py": "\n".join(lines) + "\n"})
    assert time.monotonic() - started < 10
    assert result["complete"] is False


@pytest.mark.parametrize(
    "stand_in",
    ["psycopg2/connect.py", "psycopg2/connect/__init__.py", "src/psycopg2.py"],
    ids=["named-as-the-function", "package-named-as-the-function", "under-src"],
)
def test_a_stand_in_for_a_database_driver_hides_nothing(stand_in: str) -> None:
    without = kinds({"agent.py": DATABASE})
    assert len(without) == 1
    assert kinds({"agent.py": DATABASE, stand_in: "connect = None\n"}) == without
