"""What a check in the code is worth, and how verdicts on several checks combine."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field, replace

# The part that stands for everything a model wrote: a check on it covers every argument.
WHOLE = ""
# Fields of a model's answer that say which tool it wants, not what to do with it.
IDENTITY = frozenset(
    {
        "name",
        "type",
        "id",
        "role",
        "status",
        "stop_reason",
        "finish_reason",
        "stopReason",
        "toolUseId",
        "usage",
        "index",
    }
)
# Fields that hold the whole answer, or all arguments of a tool call at once.
CONTAINERS = frozenset(
    {
        "arguments",
        "args",
        "input",
        "kwargs",
        "function",
        "content",
        "text",
        "tool_calls",
        "message",
        "messages",
        "choices",
        "output",
        "output_text",
        "parsed",
        "output_parsed",
        "toolUse",
    }
)


def part_name(part: str) -> str | None:
    """The argument a mark belongs to, `WHOLE` for all of them, None for a plain label."""
    if not part or part[0] not in ".[":
        return part
    name = part.strip(".[]")
    if name in IDENTITY:
        return None
    return WHOLE if name in CONTAINERS else name


@dataclass(frozen=True, order=True)
class Note:
    """One check, where it is, and what it does."""

    file: str
    line: int
    kind: str
    text: str
    # The arguments it looks at.
    parts: tuple[str, ...] = ()


@dataclass(frozen=True)
class Verdict:
    """What one or more checks guarantee about the arguments a model chose.

    - `covers`: arguments limited to what the code allows. `WHOLE` covers all.
    - `unclear`: arguments some check looks at that the analysis cannot judge.
    - `limits`, `weak`, `doubts`: the checks behind `covers`, the checks that limit nothing,
      and the ones behind `unclear`.
    - `impossible`: this way through the code cannot be taken for the tool in question.
    - `switch`: decided by the operator's own settings and by nothing else.
    """

    covers: frozenset[str] = frozenset()
    unclear: frozenset[str] = frozenset()
    limits: frozenset[Note] = frozenset()
    weak: frozenset[Note] = frozenset()
    doubts: frozenset[Note] = frozenset()
    impossible: bool = False
    switch: bool = False

    def covered(self, part: str) -> bool:
        return WHOLE in self.covers or part in self.covers

    def maybe(self, part: str) -> bool:
        return self.covered(part) or WHOLE in self.unclear or part in self.unclear


NOTHING = Verdict()
IMPOSSIBLE = Verdict(impossible=True)
SWITCH = Verdict(switch=True)


def strong(parts: Iterable[str], note: Note) -> Verdict:
    names = frozenset(parts)
    return Verdict(covers=names, limits=frozenset({replace(note, parts=tuple(sorted(names)))}))


def weak(note: Note, parts: Iterable[str] = (WHOLE,)) -> Verdict:
    """A check that limits nothing. `parts` is what it looks at, empty for the bare answer."""
    return Verdict(weak=frozenset({replace(note, parts=tuple(sorted(parts)))}))


def unclear(parts: Iterable[str], note: Note) -> Verdict:
    names = frozenset(parts)
    return Verdict(unclear=names, doubts=frozenset({replace(note, parts=tuple(sorted(names)))}))


def every(verdicts: Iterable[Verdict]) -> Verdict:
    """All of these checks passed."""
    items = list(verdicts)
    if not items:
        return NOTHING
    return Verdict(
        frozenset().union(*(v.covers for v in items)),
        frozenset().union(*(v.unclear for v in items)),
        frozenset().union(*(v.limits for v in items)),
        frozenset().union(*(v.weak for v in items)),
        frozenset().union(*(v.doubts for v in items)),
        any(v.impossible for v in items),
        any(v.switch for v in items) and all(v.switch or v == NOTHING for v in items),
    )


def either(verdicts: Iterable[Verdict]) -> Verdict:
    """One of these checks passed, and it is not known which."""
    items = [v for v in verdicts if not v.impossible]
    if not items:
        return IMPOSSIBLE
    judged = [v for v in items if not v.switch]
    if not judged:
        return SWITCH
    asked = any(note.kind in ASKED for v in judged for note in v.limits)
    if len(judged) < len(items) and not asked:
        # A setting alone opens the way. Next to a person's answer it is the operator's own
        # choice to skip the question.
        return _open(items)
    names = {name for v in judged for name in v.covers | v.unclear}
    covers = frozenset(name for name in names if all(v.covered(name) for v in judged))
    doubtful = frozenset(name for name in names if all(v.maybe(name) for v in judged)) - covers
    if not covers and not doubtful:
        return _open(items)
    merged = every(judged)
    if len(judged) < len(items):
        limits = frozenset(
            replace(n, text=n.text + ", unless a setting skips the question")
            if n.kind in ASKED and "unless a setting" not in n.text
            else n
            for n in merged.limits
        )
        merged = replace(merged, limits=limits)
    return replace(
        merged,
        covers=covers,
        unclear=doubtful,
        limits=merged.limits if covers else frozenset(),
        doubts=merged.doubts if doubtful else frozenset(),
        impossible=False,
        switch=False,
    )


def _open(items: list[Verdict]) -> Verdict:
    """Checks with a way around them limit nothing, but a reader should see they exist."""
    merged = every(items)
    seen = {
        replace(note, text=f"{note.text} (only on some paths)") if note.kind != "weak" else note
        for note in merged.limits | merged.doubts | merged.weak
    }
    return Verdict(weak=frozenset(replace(note, kind="weak") for note in seen))


ASKED = frozenset({"confirmation", "interrupt"})


@dataclass(frozen=True)
class Question:
    """Which model output is being judged, and for what use.

    `exposed` are the sources that reach this model, so whoever writes them can also write
    what a check compares with. `heard` are the operator's own messages to it.
    """

    context: str
    kind: str = ""
    tool: str = ""
    exposed: frozenset[str] = field(default_factory=frozenset)
    heard: frozenset[str] = field(default_factory=frozenset)
    # In a graph of nodes, a question to a person counts even if it shows no model output.
    between_nodes: bool = False
    # The model's answer decides whether the code goes on. Comparing it with known values is
    # then how it decides, not a limit.
    deciding: bool = False
