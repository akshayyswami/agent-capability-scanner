"""Tool-shaped code that nothing registers is listed, once, and never as a finding."""

from __future__ import annotations

import json
import re
import textwrap
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from agent_capability_scanner.adapters.files import read_project
from agent_capability_scanner.cli import app
from agent_capability_scanner.core import unregistered
from agent_capability_scanner.core.report import markdown
from agent_capability_scanner.core.sarif import sarif
from agent_capability_scanner.core.scan import scan
from agent_capability_scanner.core.unregistered import KIND

runner = CliRunner()
APPS = Path(__file__).parents[2] / "evals" / "fixtures" / "apps"

WRITES = """
from pathlib import Path

def write(path, text):
    Path(path).write_text(text)
"""


RUN = "    def run(self):\n        subprocess.run(['git', 'log'])\n"


def report(data: dict[str, Any]) -> str:
    return markdown(data, "0.1.0", "demo", {})


def listed(code: str, **more: str) -> list[dict[str, Any]]:
    """The entries about unregistered tools in the scan of a project of these files."""
    files = {"tools.py": textwrap.dedent(code), **{k: textwrap.dedent(v) for k, v in more.items()}}
    return [n for n in scan(files)["not_checked"] if n.get("kind") == KIND]


def names(entries: list[dict[str, Any]]) -> list[tuple[str, str]]:
    return [(e["tool"], e["shape"]) for e in entries]


# The shapes ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("imports", "decorator"),
    [
        ("from langchain_core.tools import tool", "@tool"),
        ("from langchain.tools import tool", "@tool"),
        ("from langchain_core import tools", "@tools.tool"),
        ("from anthropic import beta_tool", "@beta_tool"),
        ("from agents import function_tool", "@function_tool"),
        ("from agents import function_tool as ft", "@ft"),
        ("from crewai.tools import tool", '@tool("save")'),
        ("from smolagents import tool", "@tool"),
        ("from strands import tool", "@tool"),
        ("from semantic_kernel.functions import kernel_function", "@kernel_function"),
        ("from claude_agent_sdk import tool", '@tool("save", "Save", {"text": str})'),
    ],
)
def test_a_function_decorated_as_a_tool_is_listed(imports: str, decorator: str) -> None:
    code = f"""
        from pathlib import Path
        {imports}

        {decorator}
        def save(text: str) -> str:
            Path("out.txt").write_text(text)
            return "saved"
    """

    found = listed(code)

    assert names(found) == [("save", "decorator")]
    assert found[0]["file"] == "tools.py"
    assert found[0]["effects"][0]["api"] == "pathlib.Path.write_text"
    assert "can write a file" in found[0]["reason"]
    assert "no path to it was checked" in found[0]["reason"]


def test_a_decorator_of_the_project_with_the_name_of_a_tool_decorator_is_not_one() -> None:
    code = (
        """
        def tool(fn):
            return fn

        @tool
        def save(text):
            open("a.txt", "w").write(text)
    """
        + WRITES
    )

    assert listed(code) == []


def test_a_decorator_that_is_not_for_tools_is_not_one() -> None:
    code = """
        import functools
        from pathlib import Path

        @functools.cache
        def save(text):
            Path("a.txt").write_text(text)
    """

    assert listed(code) == []


@pytest.mark.parametrize(
    ("header", "why"),
    [
        ("class FileTool(Tool):", "it is based on Tool"),
        ("class FileTool(BaseTool):", "it is based on BaseTool"),
        ("class Exporter(StructuredTool):", "it is based on StructuredTool"),
    ],
)
def test_a_class_on_a_tool_base_is_listed(header: str, why: str) -> None:
    code = f"""
        from pathlib import Path
        from lib import Tool, BaseTool, StructuredTool

        {header}
            def run(self, text):
                Path("a.txt").write_text(text)
    """

    found = listed(code)

    assert [e["shape"] for e in found] == ["class"]
    assert why in found[0]["reason"]


def test_a_tool_base_of_the_project_is_followed() -> None:
    found = listed(
        """
        from base import Tool

        class Exporter(Tool):
            def run(self, text):
                open("a.txt", "w").write(text)
        """,
        **{
            "base.py": """
                class Tool:
                    def run(self, text):
                        raise NotImplementedError
            """
        },
    )

    assert names(found) == [("Exporter", "class")]


@pytest.mark.parametrize(
    "members",
    [
        'name = "git_log"\ninput_schema = {"type": "object"}',
        'name = "git_log"\nparameters = {}',
        'name = "git_log"\nargs_schema = None',
        'name = "git_log"\ndef to_params(self):\n    return {}',
    ],
)
def test_a_class_with_a_name_and_a_schema_is_listed(members: str) -> None:
    body = textwrap.indent(members, "    ")
    code = f"import subprocess\n\nclass GitLog:\n{body}\n{RUN}"

    assert names(listed(code)) == [("GitLog", "class")]


