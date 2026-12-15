"""Chat bot for questions about the office: @facilities why is room 4.12 so cold?"""

import os
import re

import boto3
from slack_bolt import App
from slack_bolt.adapter.socket_mode import SocketModeHandler

from desk import COMPONENTS, FacilitiesDesk
from handbook import passages

app = App(token=os.environ["SLACK_BOT_TOKEN"])
desk = FacilitiesDesk()
bedrock = boto3.client("bedrock-runtime", region_name="eu-central-1")

TOOL_CONFIG = {
    "tools": [
        {
            "toolSpec": {
                "name": "open_request",
                "description": "Open a request with the facilities team when the handbook does not solve it.",
                "inputSchema": {
                    "json": {
                        "type": "object",
                        "properties": {
                            "category": {"type": "string", "enum": list(COMPONENTS)},
                            "summary": {"type": "string"},
                        },
                        "required": ["category", "summary"],
                    }
                },
            }
        }
    ]
}


def converse(messages, background):
    return bedrock.converse(
        modelId="amazon.nova-lite-v1:0",
        system=[
            {"text": "You help colleagues with questions about the office. Use the handbook passages."},
            {"text": background},
        ],
        messages=messages,
        toolConfig=TOOL_CONFIG,
    )


def answer(question: str, user: str) -> str:
    background = "\n---\n".join(passages(question))
    messages = [{"role": "user", "content": [{"text": question}]}]
    first = converse(messages, background)["output"]["message"]
    use = next((c["toolUse"] for c in first["content"] if "toolUse" in c), None)
    if use is None:
        return "".join(c.get("text", "") for c in first["content"])
    try:
        key = desk.open_request(use["input"]["category"], use["input"]["summary"], user)
    except (KeyError, ValueError):
        return "I could not open a request. Please write to the facilities team directly."
    return f"I opened request {key} for you, the facilities team will look at it."


@app.event("app_mention")
def on_mention(event, say):
    question = re.sub(r"<@\w+>", "", event["text"]).strip()
    say(text=answer(question, event["user"]), thread_ts=event.get("thread_ts", event["ts"]))


if __name__ == "__main__":
    SocketModeHandler(app, os.environ["SLACK_APP_TOKEN"]).start()
