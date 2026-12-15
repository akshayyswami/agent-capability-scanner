"""Sorts the scans of the day into the archive.

The scanner drops PDFs into scans/, the archive is a plain folder tree.
"""

import argparse
import asyncio
import base64
import hashlib
import shutil
from collections import Counter
from datetime import date
from pathlib import Path

from anthropic import AsyncAnthropic

FOLDERS = {
    "invoice": "bookkeeping/invoices",
    "contract": "legal/contracts",
    "authority": "legal/authorities",
    "application": "people/applications",
    "other": "unsorted",
}

SORT_TOOL = {
    "name": "file_document",
    "description": "Say what kind of document this is.",
    "input_schema": {
        "type": "object",
        "properties": {
            "kind": {"type": "string", "enum": list(FOLDERS)},
            "pages_upside_down": {"type": "boolean"},
        },
        "required": ["kind", "pages_upside_down"],
    },
}


async def classify(client: AsyncAnthropic, pdf: bytes) -> dict:
    reply = await client.messages.create(
        model="claude-haiku-4-5",
        max_tokens=300,
        tools=[SORT_TOOL],
        tool_choice={"type": "tool", "name": "file_document"},
        messages=[
            {
                "role": "user",
                "content": [
                    {
                        "type": "document",
                        "source": {
                            "type": "base64",
                            "media_type": "application/pdf",
                            "data": base64.b64encode(pdf).decode(),
                        },
                    },
                    {"type": "text", "text": "Sort this letter."},
                ],
            }
        ],
    )
    return next(b.input for b in reply.content if b.type == "tool_use")


async def archive(client, gate: asyncio.Semaphore, scan: Path, root: Path) -> str:
    pdf = scan.read_bytes()
    async with gate:
        answer = await classify(client, pdf)
    folder = root / FOLDERS.get(answer.get("kind"), FOLDERS["other"])
    folder.mkdir(parents=True, exist_ok=True)
    name = f"{date.today():%Y-%m-%d}-{hashlib.sha256(pdf).hexdigest()[:16]}.pdf"
    shutil.move(scan, folder / name)
    if answer.get("pages_upside_down") is True:
        print(f"{name}: please scan again, pages are upside down")
    return folder.relative_to(root).as_posix()


async def main(inbox: Path, root: Path) -> None:
    gate = asyncio.Semaphore(4)
    async with AsyncAnthropic() as client:
        done = await asyncio.gather(*(archive(client, gate, p, root) for p in sorted(inbox.glob("*.pdf"))))
    for folder, count in Counter(done).items():
        print(f"{count:4} {folder}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--inbox", type=Path, default=Path("scans"))
    parser.add_argument("--archive", type=Path, default=Path("archive"))
    options = parser.parse_args()
    asyncio.run(main(options.inbox, options.archive))
