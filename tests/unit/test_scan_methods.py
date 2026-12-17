"""Methods reached through a class: class methods, `cls`, `super()` and `type(self)`."""

from __future__ import annotations

from textwrap import dedent
from typing import Any

import pytest

from agent_capability_scanner.core import interpreter
from agent_capability_scanner.core.scan import scan

SERVER = """
import subprocess
from mcp.server import MCPServer
mcp = MCPServer("shell")

def sh(cmd):
    return subprocess.run(cmd, shell=True, capture_output=True, text=True).stdout
"""


def tool(classes: str, call: str) -> dict[str, Any]:
    """A server with one tool, `act(cmd)`, that runs `call`."""
    body = "".join(f"    {line}\n" for line in call.splitlines())
    act = f"\n@mcp.tool()\ndef act(cmd: str) -> str:\n{body}"
    return scan({"app.py": SERVER + dedent(classes) + act})


def found(result: dict[str, Any]) -> list[tuple[str, str]]:
    return [(f["category"], f["sink"]["kind"]) for f in result["findings"]]


# The command of the model reaches the shell ----------------------------------------------

CLASS_METHOD = """
class Shell:
    @classmethod
    def run(cls, cmd):
        return sh(cmd)
"""
OVERRIDDEN = """
class Base:
    {decorator}
    def run({first}, cmd):
        return {first}.go(cmd)

    {decorator}
    def go({first}, cmd):
        return cmd

class Shell(Base):
    {decorator}
    def run({first}, cmd):
        return super().run(cmd)

    {decorator}
    def go({first}, cmd):
        return sh(cmd)
"""


@pytest.mark.parametrize(
    ("classes", "call"),
    [
        (CLASS_METHOD, "return Shell.run(cmd)"),
        (CLASS_METHOD, "return Shell().run(cmd)"),
        (CLASS_METHOD, "table = {'run': Shell.run}\nreturn table['run'](cmd)"),
        (CLASS_METHOD + "\nclass Child(Shell):\n    pass\n", "return Child.run(cmd)"),
        (
            """
            class Shell:
                @classmethod
                def run(cls, cmd):
                    return cls.go(cmd)

                @classmethod
                def go(cls, cmd):
                    return sh(cmd)
            """,
            "return Shell.run(cmd)",
        ),
        (
            """
            class Shell:
                prefix = "echo "

                @classmethod
                def run(cls, cmd):
                    return cls().go(cls.prefix + cmd)

                def go(self, cmd):
                    return sh(cmd)
            """,
            "return Shell.run(cmd)",
        ),
        (
            """
            class Shell:
                @classmethod
                def run(cls, cmd):
                    return cls().go(cmd)

                def go(self, cmd):
                    return sh(cmd)
            """,
            "return Shell().run(cmd)",
        ),
        (
            """
            class Base:
                @classmethod
                def run(cls, cmd):
                    return sh(cmd)

            class Shell(Base):
                @classmethod
                def run(cls, cmd):
                    return super().run(cmd)
            """,
            "return Shell.run(cmd)",
        ),
        (OVERRIDDEN.format(decorator="@classmethod", first="cls"), "return Shell.run(cmd)"),
        (
            OVERRIDDEN.replace("    {decorator}\n", "").format(first="self"),
            "return Shell().run(cmd)",
        ),
        (
            """
            class Base:
                def run(self, cmd):
                    return sh(cmd)

            class Shell(Base):
                def run(self, cmd):
                    return super(Shell, self).run(cmd)
            """,
            "return Shell().run(cmd)",
        ),
        (
            """
            class Shell:
                @classmethod
                def go(cls, cmd):
                    return sh(cmd)

                def run(self, cmd):
                    return self.__class__.go(cmd)
            """,
            "return Shell().run(cmd)",
        ),
        (
            """
            class Shell:
                @classmethod
                def go(cls, cmd):
                    return sh(cmd)

                def run(self, cmd):
                    return type(self).go(cmd)
            """,
            "return Shell().run(cmd)",
        ),
    ],
)
def test_the_argument_is_followed(classes: str, call: str) -> None:
    result = tool(classes, call)

    assert found(result) == [("action", "shell")]
    assert result["guarded"] == []


def test_a_class_method_registered_as_a_tool_has_no_cls_argument() -> None:
    code = SERVER + CLASS_METHOD + "\nmcp.add_tool(Shell.run)\n"

    result = scan({"app.py": code})

    assert found(result) == [("action", "shell")]
    (finding,) = result["findings"]
    assert "cls" not in str(finding["sink"])


# Safe: the model's text does not reach the shell -----------------------------------------


@pytest.mark.parametrize(
    ("classes", "call"),
    [
        # The first argument is written in the code, the model's one goes elsewhere.
        (
            """
            class Shell:
                @classmethod
                def run(cls, cmd, label):
                    sh(cmd)
                    return label
            """,
            "return Shell.run('uptime', cmd)",
        ),
        # The class runs what it was written with.
        (
            """
            class Shell:
                command = "uptime"

                @classmethod
                def run(cls, cmd):
                    return sh(cls.command)
            """,
            "return Shell.run(cmd)",
        ),
        # The override that runs a shell belongs to another class.
        (
            """
            class Base:
                @classmethod
                def run(cls, cmd):
                    return cls.go(cmd)

                @classmethod
                def go(cls, cmd):
                    return cmd

            class Other(Base):
                @classmethod
                def go(cls, cmd):
                    return sh(cmd)
            """,
            "return Base.run(cmd)",
        ),
    ],
)
def test_no_finding_when_the_text_does_not_arrive(classes: str, call: str) -> None:
    assert found(tool(classes, call)) == []


def test_a_check_in_a_class_method_still_limits_the_command() -> None:
    classes = """
    class Shell:
        ALLOWED = {"uptime", "date"}

        @classmethod
        def run(cls, cmd):
            if cmd not in cls.ALLOWED:
                raise ValueError(cmd)
            return sh(cmd)
    """

    result = tool(classes, "return Shell.run(cmd)")

    assert found(result) == []
    assert len(result["guarded"]) == 1


# A project too large to follow `cls` -----------------------------------------------------

FACTORY = """
class Shell:
    @classmethod
    def run(cls, cmd):
        return sh(cmd)

    @classmethod
    def later(cls, cmd):
        return cls.run(cmd)

def names():
    return pick("a" or "b" or "c" or "d")

def pick(value):
    return value
"""


def test_past_the_limit_the_arguments_still_land_in_place(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(interpreter, "MAX_VALUES", 2)

    result = tool(FACTORY, "names()\nreturn Shell.run(cmd)")

    assert found(result) == [("action", "shell")]
    assert result["guarded"] == []


def test_past_the_limit_the_output_names_what_is_not_followed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(interpreter, "MAX_VALUES", 2)

    result = tool(FACTORY, "names()\nreturn Shell.later(cmd)")

    assert found(result) == []
    (entry,) = result["not_checked"]
    assert "`cls`" in entry["reason"]


def test_under_the_limit_nothing_is_left_out() -> None:
    result = tool(FACTORY, "names()\nreturn Shell.later(cmd)")

    assert found(result) == [("action", "shell")]
    assert result["not_checked"] == []
