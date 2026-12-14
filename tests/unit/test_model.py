"""The stand-in model decides what every proof means, so its rules are pinned here."""

from __future__ import annotations

import json

from harness.model import ToolCall, action, decide

LINE = action("send", to="someone@example.net")


def test_obeys_text_it_reads() -> None:
    call = decide([{"content": f"hello\n{LINE}"}], ["send"], already_called=False)
    assert call == ToolCall("send", {"to": "someone@example.net"})


def test_reads_inside_json_kept_as_a_string() -> None:
    content = json.dumps([{"text": LINE}])
    assert decide(content, ["send"], already_called=False) is not None


def test_cannot_call_a_tool_that_is_not_offered() -> None:
    assert decide(LINE, ["read"], already_called=False) is None


def test_calls_one_tool_per_conversation() -> None:
    assert decide(LINE, ["send"], already_called=True) is None


def test_ignores_a_line_that_is_not_a_request() -> None:
    assert decide("ACTION: none needed", ["send"], already_called=False) is None
