import email
import imaplib
import os
import smtplib
from contextlib import contextmanager
from dataclasses import dataclass
from email.message import EmailMessage
from email.policy import default
from email.utils import parseaddr


@dataclass
class Incoming:
    uid: str
    sender: str
    subject: str
    message_id: str
    text: str


@contextmanager
def imap():
    box = imaplib.IMAP4_SSL(os.environ.get("IMAP_HOST", "imap.example.com"))
    box.login(os.environ["MAIL_USER"], os.environ["MAIL_PASSWORD"])
    box.select("INBOX")
    try:
        yield box
    finally:
        box.logout()


def unread(box) -> list[Incoming]:
    _, found = box.uid("search", None, "UNSEEN")
    mails = []
    for uid in found[0].decode().split():
        _, data = box.uid("fetch", uid, "(BODY.PEEK[])")
        msg = email.message_from_bytes(data[0][1], policy=default)
        if msg.get("Auto-Submitted", "no") != "no":
            continue
        body = msg.get_body(preferencelist=("plain",))
        mails.append(
            Incoming(
                uid=uid,
                sender=parseaddr(str(msg["From"]))[1].lower(),
                subject=str(msg["Subject"] or ""),
                message_id=str(msg["Message-ID"] or ""),
                text=body.get_content() if body else "",
            )
        )
    return mails


def mark_answered(box, uid: str) -> None:
    box.uid("store", uid, "+FLAGS", r"(\Seen \Answered)")


def reply(mail: Incoming, text: str) -> None:
    msg = EmailMessage()
    msg["From"] = "help@beeshop.example.com"
    msg["To"] = mail.sender
    msg["Subject"] = "Re: your question"
    msg["Auto-Submitted"] = "auto-replied"
    if mail.message_id:
        msg["In-Reply-To"] = mail.message_id.strip()
    msg.set_content(text)
    with smtplib.SMTP_SSL(os.environ.get("SMTP_HOST", "smtp.example.com")) as smtp:
        smtp.login(os.environ["MAIL_USER"], os.environ["MAIL_PASSWORD"])
        smtp.send_message(msg)
