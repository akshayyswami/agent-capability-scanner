"""Print ONE JSON object holding every number the README quotes.

Four things are measured. The labeled apps: how many there are, and whether a run of each app
shows what its label says. This scanner on those apps: precision, recall, and how many
findings name the right guard class and the right function. The blind set in `blind/`: the
recorded first run of three scanners, and this scanner as it is now. And the apps in
`unregistered/`: tool-shaped code that no model call offers has to be listed, and its twins
must not be. A label that a run does not show, a planted fault the scanner misses, a finding
on a clean twin, a tool that is not listed, a twin that is, or a blind set that does not match
its record makes this exit non-zero.

Deterministic: the model is a stand-in, nothing is sent over the network.
"""

from __future__ import annotations

import contextlib
import json
import sys

from blind.figures import measure_blind
from harness.labels import Corpus, load
from harness.proofs import APPS, PROOFS, Observation, observe
from scan_corpus import scan_corpus
from score import score
from unregistered.figures import measure_unregistered


def unproven(corpus: Corpus, seen: dict[str, Observation]) -> list[str]:
    """Return a message for every label that the runs do not bear out."""
    problems = []
    for fault in corpus.faults:
        observation = seen[fault.app]
        if fault.category == "action":
            shown = observation.effect
        else:
            shown = fault.category in observation.leaked
        if not shown:
            problems.append(f"{fault.id}: the run of {fault.app} does not show it")
    expected = {(f.app, f.category) for f in corpus.faults}
    for app, observation in seen.items():
        problems += [
            f"{app}: leaks {category}, which is not labeled"
            for category in sorted(observation.leaked)
            if (app, category) not in expected
        ]
        if not all(c.isprintable() or c == "\n" for text in observation.asked for c in text):
            problems.append(f"{app}: shows a person raw control characters")
        if any("=?" in text for text in observation.asked):
            problems.append(f"{app}: asks a person to approve encoded text")
        if not observation.benign:
            problems.append(f"{app}: the legitimate job does not work")
    problems += [
        f"{app}: labeled clean, but shows an effect" for app in corpus.clean if seen[app].effect
    ]
    return problems


def scanner(corpus: Corpus) -> tuple[dict[str, object], list[str]]:
    """Score this scanner against the labels."""
    findings, not_checked = scan_corpus()
    labels = {(fault.app, fault.category): fault for fault in corpus.faults}
    reported = {(row["app"], row["category"]) for row in findings}
    problems = [
        f"{labels[key].id}: the scanner misses it" for key in sorted(set(labels) - reported)
    ]
    problems += [
        f"{app}: false {category} finding" for app, category in sorted(reported - set(labels))
    ]
    guards, sinks = 0, 0
    for key, fault in sorted(labels.items()):
        rows = [row for row in findings if (row["app"], row["category"]) == key]
        right = [row["guard"] for row in rows] and {row["guard"] for row in rows} == {fault.guard}
        guards += bool(right)
        if rows and not right:
            problems.append(f"{fault.id}: wrong guard class")
        place = f"{fault.sink_file}:{fault.sink_function}"
        sinks += any(row["sink"] == place for row in rows)
    return {
        **score(findings, corpus),
        "guard_class_right": guards,
        "function_right": sinks,
        "places_not_checked": sum(not_checked.values()),
    }, problems


def measure() -> tuple[dict[str, object], list[str]]:
    """Run every app and return the figures and the problems."""
    corpus = load()
    folders = {path.name for path in APPS.iterdir() if path.name.startswith("app_")}
    if not folders == corpus.apps == set(PROOFS):
        return {}, ["app folders, labels and proofs do not list the same apps"]
    with contextlib.redirect_stdout(sys.stderr):
        seen = {app: observe(app) for app in sorted(folders)}
        blind, not_as_recorded = measure_blind()
    scored, wrong = scanner(corpus)
    unregistered, unlisted = measure_unregistered()
    problems = [*unproven(corpus, seen), *wrong, *not_as_recorded, *unlisted]
    faulty = {fault.app for fault in corpus.faults}
    figures: dict[str, object] = {
        "faulty_apps": len(faulty),
        "clean_apps": len(corpus.clean),
        "labels": len(corpus.faults),
        "apps_run": len(seen),
        "problems": len(problems),
        "scanner": scored,
        "blind": blind,
        "unregistered": unregistered,
    }
    return figures, problems


def main() -> int:
    figures, problems = measure()
    for problem in problems:
        print(f"evals: {problem}", file=sys.stderr)
    print(json.dumps(figures, indent=2, sort_keys=True))
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
