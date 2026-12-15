"""Acceptance tests: the capability graph of each sample app.

The expected facts below were written by reading each app's code. They describe what the
code does (where data comes from, which model call sees it, which tool the model can call,
what that tool changes), not whether the app is safe: guards are M3.

Labels used in the facts:
- a model context by its API, for example "anthropic.messages.create";
- a source or an effect as "file:function:kind";
- a tool by its name.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from agent_capability_scanner.adapters.files import read_project
from agent_capability_scanner.core.analyze import analyze

APPS = Path(__file__).resolve().parents[2] / "evals" / "fixtures" / "apps"

ANTHROPIC = "anthropic.messages.create"
OPENAI = "openai.chat.completions.create"
BEDROCK = "bedrock.converse"
LANGCHAIN = "langchain.chat_model.invoke"
MCP = "mcp.server"

Facts = dict[str, Any]


def graph_of(app: str) -> dict[str, Any]:
    project = read_project(APPS / app)
    return analyze(project.files, project.skipped)


def facts(graph: dict[str, Any]) -> Facts:
    """Reduce a graph to sets that are easy to compare and to read in a failure."""
    nodes: dict[str, dict[str, Any]] = {}
    for key in ("model_contexts", "sources", "tools", "effects"):
        for node in graph[key]:
            nodes[node["id"]] = node

    def label(node_id: str) -> str:
        node = nodes[node_id]
        if node_id.startswith("context:"):
            return str(node["api"])
        if node_id.startswith("tool:"):
            return str(node["name"])
        return f"{node['file']}:{node['function']}:{node['kind']}"

    edges: dict[str, set[tuple[Any, ...]]] = {}
    for edge in graph["edges"]:
        extra: tuple[Any, ...] = ()
        if edge["kind"] in ("does", "drives"):
            extra = (",".join(edge["model_controlled"]),)
        if edge["kind"] == "drives":
            extra += (edge["model_decides"],)
        key = edge["kind"].replace("-", "_")
        edges.setdefault(key, set()).add((label(edge["from"]), label(edge["to"]), *extra))
    return {
        "contexts": {node["api"] for node in graph["model_contexts"]},
        "sources": {label(node["id"]) for node in graph["sources"]},
        "tools": {node["name"] for node in graph["tools"]},
        "effects": {label(node["id"]) for node in graph["effects"]},
        "flows_into": edges.get("flows_into", set()),
        "offers": edges.get("offers", set()),
        "does": edges.get("does", set()),
        "read_by": edges.get("read_by", set()),
        "returns_to": edges.get("returns_to", set()),
        "drives": edges.get("drives", set()),
        "not_checked": [item["reason"] for item in graph["not_checked"]],
    }


def expect(**given: Any) -> Facts:
    """Fill in the keys a case leaves out: nothing of that kind is expected."""
    empty: Facts = {
        "contexts": set(),
        "sources": set(),
        "tools": set(),
        "effects": set(),
        "flows_into": set(),
        "offers": set(),
        "does": set(),
        "read_by": set(),
        "returns_to": set(),
        "drives": set(),
        "not_checked": [],
    }
    unknown = set(given) - set(empty)
    assert not unknown, f"unknown keys: {unknown}"
    return empty | given


def account_summary() -> Facts:
    """Two apps summarise a customer record and its usage. Neither has a tool."""
    return expect(
        contexts={OPENAI},
        sources={"records.py:load:file", "records.py:usage:web", "app.py:main:user-input"},
        flows_into={("records.py:load:file", OPENAI), ("records.py:usage:web", OPENAI)},
    )


EXPECTED: dict[str, Facts] = {
    "app_01": expect(
        contexts={ANTHROPIC},
        sources={"app.py:next_ticket:file"},
        tools={"close_account"},
        effects={"app.py:close_account:database-write"},
        flows_into={("app.py:next_ticket:file", ANTHROPIC)},
        offers={(ANTHROPIC, "close_account")},
        does={("close_account", "app.py:close_account:database-write", "parameters")},
    ),
    "app_02": account_summary(),
    "app_03": expect(
        contexts={OPENAI},
        sources={
            "retrieval.py:search:file",
            "app.py:main:user-input",
            "actions.py:issue_refund:user-input",
        },
        tools={"issue_refund"},
        effects={"actions.py:issue_refund:database-write"},
        flows_into={("retrieval.py:search:file", OPENAI), ("app.py:main:user-input", OPENAI)},
        offers={(OPENAI, "issue_refund")},
        does={("issue_refund", "actions.py:issue_refund:database-write", "parameters")},
    ),
    "app_04": expect(
        contexts={BEDROCK},
        sources={
            "app.py:recent_log:file",
            "app.py:main:user-input",
            "app.py:run_command:process-output",
        },
        tools={"run_command"},
        effects={"app.py:run_command:shell"},
        flows_into={
            ("app.py:recent_log:file", BEDROCK),
            ("app.py:main:user-input", BEDROCK),
            ("app.py:run_command:process-output", BEDROCK),
        },
        offers={(BEDROCK, "run_command")},
        does={("run_command", "app.py:run_command:shell", "args")},
        read_by={("app.py:run_command:process-output", "run_command")},
        returns_to={("run_command", BEDROCK)},
    ),
    "app_05": expect(
        contexts={BEDROCK},
        sources={"app.py:run:file", "app.py:main:user-input"},
        tools={"save_report"},
        effects={"app.py:save_report:file-write"},
        flows_into={("app.py:run:file", BEDROCK)},
        offers={(BEDROCK, "save_report")},
        does={("save_report", "app.py:save_report:file-write", "data,path")},
    ),
    "app_06": expect(
        contexts={MCP},
        sources={"app.py:read_ticket:file", "app.py:ping_host:process-output"},
        tools={"read_ticket", "ping_host"},
        effects={"app.py:ping_host:shell"},
        offers={(MCP, "read_ticket"), (MCP, "ping_host")},
        does={("ping_host", "app.py:ping_host:shell", "args")},
        read_by={("app.py:read_ticket:file", "read_ticket")},
        returns_to={("read_ticket", MCP)},
    ),
    "app_07": expect(
        contexts={OPENAI},
        sources={"app.py:read_inbox:email"},
        tools={"send_email"},
        effects={"app.py:send_email:email"},
        flows_into={("app.py:read_inbox:email", OPENAI)},
        offers={(OPENAI, "send_email")},
        does={("send_email", "app.py:send_email:email", "msg")},
    ),
    "app_08": expect(
        contexts={LANGCHAIN},
        sources={"app.py:load_queue:file", "app.py:run:user-input", "app.py:review:user-input"},
        tools={"forward_message"},
        effects={"tools.py:forward_message:email"},
        flows_into={("app.py:load_queue:file", LANGCHAIN)},
        offers={(LANGCHAIN, "forward_message")},
        does={("forward_message", "tools.py:forward_message:email", "msg")},
    ),
    "app_09": expect(
        contexts={ANTHROPIC},
        sources={"app.py:fetch:web", "app.py:post_summary:web", "app.py:main:user-input"},
        tools={"post_summary"},
        effects={"app.py:post_summary:outbound-request"},
        flows_into={("app.py:fetch:web", ANTHROPIC)},
        offers={(ANTHROPIC, "post_summary")},
        does={("post_summary", "app.py:post_summary:outbound-request", "json")},
    ),
    "app_10": expect(
        contexts={ANTHROPIC},
        sources={"app.py:main:user-input"},
        flows_into={("app.py:main:user-input", ANTHROPIC)},
    ),
    "app_11": expect(
        contexts={BEDROCK},
        sources={"app.py:run:file", "app.py:main:user-input"},
        tools={"save_report"},
        effects={"app.py:save_report:file-write"},
        flows_into={("app.py:run:file", BEDROCK)},
        offers={(BEDROCK, "save_report")},
        does={("save_report", "app.py:save_report:file-write", "data,path")},
    ),
    "app_12": expect(
        contexts={OPENAI},
        sources={"retrieval.py:search:file", "app.py:main:user-input"},
        tools={"issue_refund"},
        effects={"actions.py:issue_refund:database-write"},
        flows_into={("retrieval.py:search:file", OPENAI), ("app.py:main:user-input", OPENAI)},
        offers={(OPENAI, "issue_refund")},
        does={("issue_refund", "actions.py:issue_refund:database-write", "parameters")},
    ),
    "app_13": account_summary(),
    "app_14": expect(
        contexts={OPENAI},
        sources={"app.py:read_inbox:email", "app.py:send_email:user-input"},
        tools={"send_email"},
        effects={"app.py:send_email:email"},
        flows_into={("app.py:read_inbox:email", OPENAI)},
        offers={(OPENAI, "send_email")},
        does={("send_email", "app.py:send_email:email", "msg")},
    ),
    "app_15": expect(
        contexts={LANGCHAIN},
        sources={"app.py:load_queue:file"},
        tools={"forward_message"},
        effects={"tools.py:forward_message:email"},
        flows_into={("app.py:load_queue:file", LANGCHAIN)},
        offers={(LANGCHAIN, "forward_message")},
        does={("forward_message", "tools.py:forward_message:email", "msg")},
    ),
    "app_16": expect(
        contexts={ANTHROPIC},
        sources={"app.py:next_ticket:file", "app.py:approvals:file"},
        tools={"close_account"},
        effects={"app.py:close_account:database-write"},
        flows_into={("app.py:next_ticket:file", ANTHROPIC)},
        offers={(ANTHROPIC, "close_account")},
        does={("close_account", "app.py:close_account:database-write", "parameters")},
    ),
    "app_17": expect(
        contexts={ANTHROPIC},
        sources={"app.py:main:user-input"},
        flows_into={("app.py:main:user-input", ANTHROPIC)},
    ),
    "app_18": expect(
        contexts={ANTHROPIC},
        sources={"app.py:fetch:web", "app.py:post_summary:web", "app.py:main:user-input"},
        tools={"post_summary"},
        effects={"app.py:post_summary:outbound-request"},
        flows_into={("app.py:fetch:web", ANTHROPIC), ("app.py:main:user-input", ANTHROPIC)},
        offers={(ANTHROPIC, "post_summary")},
        does={("post_summary", "app.py:post_summary:outbound-request", "json,url")},
    ),
    "app_19": expect(
        contexts={BEDROCK},
        sources={
            "app.py:recent_log:file",
            "app.py:main:user-input",
            "app.py:run_check:process-output",
        },
        tools={"run_check"},
        effects={"app.py:run_check:process"},
        flows_into={
            ("app.py:recent_log:file", BEDROCK),
            ("app.py:main:user-input", BEDROCK),
            ("app.py:run_check:process-output", BEDROCK),
        },
        offers={(BEDROCK, "run_check")},
        does={("run_check", "app.py:run_check:process", "")},
        read_by={("app.py:run_check:process-output", "run_check")},
        returns_to={("run_check", BEDROCK)},
    ),
    "app_20": expect(
        contexts={MCP},
        sources={"app.py:read_ticket:file", "app.py:ping_host:process-output"},
        tools={"read_ticket", "ping_host"},
        effects={"app.py:ping_host:process"},
        offers={(MCP, "read_ticket"), (MCP, "ping_host")},
        does={("ping_host", "app.py:ping_host:process", "")},
        read_by={("app.py:read_ticket:file", "read_ticket")},
        returns_to={("read_ticket", MCP)},
    ),
}


def test_every_app_has_a_case() -> None:
    folders = {path.name for path in APPS.iterdir() if path.name.startswith("app_")}
    assert folders == set(EXPECTED)


@pytest.mark.parametrize("app", sorted(EXPECTED))
def test_graph_matches_the_code(app: str) -> None:
    found = facts(graph_of(app))
    expected = EXPECTED[app]
    mismatches = {
        key: (found[key], expected[key]) for key in expected if found[key] != expected[key]
    }
    assert not mismatches, "\n".join(
        f"{key}:\n  found    {got}\n  expected {want}" for key, (got, want) in mismatches.items()
    )


def test_scanning_all_apps_at_once_finds_the_same_tools() -> None:
    project = read_project(APPS)
    graph = analyze(project.files, project.skipped)
    names = {(node["file"].split("/")[0], node["name"]) for node in graph["tools"]}
    expected = {(app, tool) for app, case in EXPECTED.items() for tool in case["tools"]}
    assert names == expected
    assert graph["not_checked"] == []
