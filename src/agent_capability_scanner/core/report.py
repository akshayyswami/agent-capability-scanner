"""Write scan results as a Markdown report with the capability graph.

Names, paths, sentences and reasons in the report come from the scanned code or from a
reviewer of it. None of them can add formatting, an image, HTML or a line to the graph, and a web
address is broken so that it does not become a link.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from typing import Any

from agent_capability_scanner.core.review import NOT_CONFIRMED, READ, REPRODUCED, Review
from agent_capability_scanner.core.unregistered import KIND as UNREGISTERED

# A graph with more paths than this cannot be read. The rest are counted.
UNFINISHED = (
    "**The scan did not finish.** It hit one of its own limits, so what it did not report"
    " was not all checked. See what was not checked."
)
MAX_DRAWN = 25
MAX_PLACES = 10
MAX_TOOLS = 50
MAX_LABEL = 80
UNGUARDED = "unguarded"
PROMPT_ONLY = "prompt-only"
LIMITED = "limited by code"
# The line into the side effect says what stands between the model and it.
ARROWS = {UNGUARDED: "==>", PROMPT_ONLY: "-->", LIMITED: "-.->"}
ORDER = (UNGUARDED, PROMPT_ONLY, LIMITED)


def markdown(
    result: Mapping[str, Any], version: str, scanned: str, reviews: Mapping[str, Review]
) -> str:
    """Convert the output of `scan`. `scanned` is the name of the scanned folder."""
    findings = result["findings"]
    actions = [f for f in findings if f["category"] == "action"]
    leaks = [f for f in findings if f["category"] != "action"]
    tools = [n for n in result["not_checked"] if n.get("kind") == UNREGISTERED]
    others = [n for n in result["not_checked"] if n.get("kind") != UNREGISTERED]
    out = [
        "# Agent capability report",
        "",
        f"Scanned {_code(scanned)} with agent-capability-scanner {version}.",
        "",
        "| Findings | Limited by code | Not checked |",
        "|---|---|---|",
        f"| {len(findings)} | {len(result['guarded'])} | {len(result['not_checked'])} |",
        "",
        _reviewed(findings, reviews),
    ]
    if not result["complete"]:
        out += ["", UNFINISHED]
    out += _graph([*actions, *result["guarded"]])
    if not findings:
        out += ["", "No findings. Look at what was not checked before reading this as safe."]
        if tools:
            one = len(tools) == 1
            out += [
                "",
                f"{len(tools)} {'piece' if one else 'pieces'} of code that"
                f" {'looks like a tool and' if one else 'look like tools and'} that no model call"
                f" offers {'was' if one else 'were'} not checked."
                f" {'It is' if one else 'They are'} listed below.",
            ]
    out += _actions(actions, reviews)
    out += _leaks(leaks, reviews)
    out += _limited(result["guarded"])
    out += _unregistered(tools)
    out += _not_checked(others)
    return "\n".join(out) + "\n"


def _reviewed(findings: list[Mapping[str, Any]], reviews: Mapping[str, Review]) -> str:
    if not reviews:
        return "No finding has been reviewed."
    doubted = sum(1 for review in reviews.values() if review.verdict == NOT_CONFIRMED)
    return (
        f"{len(reviews)} of {len(findings)} findings reviewed, {doubted} not confirmed."
        " A review does not remove a finding or change its class."
    )


def _graph(entries: list[Mapping[str, Any]]) -> list[str]:
    if not entries:
        return []
    ranked = sorted(entries, key=lambda e: ORDER.index(_class(e)))
    drawn, left = ranked[:MAX_DRAWN], len(ranked) - MAX_DRAWN
    nodes: dict[str, str] = {}
    lines: dict[tuple[str, str], str] = {}

    def node(key: str, kind: str, label: str, shape: tuple[str, str]) -> str:
        if key not in nodes:
            nodes[key] = f"{kind}{sum(1 for n in nodes.values() if n.startswith(kind))}"
            opened, closed = shape
            lines[(nodes[key], "")] = f'{nodes[key]}{opened}"{label}"{closed}'
        return nodes[key]

    for entry in drawn:
        sink = entry["sink"]
        context = entry["graph"]["context"]
        model = node(
            context, "m", _label("model", context.split(":", 1)[-1].rsplit(":", 1)[0]), ("[[", "]]")
        )
        for source in entry["sources"]:
            start = node(
                source["id"],
                "s",
                _label(source["kind"], f"{source['file']}:{source['line']}"),
                ("([", "])"),
            )
            lines[(start, model)] = f"{start} --> {model}"
        before = model
        if entry["tool"] is not None:
            before = node(entry["graph"]["tool"], "t", _label("tool", entry["tool"]), ("[", "]"))
            lines[(model, before)] = f"{model} --> {before}"
        end = node(
            entry["graph"]["effect"],
            "e",
            _label(sink["kind"], f"{sink['file']}:{sink['line']}"),
            ("[(", ")]"),
        )
        # The entries are ranked, so the first line to an effect is the least protected one.
        lines.setdefault((before, end), f"{before} {ARROWS[_class(entry)]}|{_class(entry)}| {end}")
    out = [
        "",
        "## Graph",
        "",
        "Thick line: unguarded. Thin line: only the prompt restricts it. Dotted: limited by code.",
        "",
        "```mermaid",
        "flowchart LR",
        *(f"    {line}" for line in lines.values()),
        "```",
    ]
    if left > 0:
        out += ["", f"{left} more paths are not drawn. All of them are listed below."]
    return out


def _actions(actions: list[Mapping[str, Any]], reviews: Mapping[str, Review]) -> list[str]:
    if not actions:
        return []
    out = ["", "## Actions"]
    ranked = sorted(actions, key=lambda e: ORDER.index(_class(e)))
    for number, finding in enumerate(ranked, start=1):
        sink = finding["sink"]
        subject = f"tool {finding['tool']}" if finding["tool"] else sink["function"]
        out += [
            "",
            f"### {number}. {_class(finding)}: {_text(subject)}, {sink['kind']}",
            "",
            f"Finding {_code(finding['id'])}. {_text(finding['message'])}",
            "",
            "| Step | Place | What happens |",
            "|---|---|---|",
            *(
                f"| {i} | {_place(step)} | {_text(step['what'])} |"
                for i, step in enumerate(finding["path"], start=1)
            ),
            "",
        ]
        chosen = "; ".join(
            f"{_text(name)} ({_text(', '.join(parts))})"
            for name, parts in finding["model_controls"].items()
        )
        if chosen:
            out.append(f"- The model chooses: {chosen}")
        for note in finding["checks_seen"]:
            out.append(f"- A check that does not limit it, {_place(note)}: {_text(note['what'])}")
        rule = finding["rule_in_prompt"]
        if rule:
            out.append(
                f'- The prompt asks ({_place(rule)}): "{_text(rule["text"])}"'
                " A sentence in a prompt is not a check."
            )
        out.append(f"- Review: {_review(reviews.get(finding['id']))}")
    return out


def _leaks(leaks: list[Mapping[str, Any]], reviews: Mapping[str, Review]) -> list[str]:
    if not leaks:
        return []
    return [
        "",
        "## Leaks",
        "",
        "| Finding | What | Path | Review |",
        "|---|---|---|---|",
        *(
            f"| {_code(f['id'])} | {_text(f['message'])} |"
            f" {' then '.join(_place(step) for step in f['path'])} |"
            f" {_review(reviews.get(f['id']))} |"
            for f in leaks
        ),
    ]


def _limited(guarded: list[Mapping[str, Any]]) -> list[str]:
    if not guarded:
        return []
    out = [
        "",
        "## Limited by code",
        "",
        "| Side effect | Place | What limits it |",
        "|---|---|---|",
    ]
    for entry in guarded:
        sink = entry["sink"]
        limits = "; ".join(f"{_place(note)} {_text(note['what'])}" for note in entry["limits"])
        out.append(f"| {sink['kind']} through {_code(sink['api'])} | {_place(sink)} | {limits} |")
    return out


def _unregistered(tools: list[Mapping[str, Any]]) -> list[str]:
    if not tools:
        return []
    out = [
        "",
        "## Tools that nothing registers",
        "",
        "Code that looks like a tool and can have a side effect, but that no model call or tool"
        " list the scanner reads offers. The scan has no path to it, so it is not a finding and"
        " not a clean result. If something outside this scan offers it to a model, check it by"
        " hand.",
        "",
    ]
    out += [f"- {_text(tool['reason'])}: {_place(tool)}" for tool in tools[:MAX_TOOLS]]
    if len(tools) > MAX_TOOLS:
        out.append(f"- {len(tools) - MAX_TOOLS} more are in the JSON output.")
    return out


def _not_checked(items: Iterable[Mapping[str, Any]]) -> list[str]:
    reasons: dict[str, list[str]] = {}
    for item in items:
        reasons.setdefault(item["reason"], []).append(_place(item))
    if not reasons:
        return []
    out = ["", "## Not checked", ""]
    for reason, places in sorted(reasons.items()):
        shown = ", ".join(places[:MAX_PLACES])
        if len(places) > MAX_PLACES:
            shown += f" and {len(places) - MAX_PLACES} more"
        count = f"{len(places)} places" if len(places) > 1 else "1 place"
        out.append(f"- {_text(reason)} ({count}): {shown}")
    return out


def _review(review: Review | None) -> str:
    if review is None:
        return "not reviewed"
    note = f" {_text(review.reason)}" if review.reason else ""
    if review.verdict == REPRODUCED:
        ran = f"the reviewer ran {_code(review.script)} (output in {_code(review.output)})"
        return f"{ran}.{note}" if note else ran
    if review.verdict == READ:
        return f"the reviewer read the code and the path holds.{note}"
    return f"not confirmed:{note}"


def _class(entry: Mapping[str, Any]) -> str:
    return str(entry.get("guard", LIMITED))


def _place(entry: Mapping[str, Any]) -> str:
    if not entry["file"]:
        return "the whole project"
    return _code(f"{entry['file']}:{entry['line']}" if entry["line"] else entry["file"])


def _text(text: str) -> str:
    """Text from the scanned code as plain text in a line of Markdown.

    What stands between two backticks is shown as code, where nothing else acts. That is only
    done when the backticks plainly come in pairs, each around something and apart from the next
    pair: otherwise a code span could end early and let the rest of the report act.
    """
    parts = _line(text).split("`")
    code, between = parts[1::2], parts[2:-1:2]
    if len(parts) % 2 == 0 or not all(c.strip() for c in code) or not all(between):
        return _plain(_line(text).replace("`", "'"))
    return "".join(_code(part) if i % 2 else _plain(part) for i, part in enumerate(parts))


def _plain(text: str) -> str:
    # `_` is left as it is: inside a name such as `API_KEY` it does not format anything.
    escaped = re.sub(r"([\\*\[\]<>|~#!&])", r"\\\1", text)
    # A bare address becomes a link by itself in GitHub's Markdown.
    return escaped.replace("://", ":\u200b//").replace("www.", "www\u200b.")


def _code(text: str) -> str:
    """Text as a code span. Inside one only the backtick and, in a table, the bar act."""
    # No backslash may stand before the one that escapes a bar, or a table ends the cell there.
    inner = re.sub(r"\\+(?=\|)", "", _line(text).replace("`", "'")).replace("|", "\\|")
    return f"`{inner}`" if inner else ""


def _label(kind: str, detail: str) -> str:
    """A label of a graph node. Entity codes keep every character inside the quotes."""
    text = _line(f"{kind}: {detail}")
    if len(text) > MAX_LABEL:
        text = text[: MAX_LABEL - 1] + "…"
    # `%%{` would be read as a setting of the graph, even inside quotes.
    codes = {"#": "#35;", "%": "#37;", '"': "#quot;", "<": "#lt;", ">": "#gt;", "&": "#amp;"}
    codes["\\"] = "#92;"
    return "".join(codes.get(c, "'" if c == "`" else c) for c in text)


def _line(text: str) -> str:
    """One line, without control characters."""
    return " ".join("".join(c if c.isprintable() else " " for c in str(text)).split())
