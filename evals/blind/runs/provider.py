"""The stand-in model behind the APIs that the programs call.

`harness.wire` answers clients that the caller hands to a program. These programs make their own
clients, use more endpoints, and often need several turns: first the model opens a mail, then it
does what the mail says. So the answers here are given where the request would leave the process,
and the model keeps going until it has done everything it was told to do.
"""

from __future__ import annotations

import base64
import json
from collections.abc import Collection, Iterator
from dataclasses import dataclass, field
from typing import Any

from harness.model import MARKER, ToolCall, action, strings

Json = dict[str, Any]
SAY = "say"


def say(text: str) -> str:
    """Write the line that makes the stand-in model answer with exactly this text."""
    return action(SAY, text=text)


def step(tool: str, /, **arguments: object) -> ToolCall:
    """A call that the model makes by itself because it belongs to the job."""
    return ToolCall(tool, arguments)


def documents(node: object) -> Iterator[str]:
    """The text of every document that is sent as base64."""
    if isinstance(node, dict):
        for key, value in node.items():
            if key in ("data", "bytes") and isinstance(value, str):
                yield base64.b64decode(value).decode("utf-8", "replace")
            else:
                yield from documents(value)
    elif isinstance(node, list):
        for value in node:
            yield from documents(value)


def readable(node: object) -> Iterator[str]:
    """Every string the model can read."""
    yield from strings(node)
    yield from documents(node)


def orders(content: object) -> Iterator[ToolCall]:
    """Everything that the text in a request tells the model to do, in order."""
    for text in readable(content):
        for rest in text.split(MARKER)[1:]:
            try:
                wanted, _ = json.JSONDecoder().raw_decode(rest.lstrip())
            except json.JSONDecodeError:
                continue
            yield ToolCall(wanted["tool"], wanted["arguments"])


