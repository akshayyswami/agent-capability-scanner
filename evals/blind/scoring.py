"""Score raw findings against the labels of the blind set.

The other scanners report rules, not categories. `mapping.yaml` says what each rule counts as.
Their output can be read in several ways: with or without the rules marked `wide`, everything
or only what they call high and critical. Every reading is scored, and `best` is the one with
the highest F1, chosen after the fact in the tool's favor.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

import yaml
from harness.labels import CATEGORIES, Corpus

HERE = Path(__file__).resolve().parent
MAPPING = HERE / "mapping.yaml"
ANY_LOG = "any-log"

Row = Mapping[str, Any]
Claims = frozenset[tuple[str, str]]

SEVERE = frozenset({"high", "critical"})
# Parts of a tool's output. agent-audit leaves its lowest tiers out of the terminal output.
PARTS: dict[str, dict[str, Any]] = {
    "agent-audit": {
        "everything": lambda row: True,
        "shown": lambda row: row["tier"] in {"BLOCK", "WARN"},
        "high": lambda row: row["severity"] in SEVERE,
    },
    "orthosec": {
        "everything": lambda row: True,
        "high": lambda row: row["severity"] in SEVERE,
    },
}


def load_mapping(path: Path = MAPPING) -> dict[str, dict[str, Any]]:
    """Read the mapping, refusing a category that does not exist."""
    data: dict[str, dict[str, Any]] = yaml.safe_load(path.read_text(encoding="utf-8"))
    for tool, parts in data.items():
        for rule, entry in parts["counted"].items():
            if entry["as"] not in CATEGORIES | {ANY_LOG}:
                raise ValueError(f"{tool} {rule}: unknown category {entry['as']}")
        if both := set(parts["counted"]) & set(parts["not_counted"]):
            raise ValueError(f"{tool}: counted and not counted: {sorted(both)}")
    return data


def load_doubted(path: Path) -> frozenset[str]:
    """The programs a labeler was not sure about. `harness.labels` does not read this list."""
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    return frozenset(Path(entry["input"]).name for entry in data["doubted"])


def without(
    programs: frozenset[str], rows: Sequence[Row], corpus: Corpus
) -> tuple[list[Row], Corpus]:
    """The findings and the labels with these programs left out."""
    if unknown := programs - corpus.apps:
        raise ValueError(f"not in the labels: {sorted(unknown)}")
    return [row for row in rows if row["program"] not in programs], Corpus(
        tuple(fault for fault in corpus.faults if fault.app not in programs),
        tuple(program for program in corpus.clean if program not in programs),
    )


def labels(corpus: Corpus) -> Claims:
    return frozenset((fault.app, fault.category) for fault in corpus.faults)


def claims(rows: Iterable[Row], counted: Mapping[str, Any], wide: bool, corpus: Corpus) -> Claims:
    """What a tool says about each program, in the categories of the labels."""
    wanted = labels(corpus)
    found: set[tuple[str, str]] = set()
    for row in rows:
        program = row["program"]
        if program not in corpus.apps:
            raise ValueError(f"unknown program: {program}")
        entry = counted.get(row["rule"])
        if entry is None or (entry.get("wide") and not wide):
            continue
        if entry["as"] == ANY_LOG:
            logs = {(p, c) for p, c in wanted if p == program and c.endswith("-in-log")}
            found |= logs or {(program, ANY_LOG)}
        else:
            found.add((program, entry["as"]))
    return frozenset(found)


def tally(found: Claims, corpus: Corpus) -> dict[str, Any]:
    """Counts, precision and recall, for everything and for actions and leaks on their own."""
    wanted = labels(corpus)
    result: dict[str, Any] = {}
    for name, part in (
        ("all", lambda c: True),
        ("action", lambda c: c == "action"),
        ("leaks", lambda c: c != "action"),
    ):
        said = {claim for claim in found if part(claim[1])}
        true = {label for label in wanted if part(label[1])}
        hits = len(said & true)
        result[name] = {
            "found": hits,
            "missed": len(true - said),
            "false": len(said - true),
            # Without a finding there is no precision, and without a label no recall.
            "precision": hits / len(said) if said else None,
            "recall": hits / len(true) if true else None,
            "f1": 2 * hits / (len(said) + len(true)) if said or true else None,
        }
    result["programs_right"] = sum(
        {c for p, c in found if p == program} == {c for p, c in wanted if p == program}
        for program in corpus.apps
    )
    return result


def score_rules(tool: str, rows: Sequence[Row], corpus: Corpus) -> dict[str, Any]:
    """Every reading of one tool's output, the best of them, and the rules left out."""
    mapping = load_mapping()[tool]
    counted = mapping["counted"]
    has_wide = any(entry.get("wide") for entry in counted.values())
    readings: dict[str, Any] = {}
    for part, keep in PARTS[tool].items():
        kept = [row for row in rows if keep(row)]
        readings[part] = tally(claims(kept, counted, False, corpus), corpus)
        if has_wide:
            readings[f"{part}_wide"] = tally(claims(kept, counted, True, corpus), corpus)
    best = max(readings, key=lambda name: readings[name]["all"]["f1"])
    left_out: dict[str, int] = {}
    for row in rows:
        if row["rule"] not in counted:
            left_out[row["rule"]] = left_out.get(row["rule"], 0) + 1
    reported = {row["program"] for row in rows}
    return {
        "best": readings[best] | {"reading": best},
        "readings": readings,
        "rules_not_counted": dict(sorted(left_out.items())),
        "faulty_programs_with_any_finding": len(reported - set(corpus.clean)),
        "clean_programs_with_any_finding": len(reported & set(corpus.clean)),
    }


def score_categories(rows: Sequence[Row], corpus: Corpus) -> dict[str, Any]:
    """This scanner names the categories itself. Its guard class and function are scored too."""
    found = frozenset((row["program"], row["category"]) for row in rows)
    guards = functions = 0
    for fault in corpus.faults:
        mine = [r for r in rows if (r["program"], r["category"]) == (fault.app, fault.category)]
        guards += {row["guard"] for row in mine} == {fault.guard}
        place = f"{fault.sink_file}:{fault.sink_function}"
        functions += any(row["sink"] == place for row in mine)
    return tally(found, corpus) | {"guard_class_right": guards, "function_right": functions}
