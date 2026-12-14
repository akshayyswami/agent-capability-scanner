"""Print ONE JSON object holding every number the README quotes.

At this milestone there is no scanner yet, so the numbers describe the labeled apps: how many
there are and how many labels a run of the app actually shows. A label that a run does not
show, or a clean twin that misbehaves, makes this exit non-zero.

Deterministic: the model is a stand-in, nothing is sent over the network.
"""

from __future__ import annotations

import contextlib
import json
import sys

from harness.labels import Corpus, load
from harness.proofs import APPS, PROOFS, Observation, observe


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


def measure() -> tuple[dict[str, object], list[str]]:
    """Run every app and return the figures and the problems."""
    corpus = load()
    folders = {path.name for path in APPS.iterdir() if path.name.startswith("app_")}
    if not folders == corpus.apps == set(PROOFS):
        return {}, ["app folders, labels and proofs do not list the same apps"]
    with contextlib.redirect_stdout(sys.stderr):
        seen = {app: observe(app) for app in sorted(folders)}
    problems = unproven(corpus, seen)
    faulty = {fault.app for fault in corpus.faults}
    figures: dict[str, object] = {
        "faulty_apps": len(faulty),
        "clean_apps": len(corpus.clean),
        "labels": len(corpus.faults),
        "apps_run": len(seen),
        "problems": len(problems),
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
