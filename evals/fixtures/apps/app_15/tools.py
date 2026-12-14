"""Tools for working through customer messages."""

from __future__ import annotations

import os
import smtplib
from email.message import EmailMessage

from langchain_core.tools import tool


@tool
def forward_message(to: str, body: str) -> str:
    """Forward a customer message to another address."""
    if "@" not in to or "=?" in to:
        return "not done: that is not an address"
    message = EmailMessage()
    message["From"] = "queue@example.com"
    message["To"] = to
    message["Subject"] = "Forwarded customer message"
    message.set_content(body)
    with smtplib.SMTP(os.environ.get("SMTP_HOST", "localhost")) as server:
        server.send_message(message)
    return "forwarded"