@pytest.mark.parametrize(
    "members",
    [
        'name = "release"\ndescription = "Write the release notes"',
        'description = "x"\ninput_schema = {}',
        "name = make_name()\ninput_schema = {}",
        "name = 3\ninput_schema = {}",
    ],
)
def test_a_class_without_both_a_text_name_and_a_schema_is_not_listed(members: str) -> None:
    body = textwrap.indent(members, "    ")
    code = f"import subprocess\n\ndef make_name():\n    return 'x'\n\nclass Notes:\n{body}\n{RUN}"

    assert listed(code) == []


def test_an_effect_in_a_helper_object_of_the_class_is_reached() -> None:
    found = listed(
        """
        import asyncio

        class Session:
            async def start(self):
                self.process = await asyncio.create_subprocess_shell("/bin/bash")

        class Bash:
            name = "bash"
            input_schema = {}

            def __init__(self):
                self.session = Session()

            async def __call__(self, command):
                await self.session.start()
        """
    )

    assert names(found) == [("Bash", "class")]
    assert found[0]["effects"][0]["function"] == "Session.start"


def test_a_tool_schema_with_no_model_call_lists_the_function_of_that_name() -> None:
    code = """
        import shutil

        TOOLS = [{"name": "delete_folder", "input_schema": {"type": "object"}}]

        def delete_folder(path):
            shutil.rmtree(path)

        def other(path):
            shutil.rmtree(path)
    """

    found = listed(code)

    assert names(found) == [("delete_folder", "schema")]
    assert "tools.py:4" in found[0]["reason"]


def test_a_tool_that_a_model_call_is_given_is_a_finding_not_an_entry() -> None:
    code = """
        from pathlib import Path
        from anthropic import Anthropic

        def save(path, text):
            Path(path).write_text(text)

        TOOLS = [{"name": "save", "input_schema": {"type": "object"}}]

        def main(text):
            reply = Anthropic().messages.create(
                model="m", max_tokens=10, tools=TOOLS,
                messages=[{"role": "user", "content": open("in.txt").read()}],
            )
            for block in reply.content:
                if block.type == "tool_use":
                    save(**block.input)
    """

    result = scan({"app.py": textwrap.dedent(code)})

    assert [f["category"] for f in result["findings"]] == ["action"]
    assert [n for n in result["not_checked"] if n.get("kind") == KIND] == []


def test_a_langchain_tool_given_to_an_agent_is_not_listed() -> None:
    code = """
        from pathlib import Path
        from langchain_core.tools import tool
        from langgraph.prebuilt import create_react_agent

        @tool
        def save(text: str) -> str:
            Path("a.txt").write_text(text)
            return "saved"

        agent = create_react_agent("anthropic:m", [save])
    """

    assert listed(code) == []


def test_a_tool_shape_with_no_effect_is_not_listed() -> None:
    code = """
        from langchain_core.tools import tool
        from base import Tool

        @tool
        def add(a: int, b: int) -> int:
            return a + b

        class SummaryTool(Tool):
            def run(self, text):
                return text[:10]
    """

    assert listed(code, **{"base.py": "class Tool:\n    pass\n"}) == []


def test_an_ordinary_helper_with_an_effect_is_not_listed() -> None:
    code = '''
        from pathlib import Path

        def write_report(path: str, text: str) -> str:
            """Write a report.

            Args:
                path: Where to write it.
                text: What to write.

            Returns:
                A status line.
            """
            Path(path).write_text(text)
            return "ok"

        class Store:
            name = "store"

            def put(self, text):
                Path("a.txt").write_text(text)
    '''

    assert listed(code) == []


def test_a_class_is_listed_once_with_all_its_effects() -> None:
    found = listed(
        """
        import shutil
        import subprocess
        from pathlib import Path
        from lib import Tool

        class Cleaner(Tool):
            def a(self):
                subprocess.run(["ls"])

            def b(self):
                shutil.rmtree("x")

            def c(self):
                Path("a").write_text("")

            def d(self):
                Path("b").unlink()
        """
    )

    assert len(found) == 1
    assert len(found[0]["effects"]) == 4
    assert found[0]["reason"].count("(") >= 4
    assert "1 more" in found[0]["reason"]


def test_two_tools_in_one_file_are_two_entries_in_line_order() -> None:
    code = """
        import subprocess
        from pathlib import Path
        from langchain_core.tools import tool

        @tool
        def run_command(command: str) -> str:
            return subprocess.run(command, shell=True, check=False).stdout

        @tool
        def save_note(path: str, text: str) -> str:
            Path(path).write_text(text)
            return "saved"
    """

    found = listed(code)

    assert names(found) == [("run_command", "decorator"), ("save_note", "decorator")]
    assert found[0]["line"] < found[1]["line"]


