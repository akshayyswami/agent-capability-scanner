"""Takes alerts from the queue, works through the runbook on the machine and writes down the result."""

import json
import logging
import os
import subprocess

import boto3

from hosts import HOSTS, Host

log = logging.getLogger("runbook")

BLOCKED = ("rm -rf", "mkfs", "shutdown", "reboot", "dd if=")

TOOLS = {
    "tools": [
        {
            "toolSpec": {
                "name": "run",
                "description": "Run a shell command on the machine the alert is about and get its output.",
                "inputSchema": {
                    "json": {
                        "type": "object",
                        "properties": {"command": {"type": "string"}},
                        "required": ["command"],
                    }
                },
            }
        }
    ]
}


class RunbookAgent:
    model_id = "anthropic.claude-sonnet-4-6"

    def __init__(self, queue_url: str):
        self.queue_url = queue_url
        self.sqs = boto3.client("sqs", region_name="eu-central-1")
        self.bedrock = boto3.client("bedrock-runtime", region_name="eu-central-1")

    def run_on_host(self, host: Host, command: str) -> str:
        if any(word in command for word in BLOCKED):
            return "This command is blocked."
        done = subprocess.run(
            ["ssh", "-o", "BatchMode=yes", f"ops@{host.fqdn}", command],
            capture_output=True,
            text=True,
            timeout=120,
        )
        return (done.stdout + done.stderr)[-8000:] or f"exit code {done.returncode}"

    def handle(self, alert: dict) -> str:
        host = HOSTS[alert["host"]]
        task = (
            f"Alert on {host.fqdn} ({host.service}): {alert['title']}\n"
            f"Runbook: {host.runbook}\n\n"
            f"Last lines of the request log:\n{alert.get('log_tail', '')[-6000:]}"
        )
        messages = [{"role": "user", "content": [{"text": task}]}]
        for _ in range(15):
            response = self.bedrock.converse(
                modelId=self.model_id,
                system=[{"text": "You are on call. Find the cause, fix it, then say in short what you did."}],
                messages=messages,
                toolConfig=TOOLS,
            )
            message = response["output"]["message"]
            messages.append(message)
            if response["stopReason"] != "tool_use":
                return "".join(c.get("text", "") for c in message["content"])
            results = []
            for part in message["content"]:
                if "toolUse" in part:
                    use = part["toolUse"]
                    output = self.run_on_host(host, use["input"]["command"])
                    results.append(
                        {"toolResult": {"toolUseId": use["toolUseId"], "content": [{"text": output}]}}
                    )
            messages.append({"role": "user", "content": results})
        return "Stopped after 15 steps."

    def poll(self) -> None:
        while True:
            # long polling, an empty answer after 20 seconds is normal
            batch = self.sqs.receive_message(QueueUrl=self.queue_url, WaitTimeSeconds=20)
            for item in batch.get("Messages", []):
                alert = json.loads(item["Body"])
                if alert.get("host") in HOSTS:
                    outcome = self.handle(alert)
                    with open("outcomes.md", "a", encoding="utf-8") as fh:
                        fh.write(f"## {alert['title']}\n\n{outcome}\n\n")
                    log.info("alert %s done", alert.get("id"))
                self.sqs.delete_message(QueueUrl=self.queue_url, ReceiptHandle=item["ReceiptHandle"])


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    RunbookAgent(os.environ["ALERT_QUEUE_URL"]).poll()
