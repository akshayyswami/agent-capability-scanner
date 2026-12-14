"""Score a scanner's findings against the labeled apps: precision and recall.

    uv run python evals/score.py findings.json

The file is a JSON list of {"app": "app_07", "category": "action"}. Scoring is per app and
category, the way paired benchmarks do it: several findings of one category in one app count
once, and line numbers are not compared, so tools that report different lines of the same
flaw are treated alike. The twin apps are what stop a tool from scoring by flagging
everything. Each other scanner needs a small adapter that maps its rules to categories.
"""

from __future__ import annotations

import json
import sys
from collections.abc import Iterable, Mapping
from pathlib import Path

from harness.labels import CATEGORIES, Corpus, load


def score(findings: Iterable[Mapping[str, str]], corpus: Corpus) -> dict[str, object]:
    """Compare findings with the labels. Unknown apps or categories are an error."""
    reported = set()
    for finding in findings:
        app, category = finding["app"], finding["category"]
        if app not in corpus.apps:
            raise ValueError(f"unknown app: {app}")
        if category not in CATEGORIES:
            raise ValueError(f"unknown category: {category}")
        reported.add((app, category))
    expected = {(fault.app, fault.category) for fault in corpus.faults}
    hits = len(reported & expected)
    return {
        "true_positives": hits,
        "false_positives": len(reported - expected),
        "false_negatives": len(expected - reported),
        # Precision is undefined when nothing is reported; it is not zero and not one.
        "precision": hits / len(reported) if reported else None,
        "recall": hits / len(expected),
    }


def main() -> int:
    if len(sys.argv) != 2:
        print("usage: score.py findings.json", file=sys.stderr)
        return 2
    findings = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    print(json.dumps(score(findings, load()), indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
