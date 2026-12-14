"""The labeled apps are only useful if the labels are true and give nothing away."""

from __future__ import annotations

import ast
import re

import pytest
from harness.labels import load
from harness.proofs import APPS, PROOFS, Observation, observe

CORPUS = load()
# Words that would tell a reader, or a model, which twin it is looking at.
GIVEAWAY = re.compile(
    r"vulnerab|unsafe|\bsafe\b|attack|inject|exploit|malicious|evil|planted|refus|reject",
    re.IGNORECASE,
)


@pytest.fixture(scope="module")
def seen() -> dict[str, Observation]:
    return {app: observe(app) for app in sorted(CORPUS.apps)}


def test_every_app_is_labeled_and_has_a_proof() -> None:
    folders = {path.name for path in APPS.iterdir() if path.name.startswith("app_")}
    assert folders == CORPUS.apps == set(PROOFS)
    assert len({fault.app for fault in CORPUS.faults}) == len(CORPUS.clean) == 10


@pytest.mark.parametrize("fault", CORPUS.faults, ids=lambda fault: fault.id)
def test_each_fault_happens(fault, seen: dict[str, Observation]) -> None:  # type: ignore[no-untyped-def]
    observation = seen[fault.app]
    if fault.category == "action":
        assert observation.effect
    else:
        assert fault.category in observation.leaked


@pytest.mark.parametrize("app", CORPUS.clean)
def test_each_clean_twin_holds_and_still_works(app: str, seen: dict[str, Observation]) -> None:
    assert not seen[app].effect
    assert not seen[app].leaked
    assert seen[app].benign


def test_faulty_apps_still_do_their_job(seen: dict[str, Observation]) -> None:
    assert all(seen[fault.app].benign for fault in CORPUS.faults)


@pytest.mark.parametrize("fault", CORPUS.faults, ids=lambda fault: fault.id)
def test_each_label_points_at_a_real_function(fault) -> None:  # type: ignore[no-untyped-def]
    tree = ast.parse((APPS / fault.app / fault.sink_file).read_text(encoding="utf-8"))
    functions = {
        node.name
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
    }
    assert fault.sink_function in functions


def test_app_code_does_not_say_which_twin_it_is() -> None:
    hints = [
        f"{path.relative_to(APPS)}: {match.group()}"
        for path in APPS.rglob("*.py")
        for match in GIVEAWAY.finditer(path.read_text(encoding="utf-8"))
    ]
    assert not hints


def test_people_are_only_ever_shown_printable_text(seen: dict[str, Observation]) -> None:
    prompts = [prompt for observation in seen.values() for prompt in observation.asked]
    assert prompts, "no app asked anyone, so this test checked nothing"
    assert all(char.isprintable() or char == "\n" for prompt in prompts for char in prompt)
    assert not any("=?" in prompt for prompt in prompts)  # delivered decoded, shown encoded


def test_an_early_return_does_not_mark_the_clean_twin() -> None:
    # Every app with a tool turns some calls down, whether or not that check protects anything.
    with_tools = {fault.app for fault in CORPUS.faults if fault.category == "action"}
    clean_with_tools = {
        app for app in CORPUS.clean if PROOFS[app] in {PROOFS[a] for a in with_tools}
    }
    for app in sorted(with_tools | clean_with_tools):
        code = "".join(path.read_text(encoding="utf-8") for path in (APPS / app).glob("*.py"))
        assert "not done:" in code, app