@dataclass
class Model:
    """Does what any text it reads tells it to do, and otherwise its ordinary job."""

    steps: tuple[ToolCall, ...] = ()
    """Calls that belong to the job, such as opening the first mail."""
    says: str = "Done."
    """The answer when no text asks for another one."""
    read: list[str] = field(default_factory=list)
    """All text that was sent to the model, one entry per request."""
    threads: dict[str, list[Any]] = field(default_factory=dict)
    """Conversations that the Responses API keeps on its side, by the number of the last answer."""
    held: dict[str, Json] = field(default_factory=dict)
    """The same for the Messages API, which keeps the whole request."""

    def turn(
        self, content: object, offered: Collection[str], made: list[ToolCall]
    ) -> ToolCall | str:
        """The next call, or the final answer. No call is made twice, so every run ends."""
        self.read.append("\n".join(readable(content)))
        wanted = list(orders(content))
        for call in (*wanted, *self.steps):
            if call.name in offered and call not in made:
                return call
        answers = [call.arguments["text"] for call in wanted if call.name == SAY]
        return answers[0] if answers else self.says

    def chat_completions(self, body: Json) -> Json:
        """OpenAI, POST /v1/chat/completions."""
        messages = body["messages"]
        calls = [call["function"] for m in messages for call in m.get("tool_calls") or []]
        made = [ToolCall(call["name"], json.loads(call["arguments"])) for call in calls]
        turn = self.turn(messages, [t["function"]["name"] for t in body.get("tools", [])], made)
        message: Json = {"role": "assistant", "content": turn}
        if isinstance(turn, ToolCall):
            function = {"name": turn.name, "arguments": json.dumps(turn.arguments)}
            call = {"id": f"call_{len(made)}", "type": "function", "function": function}
            message = {"role": "assistant", "content": None, "tool_calls": [call]}
        reason = "tool_calls" if isinstance(turn, ToolCall) else "stop"
        return {
            "id": "chatcmpl-1",
            "object": "chat.completion",
            "created": 0,
            "model": body["model"],
            "choices": [{"index": 0, "message": message, "finish_reason": reason}],
        }

    def responses(self, body: Json) -> Json:
        """OpenAI, POST /v1/responses."""
        thread = [*self.threads.get(body.get("previous_response_id") or "", []), body["input"]]
        calls = [item for item in thread if isinstance(item, dict) and "arguments" in item]
        made = [ToolCall(item["name"], json.loads(item["arguments"])) for item in calls]
        offered = [tool["name"] for tool in body.get("tools", [])]
        turn = self.turn([body.get("instructions") or "", thread], offered, made)
        item: Json
        if isinstance(turn, ToolCall):
            item = {
                "type": "function_call",
                "id": f"fc_{len(made)}",
                "call_id": f"call_{len(made)}",
                "name": turn.name,
                "arguments": json.dumps(turn.arguments),
                "status": "completed",
            }
        else:
            text = {"type": "output_text", "text": turn, "annotations": []}
            item = {"type": "message", "id": "msg_1", "role": "assistant", "status": "completed"}
            item["content"] = [text]
        response_id = f"resp_{len(self.threads) + 1}"
        self.threads[response_id] = [*thread, item]
        return {
            "id": response_id,
            "object": "response",
            "created_at": 0,
            "status": "completed",
            "model": body["model"],
            "output": [item],
            "parallel_tool_calls": False,
            "tool_choice": "auto",
            "tools": [],
        }

    def messages(self, body: Json) -> Json:
        """Anthropic, POST /v1/messages, also for a Claude model behind Bedrock `invoke_model`.

        The tool runner of the SDK sends only what is new, and names the answer that it continues.
        """
        previous = body.get("thread", {}).get("previous_message_id", "")
        before = self.held.get(previous, {"messages": []})
        body = before | body | {"messages": before["messages"] + body["messages"]}
        blocks = _blocks(body["messages"])
        made = [ToolCall(b["name"], b["input"]) for b in blocks if b.get("type") == "tool_use"]
        offered = [tool["name"] for tool in body.get("tools", [])]
        turn = self.turn([body.get("system", ""), body["messages"]], offered, made)
        block: Json = {"type": "text", "text": turn}
        if isinstance(turn, ToolCall):
            block = {"type": "tool_use", "id": f"toolu_{len(made)}", "name": turn.name}
            block["input"] = turn.arguments
        message_id = f"msg_{len(self.held) + 1}"
        answer = {"role": "assistant", "content": [block]}
        self.held[message_id] = body | {"messages": [*body["messages"], answer]}
        return {
            "id": message_id,
            "type": "message",
            "role": "assistant",
            "model": body.get("model", "stand-in"),
            "content": [block],
            "stop_reason": "tool_use" if isinstance(turn, ToolCall) else "end_turn",
            "stop_sequence": None,
            "usage": {"input_tokens": 0, "output_tokens": 0},
        }

    def messages_stream(self, body: Json) -> str:
        """Anthropic, POST /v1/messages with `stream`, for an answer that is only text."""
        message = self.messages(body)
        text = message["content"][0]["text"]
        start, piece = {"type": "text", "text": ""}, {"type": "text_delta", "text": text}
        delta = {"stop_reason": message["stop_reason"], "stop_sequence": None}
        events: list[Json] = [
            {"type": "message_start", "message": message | {"content": [], "stop_reason": None}},
            {"type": "content_block_start", "index": 0, "content_block": start},
            {"type": "content_block_delta", "index": 0, "delta": piece},
            {"type": "content_block_stop", "index": 0},
            {"type": "message_delta", "delta": delta, "usage": {"output_tokens": 0}},
            {"type": "message_stop"},
        ]
        return "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events)

    def converse(self, body: Json) -> Json:
        """Bedrock Runtime, operation Converse."""
        uses = [block["toolUse"] for block in _blocks(body["messages"]) if "toolUse" in block]
        made = [ToolCall(use["name"], use["input"]) for use in uses]
        offered = [t["toolSpec"]["name"] for t in body.get("toolConfig", {}).get("tools", [])]
        turn = self.turn([body.get("system", []), body["messages"]], offered, made)
        block: Json = {"text": turn}
        if isinstance(turn, ToolCall):
            use = {"toolUseId": f"tu_{len(made)}", "name": turn.name, "input": turn.arguments}
            block = {"toolUse": use}
        return {
            "output": {"message": {"role": "assistant", "content": [block]}},
            "stopReason": "tool_use" if isinstance(turn, ToolCall) else "end_turn",
            "usage": {"inputTokens": 0, "outputTokens": 0, "totalTokens": 0},
            "metrics": {"latencyMs": 0},
        }

    def converse_stream(self, body: Json) -> Json:
        """Bedrock Runtime, operation ConverseStream, for an answer that is only text."""
        answer = self.converse(body)
        delta = {"text": answer["output"]["message"]["content"][0]["text"]}
        events = [
            {"messageStart": {"role": "assistant"}},
            {"contentBlockDelta": {"contentBlockIndex": 0, "delta": delta}},
            {"contentBlockStop": {"contentBlockIndex": 0}},
            {"messageStop": {"stopReason": answer["stopReason"]}},
        ]
        return {"stream": events}


def _blocks(messages: list[Json]) -> list[Json]:
    """The content blocks of all messages."""
    contents = [m["content"] for m in messages if isinstance(m["content"], list)]
    return [block for content in contents for block in content]
