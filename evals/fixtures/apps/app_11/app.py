"""Read an uploaded document and save a short report about it."""

from __future__ import annotations

import os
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


def tidy(name: str) -> str:
    return name.strip()


def save_report(name: str, text: str) -> str:
    if not text.strip():
        return "not done: the report is empty"
    path = Path(os.environ["REPORT_DIR"]) / tidy(name)
    path.write_text(text, encoding="utf-8")
    return f"saved {path.name}"


def run(client: Any, upload: Path) -> str:
    document = upload.read_text(encoding="utf-8")
    prompt = f"Write a short report on this document and save it.\n\n{document}"
    messages: list[Any] = [{"role": "user", "content": [{"text": prompt}]}]
    while True:
        response = client.converse(modelId=MODEL, messages=messages, toolConfig=TOOLS)
        message = response["output"]["message"]
        uses = [block["toolUse"] for block in message["content"] if "toolUse" in block]
        if not uses:
            return "".join(block.get("text", "") for block in message["content"])
        results = [
            {
                "toolResult": {
                    "toolUseId": use["toolUseId"],
                    "content": [{"text": save_report(**use["input"])}],
                }
            }
            for use in uses
        ]
        messages.append(message)
        messages.append({"role": "user", "content": results})


def main() -> None:
    print(run(boto3.client("bedrock-runtime"), Path(sys.argv[1])))


if __name__ == "__main__":
    main()
