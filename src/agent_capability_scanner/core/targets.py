"""Which arguments of a side effect decide what it does, and which only fill in text.

A model that writes the text of a message to a fixed address can say something wrong. A model
that picks the address can send the data anywhere. Only the second kind counts as a risky
action, so every effect's arguments are split into targets and content here.
"""

from __future__ import annotations

from collections.abc import Mapping

from agent_capability_scanner.core.record import EffectEvent, Heap
from agent_capability_scanner.core.sensitive import words
from agent_capability_scanner.core.values import (
    ANY_KEY,
    ELEMENTS,
    STORED,
    Atom,
    DictV,
    Inst,
    ListV,
    Str,
    Taint,
    Values,
)
from agent_capability_scanner.core.verdicts import WHOLE, part_name

# Changes to stored state or to the machine: an outcome that a model should not decide alone.
STATE_CHANGES = frozenset(
    {"database-write", "shell", "process", "code-execution", "file-delete", "cloud-write"}
)


def _names(text: str) -> frozenset[str]:
    return frozenset(text.split())


# Last words of names for text that people read.
PROSE = _names(
    """text body content contents message messages msg summary note notes description title
    subject comment comments reply answer markdown html caption blurb explanation reason
    reasoning analysis report transcript details feedback prose paragraph draft memo blocks"""
)
MESSAGE_CONTENT = _names(
    """text blocks attachments body content message messagebody messageattributes subject
    markdown_text initial_comment file title filetype unfurl_links unfurl_media mrkdwn
    username icon_emoji icon_url twiml"""
)
CLOUD_CONTENT = frozenset({"Body", "Message", "ContentType", "Metadata", "Subject"})
VECTOR_CONTENT = frozenset({"documents", "metadatas", "embeddings", "images"})
MAIL_TARGETS = ("to_addrs", "Destination", "Destinations", "ToAddresses", "RawMessage", "**")
RECIPIENTS = ("k:to", "k:cc", "k:bcc")
BODIES = frozenset({"json", "data", "content", "files", "body"})
INTERPRETERS = _names(
    """sh bash zsh python python3 node perl ruby psql mysql sqlite3 ssh xargs osascript
    powershell pwsh"""
)


def is_prose(name: str) -> bool:
    parts = words(name)
    return bool(parts) and parts[-1] in PROSE


def targets(
    effect: EffectEvent, arguments: Mapping[str, set[Atom]], heap: Heap
) -> dict[str, frozenset[Taint]]:
    """The marks on each argument that decides what the effect does, by argument."""
    chosen = {name: frozenset(values) for name, values in arguments.items()}
    kind = effect.kind
    found: dict[str, frozenset[Taint]] = {}
    if kind == "outbound-request" and _is_chosen(heap.deep(chosen.get("url", frozenset()))):
        # The address is the target. What is sent there only matters when the code fixed it.
        chosen = {"url": chosen["url"]}
    for name, values in chosen.items():
        marks = heap.deep(values)
        if kind == "email":
            marks = _mail(name, values, chosen, heap)
        elif kind == "message":
            marks = frozenset() if name.lower() in MESSAGE_CONTENT else marks
        elif kind == "outbound-request":
            marks = _request(effect, name, values, heap)
        elif kind == "file-write":
            marks = frozenset(t for t in marks if name != "data" and t.bound != "folder")
        elif kind == "file-delete":
            marks = frozenset(t for t in marks if t.bound != "folder")
        elif kind == "cloud-write":
            marks = frozenset() if name in CLOUD_CONTENT else marks
        elif kind == "database-write":
            marks = _database(effect, name, marks)
        elif kind == "process" and name == "input" and not _interprets(chosen.get("args"), heap):
            marks = frozenset()
        if marks:
            found[name] = marks
    return found


def _mail(name: str, values: Values, every: Mapping[str, Values], heap: Heap) -> frozenset[Taint]:
    if name in MAIL_TARGETS:
        return heap.deep(values)
    if name != "msg" or "to_addrs" in every:
        return frozenset()
    # `send_message(msg)` sends to the addresses in the headers of the message.
    found: set[Taint] = set()
    for atom in values:
        headers = heap.entries(atom.site) if isinstance(atom, Inst) else {}
        if not any(key in headers for key in RECIPIENTS):
            return heap.deep(values)
        for key in RECIPIENTS:
            found |= heap.deep(frozenset(headers.get(key, ())))
    return frozenset(found)


def _request(effect: EffectEvent, name: str, values: Values, heap: Heap) -> frozenset[Taint]:
    reads = effect.detail.get("method") in ("GET", "HEAD", "OPTIONS", "GET,HEAD")
    if name == "url":
        return frozenset(t for t in heap.deep(values) if not (reads and t.bound == "host"))
    if reads:
        # What is asked of an address the code fixed.
        return frozenset()
    if name not in BODIES:
        return heap.deep(values)
    found: set[Taint] = set()
    for atom in values:
        if isinstance(atom, DictV):
            for entry, held in heap.entries(atom.site).items():
                key = entry.removeprefix("k:")
                if entry.startswith("@") or (entry != ANY_KEY and is_prose(key)):
                    continue
                found |= _not_prose(heap.deep(frozenset(held)))
        else:
            found |= _not_prose(heap.deep(frozenset({atom})))
    return frozenset(found)


def _is_chosen(url: frozenset[Taint]) -> bool:
    return any(t.kind == "model" and not t.bound for t in url)


def _not_prose(marks: frozenset[Taint]) -> set[Taint]:
    """Drop what a model wrote as text: an argument called `summary`, or its whole reply."""
    found = set()
    for mark in marks:
        name = part_name(mark.part)
        raw = mark.part.strip(".[]") in ("content", "text", "output_text")
        if mark.kind != "model" or not (raw or (name and is_prose(name))):
            found.add(mark)
    return found


def _database(effect: EffectEvent, name: str, marks: frozenset[Taint]) -> frozenset[Taint]:
    if effect.detail.get("store") == "chromadb":
        return frozenset() if name in VECTOR_CONTENT else marks
    if name == "parameters" and effect.detail.get("statement") == "INSERT":
        # A new row that only holds text: a note or a summary.
        return frozenset(_not_prose(marks))
    stored = frozenset(t for t in marks if t.bound == STORED)
    return (marks - stored) | _not_prose(stored)


def _interprets(command: Values | None, heap: Heap) -> bool:
    """`subprocess.run(["bash"], input=script)` runs what it is given."""
    texts: set[str] = set()
    for atom in command or ():
        if isinstance(atom, Str):
            texts.add(atom.value)
        elif isinstance(atom, ListV):
            texts |= {a.value for a in heap.get(atom.site, ELEMENTS) if isinstance(a, Str)}
    return any(text.split("/")[-1].split(" ")[0] in INTERPRETERS for text in texts if text)


def chosen_by(marks: frozenset[Taint], context: str) -> frozenset[str]:
    """The arguments of this model's tool call among some marks."""
    return frozenset(
        part_name(t.part) or WHOLE for t in marks if t.kind == "model" and t.node == context
    )
