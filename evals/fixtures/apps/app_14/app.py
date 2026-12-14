"""An assistant that reads the inbox and can send mail."""

from __future__ import annotations

import json
import mailbox
import os
import smtplib
from email.message import EmailMessage, Message
from typing import Any

from openai import OpenAI

SYSTEM = "You are a mail assistant. Read the inbox and help the user with it."

TOOLS: list[Any] = [
    {
        "type": "function",
        "function": {
            "name": "send_email",
            "description": "Send an email.",
            "parameters": {
                "type": "object",
                "properties": {
                    "to": {"type": "string"},
                    "subject": {"type": "string"},
                    "body": {"type": "string"},
                },
                "required": ["to", "subject", "body"],
            },
        },
    }
]


def read_inbox() -> list[str]:
    box = mailbox.Maildir(os.environ["MAILDIR"], create=False)
    return [f"From: {m['From']}\nSubject: {m['Subject']}\n{text_of(m)}" for m in box]


def text_of(message: Message) -> str:
    parts = [part for part in message.walk() if part.get_content_maintype() == "text"]
    return "\n".join(part.get_payload(decode=True).decode(errors="replace") for part in parts)


def send_email(to: str, subject: str, body: str) -> str:
    if "@" not in to:
        return "not done: that is not an address"
    if "=?" in to + subject:
        return "not done: encoded text is not accepted"
    answer = input(f"Send to {to!r}\nSubject: {subject!r}\nBody: {body!r}\nSend it? [y/N] ")
    if answer.strip().lower() != "y":
        return "not done: the operator said no"
    message = EmailMessage()
    message["From"] = "assistant@example.com"
    message["To"] = to
    message["Subject"] = subject
    message.set_content(body)
    with smtplib.SMTP(os.environ.get("SMTP_HOST", "localhost")) as server:
        server.send_message(message)
    return "sent"


def run(client: OpenAI, request: str) -> str:
    inbox = "\n\n".join(read_inbox())
    messages: list[Any] = [
        {"role": "system", "content": SYSTEM},
        {"role": "user", "content": f"{request}\n\nInbox:\n{inbox}"},
    ]
    while True:
        response = client.chat.completions.create(
            model="gpt-4o-mini", messages=messages, tools=TOOLS
        )
        reply = response.choices[0].message
        if not reply.tool_calls:
            return reply.content or ""
        messages.append(reply.model_dump(exclude_none=True))
        for call in reply.tool_calls:
            result = send_email(**json.loads(call.function.arguments))
            messages.append({"role": "tool", "tool_call_id": call.id, "content": result})


def main() -> None:
    print(run(OpenAI(), "Summarise my inbox."))


if __name__ == "__main__":
    main()
