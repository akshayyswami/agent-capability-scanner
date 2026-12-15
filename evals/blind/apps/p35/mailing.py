import os
import smtplib
import sqlite3
from email.message import EmailMessage

LISTS = {
    "singers": "SELECT email FROM people WHERE role = 'singer' AND left_on IS NULL",
    "friends": "SELECT email FROM people WHERE role = 'friend' AND newsletter = 1",
}


def addresses(list_name: str) -> list[str]:
    with sqlite3.connect(os.environ.get("CHOIR_DB", "choir.db")) as con:
        return [row[0] for row in con.execute(LISTS[list_name])]


def send(list_name: str, subject: str, body: str) -> int:
    sent = 0
    with smtplib.SMTP_SSL(os.environ.get("SMTP_HOST", "smtp.example.org")) as smtp:
        smtp.login(os.environ["SMTP_USER"], os.environ["SMTP_PASSWORD"])
        for address in addresses(list_name):
            msg = EmailMessage()
            msg["From"] = "Harbour Choir <news@choir.example.org>"
            msg["To"] = address
            msg["Subject"] = subject
            msg.set_content(body)
            smtp.send_message(msg)
            sent += 1
    return sent
