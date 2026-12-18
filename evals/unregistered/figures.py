"""How well the scan lists tool-shaped code that no model call offers, for `evals/measure.py`.

Each app is read as a project of its own. A scan must list exactly the tools in
`expected.yaml` for the planted apps and none for the twins. The apps were written by the
author of the rule, so the figures say that the rule does what it says. They say nothing about
how it does on other code.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import yaml

from agent_capability_scanner.adapters.files import read_project
from agent_capability_scanner.core.scan import scan
from agent_capability_scanner.core.unregistered import KIND

HERE = Path(__file__).resolve().parent
APPS = HERE / "apps"
EXPECTED = HERE / "expected.yaml"


@dataclass(frozen=True)
class Expected:
    id: str
    app: str
    tool: str
    shape: str


def load(path: Path = EXPECTED) -> tuple[list[Expected], dict[str, str]]:
    """The tools that must be listed, and the twins that must stay quiet (app to entry id)."""
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    tools = [
        Expected(e["id"], Path(e["input"]).name, e["tool"], e["shape"]) for e in data["must_list"]
    ]
    twins = {Path(e["input"]).name: e["id"] for e in data["must_allow"]}
    ids = [e["id"] for e in data["must_list"] + data["must_allow"]]
    if len(ids) != len(set(ids)):
        raise ValueError("two entries share an id")
    if both := {t.app for t in tools} & set(twins):
        raise ValueError(f"labeled both planted and clean: {sorted(both)}")
    return tools, twins


def listed(folder: Path) -> set[tuple[str, str]]:
    """The (tool, shape) of every unregistered tool a scan of the folder lists."""
    project = read_project(folder)
    result = scan(project.files, project.skipped, project.package)
    return {
        (item["tool"], item["shape"]) for item in result["not_checked"] if item.get("kind") == KIND
    }


def measure_unregistered(apps: Path = APPS) -> tuple[dict[str, object], list[str]]:
    """The figures, and a message for every tool that is missed or listed without a label."""
    tools, twins = load()
    folders = {p.name for p in apps.iterdir() if p.is_dir() and p.name.startswith("app_")}
    planted = {t.app for t in tools}
    if folders != planted | set(twins):
        return {}, ["unregistered: app folders and labels do not list the same apps"]
    problems: list[str] = []
    found = missed = right_shape = false_listings = twins_listed = 0
    for app in sorted(folders):
        seen = listed(apps / app)
        wanted = {(t.tool, t.shape): t for t in tools if t.app == app}
        for key, label in sorted(wanted.items()):
            if key in seen:
                found += 1
                right_shape += 1
            elif any(name == label.tool for name, _ in seen):
                found += 1
                problems.append(f"{label.id}: {label.tool} is listed as another shape")
            else:
                missed += 1
                problems.append(f"{label.id}: {label.tool} is not listed")
        extra = sorted(name for name, _ in seen if not any(n == name for n, _ in wanted))
        false_listings += len(extra)
        twins_listed += bool(extra) and app in twins
        problems += [f"{app}: lists {name}, which is not labeled" for name in extra]
    return {
        "apps": len(folders),
        "planted_apps": len(planted),
        "twin_apps": len(twins),
        "labels": len(tools),
        "listed": found,
        "missed": missed,
        "shape_right": right_shape,
        "false_listings": false_listings,
        "twins_listed": twins_listed,
    }, problems
