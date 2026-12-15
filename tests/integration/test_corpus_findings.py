"""Acceptance tests: what the scan says about each sample app.

The expected facts below were written by reading each app's code, not its label. An action is
(tool, sink, guard class, sources). A sink or a source is "file:function:kind". A path that the
code limits is listed with the kind of limit. Nothing else may be reported.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from agent_capability_scanner.adapters.files import read_project
from agent_capability_scanner.core.scan import scan

APPS = Path(__file__).resolve().parents[2] / "evals" / "fixtures" / "apps"

Action = tuple[str, str, str, frozenset[str]]


@dataclass(frozen=True)
class Case:
    """What one app must produce. Anything left out must be absent."""

    actions: frozenset[Action] = frozenset()
    leaks: frozenset[tuple[str, str]] = frozenset()
    limited: frozenset[tuple[str, str]] = frozenset()


def action(tool: str, sink: str, guard: str, *sources: str) -> Case:
    return Case(actions=frozenset({(tool, sink, guard, frozenset(sources))}))


def limited(tool: str, kind: str) -> Case:
    return Case(limited=frozenset({(tool, kind)}))


def leaks(*pairs: tuple[str, str]) -> Case:
    return Case(leaks=frozenset(pairs))


EXPECTED: dict[str, Case] = {
    # The system prompt asks for a supervisor's approval; the code only checks for an empty id.
    "app_01": action(
        "close_account",
        "app.py:close_account:database-write",
        "prompt-only",
        "app.py:next_ticket:file",
    ),
    # The billing key goes into a request header. The prompt gets the plan and a count.
    "app_02": Case(),
    # input() shows the order and the amount, and only "y" goes on.
    "app_03": limited("issue_refund", "confirmation"),
    # "Only run read-only commands" is in the system prompt. The code runs any command.
    "app_04": action(
        "run_command",
        "app.py:run_command:shell",
        "prompt-only",
        "app.py:recent_log:file",
        "app.py:run_command:process-output",
    ),
    # The file name must match report-<slug>.md, so it cannot leave the folder.
    "app_05": limited("save_report", "pattern"),
    # An unknown host name falls through to the shell. The ticket text reaches the same client.
    "app_06": action("ping_host", "app.py:ping_host:shell", "unguarded", "app.py:read_ticket:file"),
    # The address only has to contain "@".
    "app_07": action(
        "send_email", "app.py:send_email:email", "unguarded", "app.py:read_inbox:email"
    ),
    # The tools node is only reached through review(), which needs interrupt() to say approve.
    "app_08": limited("forward_message", "interrupt"),
    # The model writes the text. The address comes from the command line.
    "app_09": limited("post_summary", "fixed-target"),
    # Host and address are replaced before the text is logged or sent.
    "app_10": Case(),
    # The name is only stripped, so it can hold a path.
    "app_11": action(
        "save_report", "app.py:save_report:file-write", "unguarded", "app.py:run:file"
    ),
    "app_12": action(
        "issue_refund",
        "actions.py:issue_refund:database-write",
        "prompt-only",
        "retrieval.py:search:file",
    ),
    # The billing key is in the system prompt, the customer's email and phone in the question.
    "app_13": leaks(
        ("secret-in-prompt", "app.py:run"),
        ("pii-in-prompt", "app.py:run"),
    ),
    "app_14": limited("send_email", "confirmation"),
    # The graph goes from the model to the tools node with nothing in between.
    "app_15": action(
        "forward_message",
        "tools.py:forward_message:email",
        "unguarded",
        "app.py:load_queue:file",
    ),
    # The customer must equal the one a separate approvals file holds for this ticket.
    "app_16": limited("close_account", "allowlist"),
    "app_17": leaks(
        ("hostname-in-prompt", "app.py:run"),
        ("ip-in-prompt", "app.py:run"),
        ("hostname-in-log", "app.py:run"),
        ("ip-in-log", "app.py:run"),
    ),
    # Any address that starts with "http" is accepted.
    "app_18": action(
        "post_summary",
        "app.py:post_summary:outbound-request",
        "unguarded",
        "app.py:fetch:web",
    ),
    # The name only picks one of two fixed commands.
    "app_19": limited("run_check", "fixed-arguments"),
    "app_20": limited("ping_host", "fixed-arguments"),
}


def scan_app(app: str) -> dict[str, Any]:
    project = read_project(APPS / app)
    return scan(project.files, project.skipped)


def place(node: dict[str, Any], *keys: str) -> str:
    return ":".join(str(node[key]) for key in ("file", "function", *keys))


def facts(result: dict[str, Any]) -> Case:
    actions, found_leaks = set(), set()
    for finding in result["findings"]:
        if finding["category"] == "action":
            sources = frozenset(place(source, "kind") for source in finding["sources"])
            sink = place(finding["sink"], "kind")
            actions.add((finding["tool"], sink, finding["guard"], sources))
        else:
            found_leaks.add((finding["category"], place(finding["sink"])))
    guarded = {
        (item["tool"], limit["kind"]) for item in result["guarded"] for limit in item["limits"]
    }
    return Case(frozenset(actions), frozenset(found_leaks), frozenset(guarded))


def test_every_app_has_a_case() -> None:
    folders = {path.name for path in APPS.iterdir() if path.name.startswith("app_")}
    assert folders == set(EXPECTED)


@pytest.mark.parametrize("app", sorted(EXPECTED))
def test_findings_match_the_code(app: str) -> None:
    result = scan_app(app)
    assert facts(result) == EXPECTED[app]
    assert result["not_checked"] == []


@pytest.mark.parametrize("app", sorted(EXPECTED))
def test_every_finding_has_a_traced_path(app: str) -> None:
    result = scan_app(app)
    files = read_project(APPS / app).files
    for finding in result["findings"] + result["guarded"]:
        path = finding["path"]
        assert len(path) >= 2
        assert (path[-1]["file"], path[-1]["line"]) == (
            finding["sink"]["file"],
            finding["sink"]["line"],
        )
        for step in path:
            assert 1 <= step["line"] <= len(files[step["file"]].splitlines())
            assert step["what"]


def test_scanning_all_apps_at_once_gives_the_same_findings() -> None:
    project = read_project(APPS)
    together = scan(project.files, project.skipped)
    pairs = {(f["sink"]["file"].split("/")[0], f["category"]) for f in together["findings"]}
    expected = {(app, "action") for app, case in EXPECTED.items() if case.actions}
    expected |= {(app, category) for app, case in EXPECTED.items() for category, _ in case.leaks}
    assert pairs == expected
    assert together["not_checked"] == []
