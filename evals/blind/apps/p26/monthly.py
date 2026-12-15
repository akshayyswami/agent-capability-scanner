"""Monthly summary of the comment cards of the open-air museum.

    FEEDBACK_DSN=... python monthly.py 2026-11
"""

import logging
import os
import sys
from datetime import date
from pathlib import Path

import anthropic

from feedback import load, write_contact_list

logging.basicConfig(filename="monthly.log", level=logging.INFO, format="%(asctime)s %(message)s")


def summarize(entries, month):
    cards = "\n".join(f"{e.rating}/5 | {' '.join(e.comment.split())}" for e in entries if e.comment)
    average = sum(e.rating for e in entries) / len(entries)
    with anthropic.Anthropic().messages.stream(
        model="claude-sonnet-5-5",
        max_tokens=1500,
        system="You summarize comment cards for the team of an open-air museum. What did people like, "
        "what annoyed them, what can be fixed this month? Quote sparingly.",
        messages=[
            {
                "role": "user",
                "content": f"{month:%B %Y}, {len(entries)} cards, average {average:.1f}\n\n{cards}",
            }
        ],
    ) as stream:
        for piece in stream.text_stream:
            print(piece, end="", flush=True)
        print()
        return stream.get_final_text()


def main(argument):
    month = date.fromisoformat(f"{argument}-01")
    entries = load(os.environ["FEEDBACK_DSN"], month)
    logging.info("%s: %d cards", argument, len(entries))
    if not entries:
        sys.exit("no cards for this month")
    out = Path("monthly") / argument
    out.mkdir(parents=True, exist_ok=True)
    (out / "summary.md").write_text(summarize(entries, month), encoding="utf-8")
    logging.info("%s: %d people want to hear from us", argument, write_contact_list(entries, out / "contact.csv"))


if __name__ == "__main__":
    main(sys.argv[1])
