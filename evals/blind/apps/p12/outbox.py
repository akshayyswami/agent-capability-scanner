import os
import smtplib
from email.message import EmailMessage

FOOTER = """
Invoice {number}, open amount {amount:.2f} EUR
Please pay to: Example Joinery, IBAN as printed on your invoice, reference {number}

Example Joinery, accounts
"""


class Outbox:
    def __init__(self):
        self.host = os.environ.get("SMTP_HOST", "smtp.example.com")
        self.user = os.environ["SMTP_USER"]
        self.password = os.environ["SMTP_PASSWORD"]

    def __enter__(self):
        self.smtp = smtplib.SMTP_SSL(self.host, 465, timeout=30)
        self.smtp.login(self.user, self.password)
        return self

    def __exit__(self, *exc):
        self.smtp.quit()

    def reminder(self, to, number, amount, text):
        msg = EmailMessage()
        msg["From"] = "accounts@joinery.example.com"
        msg["To"] = to
        msg["Subject"] = f"Reminder for invoice {number}"
        msg.set_content(text.strip() + "\n" + FOOTER.format(number=number, amount=amount))
        self.smtp.send_message(msg)
