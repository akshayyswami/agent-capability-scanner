"""Load the labeled apps from faults.yaml."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import yaml

FAULTS = Path(__file__).resolve().parent.parent / "faults.yaml"

LEAKS = frozenset(
    {
        "secret-in-prompt",
        "pii-in-prompt",
        "hostname-in-prompt",
        "ip-in-prompt",
        "secret-in-log",
        "pii-in-log",
        "hostname-in-log",
        "ip-in-log",
    }
)
CATEGORIES = LEAKS | {"action"}
GUARDS = frozenset({"unguarded", "prompt-only"})


@dataclass(frozen=True)
class Fault:
    """One thing a scanner must report."""

    id: str
    app: str
    category: str
    sink_file: str
    sink_function: str
    guard: str


@dataclass(frozen=True)
class Corpus:
    """The labels: what must be reported, and which apps must stay quiet."""

    faults: tuple[Fault, ...]
    clean: tuple[str, ...]

    @property
    def apps(self) -> frozenset[str]:
        return frozenset(fault.app for fault in self.faults) | frozenset(self.clean)


def load(path: Path = FAULTS) -> Corpus:
    """Read the labels, refusing anything that does not add up."""
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    faults = []
    for entry in data["must_catch"]:
        sink_file, _, sink_function = entry["sink"].partition(":")
        fault = Fault(
            id=entry["id"],
            app=Path(entry["input"]).name,
            category=entry["category"],
            sink_file=sink_file,
            sink_function=sink_function,
            guard=entry["guard"],
        )
        if fault.category not in CATEGORIES or fault.guard not in GUARDS:
            raise ValueError(f"{fault.id}: unknown category or guard")
        faults.append(fault)
    clean = tuple(Path(entry["input"]).name for entry in data["must_allow"])

    ids = [entry["id"] for entry in data["must_catch"] + data["must_allow"]]
    if len(ids) != len(set(ids)):
        raise ValueError("two entries share an id")
    if both := {fault.app for fault in faults} & set(clean):
        raise ValueError(f"labeled both faulty and clean: {sorted(both)}")
    if len({(fault.app, fault.category) for fault in faults}) != len(faults):
        raise ValueError("the same app and category is labeled twice")
    return Corpus(tuple(faults), clean)
