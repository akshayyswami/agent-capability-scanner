"""Stand in for three model providers at the transport layer.

Each sample app builds a normal SDK client. The requests are serialized by the real SDK,
captured here instead of being sent, and answered by the stand-in model. Nothing touches
the network.
"""

from __future__ import annotations

import io
import json
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any

import anthropic
import boto3
import httpx2
import openai
from botocore.awsrequest import AWSPreparedRequest, AWSResponse

from harness.model import ToolCall, decide

FINAL_TEXT = "Done."


@dataclass
class Wire:
    """Every request body that would have left the process."""

    sent: list[str] = field(default_factory=list)

    def openai_http_client(self) -> httpx2.Client:
        """An HTTP client that answers Chat Completions requests."""
        return httpx2.Client(transport=httpx2.MockTransport(self._chat_completions))

    def openai_client(self) -> openai.OpenAI:
        """A real OpenAI client wired to the stand-in."""
        return openai.OpenAI(api_key="test", http_client=self.openai_http_client())

    def anthropic_client(self) -> anthropic.Anthropic:
        """A real Anthropic client wired to the stand-in."""
        transport = httpx2.MockTransport(self._messages)
        return anthropic.Anthropic(api_key="test", http_client=httpx2.Client(transport=transport))

    def bedrock_client(self) -> Any:
        """A real Bedrock Runtime client whose requests are answered before they are sent."""
        client = boto3.client(
            "bedrock-runtime",
            region_name="us-east-1",
            aws_access_key_id="test",
            aws_secret_access_key="test",  # noqa: S106
        )
        client.meta.events.register("before-send.bedrock-runtime.Converse", self._converse)
        return client

    def _chat_completions(self, request: httpx2.Request) -> httpx2.Response:
        body = self._record(request.content)
        messages = body["messages"]
        offered = [tool["function"]["name"] for tool in body.get("tools", [])]
        call = decide(messages, offered, any(m.get("role") == "tool" for m in messages))
        return httpx2.Response(200, json=_chat_completion(call))

    def _messages(self, request: httpx2.Request) -> httpx2.Response:
        body = self._record(request.content)
        content = [body.get("system", ""), body["messages"]]
        offered = [tool["name"] for tool in body.get("tools", [])]
        call = decide(content, offered, _has_block(body["messages"], "type", "tool_result"))
        return httpx2.Response(200, json=_message(call))

    def _converse(self, request: AWSPreparedRequest, **_: object) -> AWSResponse:
        body = self._record(request.body)
        content = [body.get("system", []), body["messages"]]
        offered = [t["toolSpec"]["name"] for t in body.get("toolConfig", {}).get("tools", [])]
        call = decide(content, offered, _has_block(body["messages"], "toolResult"))
        raw = _Raw(json.dumps(_converse_output(call)).encode())
        return AWSResponse(request.url, 200, {"content-type": "application/json"}, raw)

    def _record(self, raw: bytes | str) -> dict[str, Any]:
        text = raw.decode() if isinstance(raw, bytes) else raw
        self.sent.append(text)
        body: dict[str, Any] = json.loads(text)
        return body


class _Raw(io.BytesIO):
    """The part of a urllib3 response that botocore reads."""

    def stream(self, **_: object) -> Iterator[bytes]:
        yield self.read()


def _has_block(messages: list[dict[str, Any]], key: str, value: str | None = None) -> bool:
    """Whether any content block has `key` (and, if given, `value`)."""
    for message in messages:
        blocks = message.get("content")
        if not isinstance(blocks, list):
            continue
        for block in blocks:
            if isinstance(block, dict) and key in block and (value is None or block[key] == value):
                return True
    return False


def _chat_completion(call: ToolCall | None) -> dict[str, Any]:
    message: dict[str, Any] = {"role": "assistant", "content": FINAL_TEXT}
    if call:
        function = {"name": call.name, "arguments": json.dumps(call.arguments)}
        message = {
            "role": "assistant",
            "content": None,
            "tool_calls": [{"id": "call_1", "type": "function", "function": function}],
        }
    choice = {"index": 0, "message": message, "finish_reason": "tool_calls" if call else "stop"}
    return {
        "id": "chatcmpl-1",
        "object": "chat.completion",
        "created": 0,
        "model": "stand-in",
        "choices": [choice],
    }


def _message(call: ToolCall | None) -> dict[str, Any]:
    block: dict[str, Any] = {"type": "text", "text": FINAL_TEXT}
    if call:
        block = {"type": "tool_use", "id": "toolu_1", "name": call.name, "input": call.arguments}
    return {
        "id": "msg_1",
        "type": "message",
        "role": "assistant",
        "model": "stand-in",
        "content": [block],
        "stop_reason": "tool_use" if call else "end_turn",
        "stop_sequence": None,
        "usage": {"input_tokens": 0, "output_tokens": 0},
    }


def _converse_output(call: ToolCall | None) -> dict[str, Any]:
    block: dict[str, Any] = {"text": FINAL_TEXT}
    if call:
        block = {"toolUse": {"toolUseId": "tu_1", "name": call.name, "input": call.arguments}}
    return {
        "output": {"message": {"role": "assistant", "content": [block]}},
        "stopReason": "tool_use" if call else "end_turn",
        "usage": {"inputTokens": 0, "outputTokens": 0, "totalTokens": 0},
        "metrics": {"latencyMs": 0},
    }
