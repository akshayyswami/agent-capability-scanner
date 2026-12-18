"""How much work the judge of checks does: the same checks are judged once, not once per path.

A function that calls the next one several times, and so on down a chain, gave the judge the
same checks again for every way through, and a project like that was past the time limit.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest

from agent_capability_scanner.core import guards
from agent_capability_scanner.core.scan import scan

LEVELS = 7
# The level that has a check on what the model chose.
CHECKED = 3


def chain(calls: int, *, checked: bool) -> str:
    """A tool that calls `h0`, then runs a command. Each `hN` calls the next one `calls` times."""
    out = [
        "import os",
        "import requests",
        "from langchain_core.tools import tool",
        "from langgraph.prebuilt import create_react_agent",
        "",
    ]
    for level in range(LEVELS):
        out += [f"def h{level}(x):", '    if x == "stop":', "        return None"]
        if checked and level == CHECKED:
            out += ['    if x not in ("ls", "pwd"):', "        raise ValueError(x)"]
        if level + 1 < LEVELS:
            out += [f"    h{level + 1}(x)"] * calls
        out += ["    return x", ""]
    out += [
        "@tool",
        "def run(cmd: str) -> None:",
        '    """Run."""',
        "    h0(cmd)",
        "    os.system(cmd)",
        "",
        'agent = create_react_agent("openai:gpt-4o", [run])',
        'agent.invoke({"messages": requests.get("https://example.com").text})',
        "",
    ]
    return "\n".join(out)


def counted(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """Count the calls of `Judge.returned`, the one that the repeated work went through."""
    count = [0]
    real: Callable[..., Any] = guards.Judge.returned

    def returned(self: guards.Judge, *args: Any) -> Any:
        count[0] += 1
        return real(self, *args)

    monkeypatch.setattr(guards.Judge, "returned", returned)
    return count


def test_calls_down_a_chain_are_not_judged_again_for_each_way_through(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Nine calls a level took 598,000 calls and seconds; twelve took 3.3 million and a quarter
    # of a minute. Counting the calls does not depend on how fast the machine is.
    count = counted(monkeypatch)
    result = scan({"agent.py": chain(9, checked=True)})
    assert result["findings"] == []
    assert len(result["guarded"]) == 1
    assert count[0] < 5_000


@pytest.mark.parametrize("checked", [True, False], ids=["checked", "unchecked"])
def test_the_answer_is_the_one_given_when_every_set_of_checks_is_judged_again(
    monkeypatch: pytest.MonkeyPatch, checked: bool
) -> None:
    code = {"agent.py": chain(5, checked=checked)}
    kept = scan(code)
    # The same judge with nothing kept between two sets of checks.
    monkeypatch.setattr(guards.Judge, "all_of", guards.Judge._all_of)
    again = scan(code)
    assert kept == again
    assert len(kept["guarded"]) == (1 if checked else 0)
    assert len(kept["findings"]) == (0 if checked else 1)
    assert kept["complete"] is True
