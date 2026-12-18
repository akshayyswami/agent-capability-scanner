"""Write scan results as SARIF 2.1.0, the format code scanning tools read."""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any
from urllib.parse import quote

from agent_capability_scanner.core.unregistered import KIND as UNREGISTERED

SCHEMA = "https://json.schemastore.org/sarif-2.1.0.json"
NAME = "agent-capability-scanner"
HOME = "https://github.com/akshayyswami/agent-capability-scanner"
ROOT = "%SRCROOT%"
# Changes when the way `id` is computed changes, so old alerts are not matched by accident.
FINGERPRINT = "capabilityPath/v1"

# (name, title, help, level, rank from 0 to 10 in the scale GitHub uses for severity)
KINDS = {
    "action": (
        "UntrustedTextToAction",
        "Text from outside can make the agent act",
        "Text that somebody else wrote reaches a model that can trigger this side effect, and no"
        " check in the code limits what the model asks for. Ask a person first, allow only known"
        " targets, or take the target out of the model's hands.",
        "error",
        "8.8",
    ),
    "secret": ("Secret", "A key or password", "Keys and passwords", "error", "7.5"),
    "pii": ("PersonalData", "Personal data", "Personal data", "warning", "6.5"),
    "hostname": ("Hostname", "An internal host name", "Internal host names", "warning", "4.3"),
    "ip": ("IpAddress", "An internal IP address", "Internal IP addresses", "warning", "4.3"),
}
SINKS = {
    "prompt": ("InPrompt", "goes into a prompt", "should not be sent to a model provider"),
    "log": ("InLog", "goes into a log", "should not be written to a log"),
}


def rules() -> list[dict[str, Any]]:
    """One rule per category, in a fixed order."""
    name, title, advice, level, rank = KINDS["action"]
    found = [_rule("action", name, title, advice, level, rank)]
    for sink, (suffix, goes, should) in SINKS.items():
        for kind in ("secret", "pii", "hostname", "ip"):
            name, title, plural, level, rank = KINDS[kind]
            advice = f"{plural} {should}. Take the value out, or replace it, before this call."
            found.append(
                _rule(f"{kind}-in-{sink}", name + suffix, f"{title} {goes}", advice, level, rank)
            )
    return found


def _rule(id_: str, name: str, title: str, advice: str, level: str, rank: str) -> dict[str, Any]:
    return {
        "id": id_,
        "name": name,
        "shortDescription": {"text": title},
        "fullDescription": {"text": advice},
        "help": {"text": advice},
        "helpUri": HOME,
        "defaultConfiguration": {"level": level},
        "properties": {
            "tags": ["security"],
            "precision": "medium",
            "security-severity": rank,
        },
    }


def sarif(result: Mapping[str, Any], version: str, prefix: str = "") -> dict[str, Any]:
    """Convert the output of `scan`. `prefix` is the scanned folder relative to the repo root."""
    known = rules()
    index = {rule["id"]: i for i, rule in enumerate(known)}
    return {
        "$schema": SCHEMA,
        "version": "2.1.0",
        "runs": [
            {
                "tool": {
                    "driver": {
                        "name": NAME,
                        "semanticVersion": version,
                        "informationUri": HOME,
                        "rules": known,
                        "notifications": [
                            {
                                "id": "not-checked",
                                "shortDescription": {"text": "Code that could not be checked"},
                            },
                            {
                                "id": UNREGISTERED,
                                "shortDescription": {
                                    "text": "A tool-shaped piece of code that no model call offers"
                                },
                            },
                        ],
                    }
                },
                "columnKind": "unicodeCodePoints",
                "invocations": [
                    {
                        "executionSuccessful": result["complete"],
                        "toolExecutionNotifications": [
                            _notification(item, prefix) for item in result["not_checked"]
                        ],
                    }
                ],
                "results": [
                    _result(finding, index, known, prefix) for finding in result["findings"]
                ],
            }
        ],
    }


def _notification(item: Mapping[str, Any], prefix: str) -> dict[str, Any]:
    # An unregistered tool has a descriptor of its own, so that it can be filtered for or out.
    descriptor = {"id": UNREGISTERED, "index": 1} if item.get("kind") == UNREGISTERED else None
    return {
        "descriptor": descriptor or {"id": "not-checked", "index": 0},
        "level": "warning",
        "message": {"text": _plain(f"Not checked: {item['reason']}")},
        "locations": [_location(item["file"], item["line"], None, prefix)],
    }


def _result(
    finding: Mapping[str, Any], index: Mapping[str, int], known: list[dict[str, Any]], prefix: str
) -> dict[str, Any]:
    sink = finding["sink"]
    rule = index[finding["category"]]
    text = finding["message"]
    quoted = finding["rule_in_prompt"]
    if quoted:
        text += f' The prompt says: "{quoted["text"]}"'
    steps = [
        {
            "location": _location(step["file"], step["line"], None, prefix)
            | {"message": {"text": _plain(step["what"])}}
        }
        for step in finding["path"]
    ]
    return {
        "ruleId": finding["category"],
        "ruleIndex": rule,
        "level": known[rule]["defaultConfiguration"]["level"],
        "message": {"text": _plain(text)},
        "locations": [_location(sink["file"], sink["line"], sink["column"], prefix)],
        "codeFlows": [{"threadFlows": [{"locations": steps}]}],
        "partialFingerprints": {FINGERPRINT: finding["id"]},
        "properties": {
            "guard": finding["guard"],
            "tool": finding["tool"],
            "sink": sink["kind"],
            "sources": [source["kind"] for source in finding["sources"]],
        },
    }


def _plain(text: str) -> str:
    """In a SARIF message `[text](address)` is a link. Brackets from the code stay brackets."""
    return re.sub(r"([\\\[\]])", r"\\\1", text)


def _location(file: str, line: int, column: int | None, prefix: str) -> dict[str, Any]:
    # A file of "." stands for the scanned folder itself.
    path = "/".join(part for part in (prefix, file) if part and part != ".") or "."
    place: dict[str, Any] = {"artifactLocation": {"uri": quote(path), "uriBaseId": ROOT}}
    # Line 0 stands for the whole file.
    if line > 0:
        place["region"] = {"startLine": line}
        if column is not None:
            place["region"]["startColumn"] = column
    return {"physicalLocation": place}
