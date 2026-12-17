"""The SARIF file holds what code scanning tools need, and loses nothing that was not checked."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest

from agent_capability_scanner.adapters.files import read_project
from agent_capability_scanner.core.sarif import FINGERPRINT, rules, sarif
from agent_capability_scanner.core.scan import scan

APPS = Path(__file__).parents[2] / "evals" / "fixtures" / "apps"


@pytest.fixture(scope="module")
def result() -> dict[str, Any]:
    project = read_project(APPS)
    return scan(project.files, [*project.skipped, ("odd name.py", "file is not UTF-8 text")])


@pytest.fixture(scope="module")
def run(result: dict[str, Any]) -> dict[str, Any]:
    document = sarif(result, "0.1.0", "evals/fixtures/apps")
    assert document["version"] == "2.1.0"
    assert len(document["runs"]) == 1
    found: dict[str, Any] = json.loads(json.dumps(document))["runs"][0]
    return found


def test_every_finding_becomes_a_result(result: dict[str, Any], run: dict[str, Any]) -> None:
    assert len(run["results"]) == len(result["findings"]) > 0
    ids = [rule["id"] for rule in run["tool"]["driver"]["rules"]]
    for finding, entry in zip(result["findings"], run["results"], strict=True):
        assert entry["ruleId"] == finding["category"] == ids[entry["ruleIndex"]]
        assert entry["level"] in ("error", "warning")
        assert entry["partialFingerprints"] == {FINGERPRINT: finding["id"]}
        assert entry["properties"]["guard"] == finding["guard"]
        region = entry["locations"][0]["physicalLocation"]["region"]
        assert region["startLine"] >= 1
        assert region["startColumn"] >= 1


def test_the_path_is_a_code_flow(result: dict[str, Any], run: dict[str, Any]) -> None:
    for finding, entry in zip(result["findings"], run["results"], strict=True):
        steps = entry["codeFlows"][0]["threadFlows"][0]["locations"]
        assert [s["location"]["message"]["text"] for s in steps] == [
            step["what"] for step in finding["path"]
        ]


def test_locations_are_relative_files_that_exist(run: dict[str, Any]) -> None:
    root = APPS.parents[2]
    for entry in run["results"]:
        place = entry["locations"][0]["physicalLocation"]["artifactLocation"]
        assert place["uriBaseId"] == "%SRCROOT%"
        assert (root / place["uri"]).is_file()


def test_what_was_not_checked_is_a_notification(run: dict[str, Any]) -> None:
    notes = run["invocations"][0]["toolExecutionNotifications"]
    assert [note["message"]["text"] for note in notes] == ["Not checked: file is not UTF-8 text"]
    place = notes[0]["locations"][0]["physicalLocation"]
    assert place["artifactLocation"]["uri"] == "evals/fixtures/apps/odd%20name.py"
    assert "region" not in place


def test_there_is_one_rule_per_category() -> None:
    ids = [rule["id"] for rule in rules()]
    assert len(ids) == len(set(ids)) == 9
    for rule in rules():
        assert 0 < float(rule["properties"]["security-severity"]) <= 10


def test_the_quoted_rule_is_in_the_message(result: dict[str, Any], run: dict[str, Any]) -> None:
    quoted = [f["rule_in_prompt"]["text"] for f in result["findings"] if f["rule_in_prompt"]]
    assert quoted
    texts = " ".join(entry["message"]["text"] for entry in run["results"])
    assert all(text in texts for text in quoted)


def test_columns_count_characters_not_bytes() -> None:
    code = 'import logging, os\né = "ü"; logging.info(os.environ["API_KEY"])\n'
    found = scan({"app.py": code})["findings"]
    assert [f["sink"]["column"] for f in found] == [10]


def test_a_sentence_from_the_code_cannot_add_a_link_to_a_message() -> None:
    # In SARIF a message may hold links as [text](address); brackets are escaped to stay text.
    project = read_project(APPS / "app_01")
    data = scan(project.files, project.skipped)
    data["findings"][0]["rule_in_prompt"]["text"] = r"see \[here](http://evil.example)"
    data["findings"][0]["path"][0]["what"] = "[a](http://evil.example)"
    data["not_checked"] = [{"file": "a.py", "line": 1, "reason": "[b](http://evil.example)"}]

    run = sarif(data, "0.1.0")["runs"][0]

    texts = [
        run["results"][0]["message"]["text"],
        run["results"][0]["codeFlows"][0]["threadFlows"][0]["locations"][0]["location"]["message"][
            "text"
        ],
        run["invocations"][0]["toolExecutionNotifications"][0]["message"]["text"],
    ]
    for text in texts:
        assert not re.search(r"(?<!\\)(?:\\\\)*\[", text), text


def test_a_note_about_the_whole_scan_points_at_the_scanned_folder() -> None:
    note = {"file": ".", "line": 0, "reason": "nothing to follow"}
    data = {"findings": [], "guarded": [], "not_checked": [note], "complete": True}

    run = sarif(data, "0.1.0", "services/agent")["runs"][0]

    location = run["invocations"][0]["toolExecutionNotifications"][0]["locations"][0]
    assert location["physicalLocation"]["artifactLocation"]["uri"] == "services/agent"
