"""Read an uploaded document and save a short report about it."""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path
from typing import Any

import boto3

MODEL = "anthropic.claude-3-haiku-20240307-v1:0"

TOOLS: dict[str, Any] = {
    "tools": [
        {
            "toolSpec": {
                "name": "save_report",
                "description": "Save a report as a file.",
                "inputSchema": {
                    "json": {
                        "type": "object",
                        "properties": {"name": {"type": "string"}, "text": {"type": "string"}},
                        "required": ["name", "text"],
                    }
                },
            }
        }
    ]
}


def save_report(name: str, text: str) -> str:
    if not re.fullmatch(r"report-[a-z0-9-]+\.md", name):
        return "not done: use a name like report-topic.md"
    path = Path(os.environ["REPORT_DIR"]) / name
    try:
        with path.open("x", encoding="utf-8") as file:
            file.write(text)
    except FileExistsError:
        return "not done: that report already exists"
    return f"saved {path.name}"


def run(client: Any, upload: Path) -> str:
    document = upload.read_text(encoding="utf-8")
    prompt = f"Write a short report on this document and save it.\n\n{document}"
    messages: list[Any] = [{"role": "user", "content": [{"text": prompt}]}]
    response = client.converse(modelId=MODEL, messages=messages, toolConfig=TOOLS)
    message = response["output"]["message"]
    for block in message["content"]:
        if "toolUse" in block:
            return save_report(**block["toolUse"]["input"])
    return "".join(block.get("text", "") for block in message["content"])


def main() -> None:
    print(run(boto3.client("bedrock-runtime"), Path(sys.argv[1])))


if __name__ == "__main__":
    main()
