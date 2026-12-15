"""Calls that lead back to themselves.

A variable keeps every value it ever had, so after `f = partial(f, x)` the partial seems to
hold itself. The analysis has to stop there, and still see what each argument gets.
"""

from __future__ import annotations

from typing import Any

import pytest

from agent_capability_scanner.core.interpreter import Interpreter, run_analysis
from agent_capability_scanner.core.project import Project
from agent_capability_scanner.core.values import Str, Taint, Values

HEAD = """
import asyncio
import functools
import subprocess
from functools import partial


def run(command, folder=None):
    subprocess.run(command, cwd=folder)


"""
TYPED = "typed"


def given(code: str) -> dict[str, set[str]]:
    """What each parameter of `run` gets: texts in the code, and TYPED for `input()`."""
    interp = run_analysis(Project({"app.py": HEAD + code}))
    assert interp.settled
    found: dict[str, set[str]] = {"command": set(), "folder": set()}
    for (qual, site, _), params in interp.params.items():
        if qual == "app:run" and site is not None:
            for name, values in params.items():
                found[name] |= {v.value for v in values if isinstance(v, Str)}
                if any(isinstance(v, Taint) and v.kind == "source" for v in values):
                    found[name].add(TYPED)
    return found


@pytest.mark.parametrize(
    "code",
    [
        # A function that is handed on with its arguments, as web frameworks do it.
        """
def later(func, *args):
    func = partial(func, *args)
    return func()

later(run, input())
""",
        """
async def later(func, *args):
    loop = asyncio.get_running_loop()
    func = partial(loop.run_in_executor, None, func)
    return await func(*args)

asyncio.run(later(run, input()))
""",
        "asyncio.to_thread(*[asyncio.to_thread, run, input()])",
        """
class Job:
    run = partial(run, input())
    run = partial(run)

Job.run()
""",
        """
class Job:
    def __call__(self, text):
        run(text)

job = Job()
Job.__call__ = job
job(input())
""",
    ],
    ids=["partial", "executor", "thread", "class body", "object"],
)
def test_a_call_that_leads_back_to_itself_ends(code: str) -> None:
    assert TYPED in given(code)["command"]


@pytest.mark.parametrize(
    "code",
    [
        "act = run\nfor word in ['ls', input()]:\n    act = partial(act, word)\nact()",
        "act = run\nwhile True:\n    act = partial(act, input())\n    act()",
        "def add(func, word):\n    return partial(func, word)\n\nadd(add(run, 'ls'), input())()",
        "def add(func, word):\n    func = partial(func, word)\n    return func\n\n"
        "add(add(run, 'ls'), input())()",
        "act = run\nword = None\nwhile True:\n    act = partial(act, folder=word)\n"
        "    act('ls')\n    word = input()",
        "act = run\nmore = None\nwhile True:\n    act = partial(act, **more)\n"
        "    act('ls')\n    more = {'folder': input()}",
        "one = two = run\nwhile True:\n    one = partial(two, 'ls')\n"
        "    two = partial(one, input())\n    two()",
    ],
    ids=["for", "while", "helper", "helper variable", "keyword", "dict", "taking turns"],
)
def test_a_partial_made_of_itself_gives_every_argument(code: str) -> None:
    """The second lap fills the second parameter."""
    assert TYPED in given(code)["folder"]


@pytest.mark.parametrize(
    "line", ["func = partial(func, '{}')", "func = partial(loop.run_in_executor, None, func)"]
)
def test_many_partials_of_one_variable_do_not_multiply_calls(
    line: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each can hold any of the others. There are thousands of ways through twelve of them."""
    calls = 0
    plain = Interpreter.call_other

    def counted(*args: Any) -> Values:
        nonlocal calls
        calls += 1
        return plain(*args)

    monkeypatch.setattr(Interpreter, "call_other", counted)
    lines = "".join(f"    {line.format(number)}\n" for number in range(12))
    start = "async def later(func, *args):\n    loop = asyncio.get_running_loop()\n"
    code = f"{start}{lines}    return await func(*args)\n\nasyncio.run(later(run, input()))"
    assert TYPED in given(code)["command"]
    assert calls < 2000
