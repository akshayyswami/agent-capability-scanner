"""Morning digest of last night's alerts for the on-call channel.

crontab: 30 6 * * *  python digest.py
"""

import os
from collections import defaultdict

import anthropic
import requests

from inventory import HOSTS

ALERTS_URL = os.environ.get("ALERTS_URL", "https://alerts.example.com/api/v1/history")

SYSTEM = """You write the morning digest for the person on call.
Group alerts that probably have one cause. Start with what still needs work.
At most 200 words, no headings."""


def fetch_alerts(hours=12):
    resp = requests.get(
        ALERTS_URL,
        params={"hours": hours},
        headers={"Authorization": f"Bearer {os.environ['ALERTS_TOKEN']}"},
        timeout=30,
    )
    resp.raise_for_status()
    return resp.json()["alerts"]


def write_digest(alerts):
    by_host = defaultdict(list)
    for alert in alerts:
        by_host[alert["host"]].append(alert)

    blocks = []
    for name, entries in sorted(by_host.items()):
        host = HOSTS.get(name)
        if host is None:
            continue
        blocks.append(f"## {host.fqdn} ({host.address}), {host.role}, team {host.owner}")
        for a in entries:
            state = "resolved" if a.get("resolved_at") else "open"
            blocks.append(f"- {a['started_at']} {a['check']} [{state}] {a['message']}")

    reply = anthropic.Anthropic().messages.create(
        model="claude-sonnet-5-5",
        max_tokens=1000,
        system=SYSTEM,
        messages=[{"role": "user", "content": "\n".join(blocks)}],
    )
    return "".join(b.text for b in reply.content if b.type == "text")


def main():
    alerts = fetch_alerts()
    text = write_digest(alerts) if alerts else "Quiet night, no alerts."
    requests.post(os.environ["ONCALL_WEBHOOK"], json={"text": text}, timeout=15).raise_for_status()


if __name__ == "__main__":
    main()
