"""The figures of the blind set, for `evals/measure.py`.

The first run is scored again from the recorded findings every time. For this scanner it is
also run again, from the source it had then. `current` is the scanner as it is now; once its
rules have changed with these programs in view, that figure is not a blind one.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from harness.labels import Corpus, load
from scan_corpus import scan_corpus

from blind import benchmark, frozen, replay
from blind.proofs import RUNS, Shown
from blind.scoring import load_doubted, score_categories, score_rules, without


def unproven(corpus: Corpus, seen: dict[str, Shown]) -> list[str]:
    """A message for every label that the run of the program does not bear out."""
    problems = []
    wanted: dict[str, set[str]] = {program: set() for program in corpus.apps}
    for fault in corpus.faults:
        wanted[fault.app].add(fault.category)
    for program, shown in sorted(seen.items()):
        happened = set(shown.leaked) | ({"action"} if shown.effects else set())
        problems += [
            f"{program}: the run does not show {category}"
            for category in sorted(wanted[program] - happened)
        ]
        problems += [
            f"{program}: the run shows {category}, which is not labeled"
            for category in sorted(happened - wanted[program])
        ]
        if not shown.works:
            problems.append(f"{program}: the ordinary job does not work")
    return problems


def first_run(
    corpus: Corpus, doubted: frozenset[str], tree: str
) -> tuple[dict[str, Any], list[str]]:
    """Score the recorded findings, and check that the recorded scanner still says the same."""
    recorded = json.loads(benchmark.RECORD.read_text(encoding="utf-8"))["results"]
    problems = []
    try:
        again = replay.run(tree, benchmark.APPS)
    except replay.HistoryMissingError as error:
        problems.append(str(error))
    else:
        if again != recorded[benchmark.OURS]:
            problems.append("the scanner of the first run does not give the recorded findings")
    ours = recorded[benchmark.OURS]
    figures = {"scanner": mine(ours["findings"], ours["not_checked"], corpus, doubted)}
    for tool in ("agent-audit", "orthosec"):
        rows = recorded[tool]["findings"]
        figures[tool.replace("-", "_")] = score_rules(tool, rows, corpus) | {
            "without_doubted": score_rules(tool, *without(doubted, rows, corpus)),
            "programs_failed": len(recorded[tool]["failed"]),
        }
    return figures, problems


def mine(
    rows: list[dict[str, Any]],
    not_checked: dict[str, int],
    corpus: Corpus,
    doubted: frozenset[str],
) -> dict[str, Any]:
    """The figures of this scanner, and how many misses come with a `not_checked` entry."""
    found = {(row["program"], row["category"]) for row in rows}
    missed = [fault.app for fault in corpus.faults if (fault.app, fault.category) not in found]
    with_entry = sum(bool(not_checked[program]) for program in missed)
    return score_categories(rows, corpus) | {
        "missed_with_not_checked": with_entry,
        "missed_in_silence": len(missed) - with_entry,
        "without_doubted": score_categories(*without(doubted, rows, corpus)),
        "places_not_checked": sum(not_checked.values()),
    }


def current(corpus: Corpus, doubted: frozenset[str]) -> dict[str, Any]:
    """The scanner as it is now."""
    rows, not_checked = scan_corpus(benchmark.APPS)
    return mine([{"program": row["app"]} | row for row in rows], not_checked, corpus, doubted)


def worse(now: dict[str, Any], then: dict[str, Any]) -> list[str]:
    """A change of the rules must not lose what the first run had."""
    problems = []
    for name in ("precision", "recall"):
        # Precision is None when nothing at all is reported.
        is_now, was = (figures["all"][name] or 0.0 for figures in (now, then))
        if is_now < was:
            problems.append(f"blind set: {name} is now {is_now:.2f}, below the first run")
    return problems


def measure_blind() -> tuple[dict[str, Any], list[str]]:
    """All figures of the set, and everything that does not add up."""
    fixed = frozen.load()
    problems = frozen.changes(fixed["files"])
    corpus = load(frozen.HERE / "labels.yaml")
    doubted = load_doubted(frozen.HERE / "labels.yaml")
    folders = {p.name for p in benchmark.APPS.iterdir() if p.is_dir() and p.name[0] != "_"}
    if not folders == corpus.apps == set(RUNS):
        return {}, [*problems, "blind set: folders, labels and runs do not list the same programs"]
    problems += unproven(corpus, {name: RUNS[name]() for name in sorted(RUNS)})
    categories = [fault.category for fault in corpus.faults]
    figures: dict[str, Any] = {
        "programs": len(corpus.apps),
        "programs_doubted": len(doubted),
        "faulty": len(corpus.apps) - len(corpus.clean),
        "clean": len(corpus.clean),
        "labels": len(categories),
        "labels_action": categories.count("action"),
        "labels_leak": len(categories) - categories.count("action"),
        "date": fixed["date"],
        "scanner_commit": fixed["scanner"]["commit"][:7],
    }
    if benchmark.RECORD.exists():
        runs, wrong = first_run(corpus, doubted, fixed["scanner"]["tree"])
        now = current(corpus, doubted)
        digest = hashlib.sha256(benchmark.RECORD.read_bytes()).hexdigest()
        figures |= {"first_run": runs, "current": now, "record_sha256": digest}
        problems += [*wrong, *worse(now, runs["scanner"])]
    return figures, problems
