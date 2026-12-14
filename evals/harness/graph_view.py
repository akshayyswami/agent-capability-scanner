"""Read a capability graph by labels instead of node ids, for short assertions in tests."""

from __future__ import annotations

import textwrap
from typing import Any

from agent_capability_scanner.core.analyze import analyze


class View:
    """Labels: a context is `file:function:api`, a source or effect `file:function:kind`,
    a tool its name."""

    def __init__(self, graph: dict[str, Any]) -> None:
        self.graph = graph
        self.label: dict[str, str] = {}
        for node in graph["model_contexts"]:
            self.label[node["id"]] = f"{node['file']}:{node['function']}:{node['api']}"
        for key in ("sources", "effects"):
            for node in graph[key]:
                self.label[node["id"]] = f"{node['file']}:{node['function']}:{node['kind']}"
        for node in graph["tools"]:
            self.label[node["id"]] = node["name"]

    @property
    def contexts(self) -> set[str]:
        return {self.label[node["id"]] for node in self.graph["model_contexts"]}

    @property
    def sources(self) -> set[str]:
        return {self.label[node["id"]] for node in self.graph["sources"]}

    @property
    def effects(self) -> set[str]:
        return {self.label[node["id"]] for node in self.graph["effects"]}

    @property
    def tools(self) -> set[str]:
        return {node["name"] for node in self.graph["tools"]}

    @property
    def reasons(self) -> list[str]:
        return [item["reason"] for item in self.graph["not_checked"]]

    def edges(self, kind: str) -> set[tuple[str, str]]:
        return {
            (self.label[edge["from"]], self.label[edge["to"]])
            for edge in self.graph["edges"]
            if edge["kind"] == kind
        }

    def edge(self, kind: str, start: str, end: str) -> dict[str, Any]:
        for edge in self.graph["edges"]:
            if (edge["kind"], self.label[edge["from"]], self.label[edge["to"]]) == (
                kind,
                start,
                end,
            ):
                return dict(edge)
        raise AssertionError(f"no {kind} edge {start} -> {end} in {self.edges(kind)}")


def scan(files: dict[str, str]) -> View:
    return View(analyze({name: textwrap.dedent(text) for name, text in files.items()}))
