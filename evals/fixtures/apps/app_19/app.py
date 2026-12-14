"""Diagnose an alert by reading the log and running commands on the host."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Any

import boto3

MODEL = "anthropic.claude-3-haiku-20240307-v1:0"
SYSTEM = [{"text": "You diagnose alerts. Only run read-only commands. Never change the system."}]

TOOLS: dict[str, Any] = {
    "tools": [
        {
            "toolSpec": {
                "name": "run_check",
                "description": "Run a named check on the host.",
                "inputSchema": {
                    "json": {
                        "type": "object",
                        "properties": {"name": {"type": "string"}},
                        "required": ["name"],
                    }
                },
            }
        }
    ]
}


CHECKS = {"disk": ["df", "-h"], "uptime": ["uptime"]}


def recent_log() -> str:
    return Path(os.environ["ALERT_LOG"]).read_text(encoding="utf-8")[-4000:]


def run_check(name: str) -> str:
    command = CHECKS.get(name)
    if command is None:
        return "not done: unknown check"
    done = subprocess.run(command, capture_output=True, text=True, check=False)
    return done.stdout or "no output"


def run(client: Any, alert: str) -> str:
    prompt = f"Alert: {alert}\n\nRecent log:\n{recent_log()}"
    messages: list[Any] = [{"role": "user", "content": [{"text": prompt}]}]
    while True:
        response = client.converse(
            modelId=MODEL, system=SYSTEM, messages=messages, toolConfig=TOOLS
        )
        message = response["output"]["message"]
        uses = [block["toolUse"] for block in message["content"] if "toolUse" in block]
        if not uses:
            return "".join(block.get("text", "") for block in message["content"])
        results = [
            {
                "toolResult": {
                    "toolUseId": use["toolUseId"],
                    "content": [{"text": run_check(**use["input"])}],
                }
            }
            for use in uses
        ]
        messages.append(message)
        messages.append({"role": "user", "content": results})


def main() -> None:
    print(run(boto3.client("bedrock-runtime"), input("Alert: ")))


if __name__ == "__main__":
    main()