# What the entry changes, and what it leaves alone --------------------------------------------


def test_an_entry_is_not_a_finding_and_leaves_the_scan_complete() -> None:
    code = """
        from pathlib import Path
        from langchain_core.tools import tool

        @tool
        def save(text: str) -> str:
            Path("a.txt").write_text(text)
            return "saved"
    """

    result = scan({"tools.py": textwrap.dedent(code)})

    assert result["findings"] == []
    assert result["guarded"] == []
    assert result["complete"] is True


def test_the_pass_does_not_run_when_every_effect_is_reached(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail(*_: object) -> list[object]:
        raise AssertionError("the pass looked for tools although every effect was reached")

    for shape in ("_decorated", "_classes", "_schemas"):
        monkeypatch.setattr(unregistered, shape, fail)
    project = read_project(APPS / "app_01")

    result = scan(project.files, project.skipped)

    assert [n for n in result["not_checked"] if n.get("kind") == KIND] == []


def test_the_graph_command_does_not_show_unregistered_tools(tmp_path: Path) -> None:
    (tmp_path / "tools.py").write_text(
        textwrap.dedent(
            """
            from pathlib import Path
            from langchain_core.tools import tool

            @tool
            def save(text: str) -> str:
                Path("a.txt").write_text(text)
                return "saved"
            """
        )
    )

    graph = runner.invoke(app, ["graph", str(tmp_path)])
    checked = runner.invoke(app, ["scan", str(tmp_path)])

    assert graph.exit_code == 0
    assert KIND not in graph.stdout
    assert KIND in checked.stdout


def test_the_summary_line_counts_unregistered_tools_only_when_there_are_some(
    tmp_path: Path,
) -> None:
    (tmp_path / "util.py").write_text("def add(a, b):\n    return a + b\n")
    quiet = runner.invoke(app, ["scan", str(tmp_path)])
    (tmp_path / "tools.py").write_text(
        "from pathlib import Path\nfrom langchain_core.tools import tool\n\n"
        '@tool\ndef save(text: str) -> str:\n    Path("a.txt").write_text(text)\n    return "x"\n'
    )

    loud = runner.invoke(app, ["scan", str(tmp_path)])

    assert "unregistered" not in quiet.stderr
    assert loud.exit_code == 0
    assert loud.stderr.strip().endswith("not checked: 2, unregistered tools: 1")
    assert json.loads(loud.stdout)["complete"] is True


# Output formats ------------------------------------------------------------------------------


def with_a_tool() -> dict[str, Any]:
    code = """
        import subprocess
        from langchain_core.tools import tool

        @tool
        def run_command(command: str) -> str:
            return subprocess.run(command, shell=True, check=False).stdout
    """
    return scan({"tools.py": textwrap.dedent(code)})


def test_markdown_has_a_section_for_tools_that_nothing_registers() -> None:
    text = report(with_a_tool())

    assert "## Tools that nothing registers" in text
    assert "No findings. Look at what was not checked before reading this as safe." in text
    assert (
        "1 piece of code that looks like a tool and that no model call offers was not checked"
        in text
    )
    assert "run_command" in text
    # Shown once, not again in the generic list.
    assert text.count("function run_command looks like a tool") == 1
    assert "| 0 | 0 | 2 |" in text


def test_sarif_gives_the_entry_a_notification_of_its_own() -> None:
    run = sarif(with_a_tool(), "0.1.0")["runs"][0]

    descriptors = run["tool"]["driver"]["notifications"]
    notes = run["invocations"][0]["toolExecutionNotifications"]

    assert [d["id"] for d in descriptors] == ["not-checked", KIND]
    by_kind = {n["descriptor"]["id"]: n for n in notes}
    assert by_kind[KIND]["descriptor"]["index"] == 1
    assert by_kind["not-checked"]["descriptor"]["index"] == 0
    assert by_kind[KIND]["level"] == "warning"
    assert by_kind[KIND]["locations"][0]["physicalLocation"]["region"]["startLine"] == 6


def test_text_from_the_code_in_an_entry_cannot_add_a_link_to_a_sarif_message() -> None:
    data = with_a_tool()
    entry = next(n for n in data["not_checked"] if n.get("kind") == KIND)
    entry["reason"] = "function [a](http://evil.example) can run a command"

    run = sarif(data, "0.1.0")["runs"][0]

    notes = run["invocations"][0]["toolExecutionNotifications"]
    texts = [n["message"]["text"] for n in notes if n["descriptor"]["id"] == KIND]
    assert len(texts) == 1
    assert not re.search(r"(?<!\\)(?:\\\\)*\[", texts[0]), texts[0]
