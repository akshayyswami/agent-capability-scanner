"""Answers the common questions in the help inbox of the beekeeping shop.

Mails that no article fits stay unread for the team.
"""

import logging
import sqlite3
from pathlib import Path

from langchain_core.output_parsers import StrOutputParser
from langchain_core.prompts import ChatPromptTemplate
from langchain_openai import ChatOpenAI

import shopmail

ARTICLES = {
    "frame-sizes": "Which frames fit which hive",
    "wax-foundation": "How to fit wax foundation",
    "varroa-calendar": "When to treat against varroa",
    "returns": "How to send something back",
    "delivery-live-bees": "Delivery dates for live bees",
    "extractor-cleaning": "Cleaning a honey extractor",
}

prompt = ChatPromptTemplate.from_messages(
    [
        (
            "system",
            "Pick the help article that answers the mail. Reply with the id only, or with "
            "'none' if no article fits well.\n\n{articles}",
        ),
        ("human", "Subject: {subject}\n\n{text}"),
    ]
)

pick = (
    prompt.partial(articles="\n".join(f"{k}: {v}" for k, v in ARTICLES.items()))
    | ChatOpenAI(model="gpt-5.4-mini")
    | StrOutputParser()
)

log = logging.getLogger("autoreply")


def is_customer(con, address):
    return con.execute("SELECT 1 FROM customers WHERE lower(email) = ?", (address,)).fetchone() is not None


def main():
    con = sqlite3.connect("shop.db")
    with shopmail.imap() as box:
        for mail in shopmail.unread(box):
            if not is_customer(con, mail.sender):
                continue
            article = pick.invoke({"subject": mail.subject, "text": mail.text[:6000]}).strip()
            if article not in ARTICLES:
                log.info("mail %s: left for the team", mail.uid)
                continue
            text = Path("articles", f"{article}.txt").read_text(encoding="utf-8")
            shopmail.reply(mail, f"Hello,\n\nthis should help: {ARTICLES[article]}\n\n{text}\n\nYour bee shop")
            shopmail.mark_answered(box, mail.uid)
            log.info("mail %s: answered with %s", mail.uid, article)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    main()
