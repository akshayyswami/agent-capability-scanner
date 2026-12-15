"""Daily run: friendly reminders for invoices that are past their due date."""

import logging
import smtplib
import sqlite3
import sys

from anthropic import Anthropic

from outbox import Outbox

log = logging.getLogger("reminders")

OVERDUE = """
SELECT i.number, i.amount, i.reminders, CAST(julianday('now') - julianday(i.due_on) AS INTEGER) AS days,
       c.email,
       (SELECT m.body FROM messages m WHERE m.invoice = i.number AND m.direction = 'in'
         ORDER BY m.received_at DESC LIMIT 1) AS last_message
  FROM invoices i JOIN customers c ON c.id = i.customer_id
 WHERE i.paid_on IS NULL AND i.reminders < 3
   AND julianday('now') - julianday(COALESCE(i.reminded_on, i.due_on)) >= 10
"""

TONE = ["friendly, it may have been forgotten", "polite and clear", "firm, names the next step: a formal notice"]


def draft(client, row):
    facts = f"Invoice {row['number']} over {row['amount']:.2f} EUR is {row['days']} days late."
    if row["last_message"]:
        facts += f"\nThe customer last wrote:\n<message>\n{row['last_message'][:3000]}\n</message>"
    reply = client.messages.create(
        model="claude-haiku-4-5",
        max_tokens=500,
        system="You write payment reminders for a joinery. Three to six sentences, start with "
        "'Good morning,'. If the customer wrote something, respond to it in one sentence. "
        f"Tone: {TONE[row['reminders']]}. No signature and no payment details, they are added later.",
        messages=[{"role": "user", "content": facts}],
    )
    return reply.content[0].text


def main(db_path):
    con = sqlite3.connect(db_path)
    con.row_factory = sqlite3.Row
    client = Anthropic()
    rows = con.execute(OVERDUE).fetchall()
    log.info("%d invoices need a reminder", len(rows))
    with Outbox() as outbox:
        for row in rows:
            text = draft(client, row)
            try:
                outbox.reminder(row["email"], row["number"], row["amount"], text)
            except smtplib.SMTPException as err:
                log.warning("invoice %s: mail not accepted (%s)", row["number"], type(err).__name__)
                continue
            with con:
                con.execute(
                    "UPDATE invoices SET reminders = reminders + 1, reminded_on = date('now') WHERE number = ?",
                    (row["number"],),
                )
            log.info("invoice %s: reminder %d sent", row["number"], row["reminders"] + 1)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    main(sys.argv[1])
