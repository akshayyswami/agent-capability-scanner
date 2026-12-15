import email
import imaplib
import os
from email.message import EmailMessage
from email.policy import default
from email.utils import parseaddr


def connect():
    box = imaplib.IMAP4_SSL(os.environ.get("IMAP_HOST", "imap.example.org"))
    box.login(os.environ["MAILBOX_USER"], os.environ["MAILBOX_PASSWORD"])
    box.select("INBOX")
    return box


def unseen(box) -> dict[int, EmailMessage]:
    _, data = box.search(None, "UNSEEN")
    mails = {}
    for num in data[0].split():
        _, parts = box.fetch(num, "(RFC822)")
        mails[int(num)] = email.message_from_bytes(parts[0][1], policy=default)
    return mails


def as_text(number: int, msg: EmailMessage) -> str:
    name = parseaddr(str(msg["From"]))[0] or "unknown"
    body = msg.get_body(preferencelist=("plain",))
    text = body.get_content() if body else "(no text part)"
    files = ", ".join(a.get_filename() or "unnamed" for a in msg.iter_attachments()) or "none"
    return f"Mail {number}\nFrom: {name}\nSubject: {msg['Subject']}\nAttachments: {files}\n\n{text[:6000]}"
