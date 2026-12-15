"""Names of things outside the project, in full and short."""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

import agent_capability_scanner.core
from agent_capability_scanner.core import names as names_module
from agent_capability_scanner.core.catalog import providers, sinks
from agent_capability_scanner.core.interpreter import Interpreter, run_analysis
from agent_capability_scanner.core.names import MAX_MADE, Names, TooManyNamesError
from agent_capability_scanner.core.project import Project
from agent_capability_scanner.core.values import Inst, Site

SITE = Site("app.py", 1, 0)
DOTTED = re.compile(r"[A-Za-z_]\w*(\.\w+){2,}")
# Names the analyzer gives to something itself. The code it reads cannot have them.
OWN = {"langchain.agents.middleware.approvals", "rich.Console.input"}


def names(source: str = "", *, short: bool = False) -> Names:
    return Names([ast.parse(source)], short=short)


def read(known: Names, path: str) -> str:
    """The name of `path` when the code reads it one attribute at a time."""
    first, *rest = path.split(".")
    found = first
    for name in rest:
        found = known.attribute(found, name)
    return found


def read_member(known: Names, kind: str, chain: str) -> str:
    inst = Inst(kind, SITE)
    for name in chain.split("."):
        inst = Inst(kind, SITE, known.member(inst, name))
    return inst.member


def compared_names() -> list[str]:
    """Every name of three or more parts that is written in the code of the analyzer.

    A new one that is not in the catalog has to be added to `STARTS` in `catalog`.
    """
    chains = {*providers.OPENAI_METHODS, *providers.ANTHROPIC_METHODS}
    found: set[str] = set()
    for file in Path(agent_capability_scanner.core.__path__[0]).rglob("*.py"):
        for node in ast.walk(ast.parse(file.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                found |= {node.value} if DOTTED.fullmatch(node.value) else set()
    return sorted(found - chains - OWN)


@pytest.mark.parametrize("path", compared_names())
def test_a_name_the_analyzer_compares_with_is_never_shortened(path: str) -> None:
    assert read(names(short=True), path) == path


@pytest.mark.parametrize(
    ("kind", "chain"),
    [
        *((providers.OPENAI, chain) for chain in sorted(providers.OPENAI_METHODS)),
        *((providers.ANTHROPIC, chain) for chain in sorted(providers.ANTHROPIC_METHODS)),
        ("twilio", "api.messages.create"),
        (f"{sinks.RESOURCE}s3", "meta.client.put_object"),
    ],
)
def test_a_member_a_handler_asks_for_is_never_shortened(kind: str, chain: str) -> None:
    assert read_member(names(short=True), kind, chain) == chain


def test_names_are_kept_in_full() -> None:
    known = names("import lib")
    assert read(known, "lib.a.b.c") == "lib.a.b.c"
    assert read_member(known, "lib.Client", "a.b.c") == "a.b.c"


def test_a_name_stops_growing_at_a_length() -> None:
    known = names("import lib")
    assert read(known, "lib" + ".next" * 30) == "lib" + ".next" * 10
    assert read_member(known, "lib.Client", ".".join(["next"] * 30)) == ".".join(["next"] * 6)


def test_a_short_name_has_its_start_and_its_last_part() -> None:
    known = names("import lib.tree", short=True)
    assert read(known, "lib.tree.a") == "lib.tree..a"
    assert read(known, "lib.tree.a.b.c") == "lib.tree..c"
    assert read_member(known, "lib.Client", "a.b.c") == ".c"


def test_a_name_somebody_wrote_is_not_shortened() -> None:
    known = names("import lib\nlib.tree.walk(x.left.right)", short=True)
    assert read(known, "lib.tree.walk") == "lib.tree.walk"
    assert read(known, "lib.left.right") == "lib.left.right"
    assert read(known, "lib.right.left") == "lib..left"
    assert read_member(known, "lib.Client", "left.right") == "left.right"


def test_too_many_names_end_the_run() -> None:
    known = names("import lib")
    for n in range(MAX_MADE):
        known.attribute("lib.a", f"b{n}")
    with pytest.raises(TooManyNamesError):
        known.attribute("lib.a", "c")
    known.limited = False
    assert known.attribute("lib.a", "d") == "lib.a.d"


def test_a_written_name_does_not_count() -> None:
    known = names("import lib\n" + "\n".join(f"lib.a.b{n}" for n in range(MAX_MADE + 1)))
    for n in range(MAX_MADE + 1):
        known.attribute("lib.a", f"b{n}")
    assert not known.made


def test_the_analysis_starts_again_with_short_names(monkeypatch: pytest.MonkeyPatch) -> None:
    files = {"app.py": "import lib\n\nfirst = lib.a\nsecond = first.b\nthird = second.c\n"}
    full = run_analysis(Project(files))
    assert not full.names.short
    assert {repr(atom) for atom in full.module_env["app"]["third"]} == {"Ext(path='lib.a.b.c')"}
    monkeypatch.setattr(names_module, "MAX_MADE", 1)
    short = run_analysis(Project(files))
    assert short.names.short
    assert {repr(atom) for atom in short.module_env["app"]["third"]} == {"Ext(path='lib..c')"}


def test_the_second_try_knows_nothing_of_the_first(monkeypatch: pytest.MonkeyPatch) -> None:
    source = (
        "import lib\n\nclass A:\n    pass\n\nclass B(A):\n    pass\n\na = lib.a\nb = a.b\nc = b.c\n"
    )
    known: list[dict[str, tuple[str, ...]]] = []
    run = Interpreter.run

    def noted(interp: Interpreter) -> None:
        known.append(dict(interp.project.base_quals))
        run(interp)

    monkeypatch.setattr(Interpreter, "run", noted)
    monkeypatch.setattr(names_module, "MAX_MADE", 1)
    interp = run_analysis(Project({"app.py": source}))
    assert known == [{}, {}]
    assert interp.project.base_quals["app:B"] == ("app:A",)
