"""What a regular expression written in the code lets through, read from its parse tree.

Nothing here runs a pattern on data from the project being scanned: the pattern is parsed and
its tree is inspected.
"""

from __future__ import annotations

import re
import warnings
from collections.abc import Iterable
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

MAX_PATTERN = 1000
ASCII = frozenset(range(128))
DIGITS = frozenset(range(48, 58))
WORD = DIGITS | frozenset(range(65, 91)) | frozenset(range(97, 123)) | {95}
SPACE = frozenset({9, 10, 11, 12, 13, 32})
CATEGORIES = {
    "CATEGORY_DIGIT": DIGITS,
    "CATEGORY_NOT_DIGIT": ASCII - DIGITS,
    "CATEGORY_WORD": WORD,
    "CATEGORY_NOT_WORD": ASCII - WORD,
    "CATEGORY_SPACE": SPACE,
    "CATEGORY_NOT_SPACE": ASCII - SPACE,
}
REPEATS = {"MAX_REPEAT", "MIN_REPEAT", "POSSESSIVE_REPEAT"}


@dataclass(frozen=True)
class Shape:
    """What text has to look like to match.

    `starts` and `ends` are the fixed texts it has to begin and end with, one for each
    alternative, as far as the pattern is tied to that side. `chars` are the ASCII characters
    that may occur in it, or None when it is not tied to both sides. `fixed` means the pattern
    only lists whole texts.
    """

    starts: tuple[str, ...] = ("",)
    ends: tuple[str, ...] = ("",)
    chars: frozenset[int] | None = None
    fixed: bool = False

    def allows(self, characters: str) -> bool:
        return self.chars is None or any(ord(c) in self.chars for c in characters)


@lru_cache(maxsize=1024)
def shape(pattern: str, method: str) -> Shape | None:
    """The shape of text accepted by `re.<method>(pattern, text)`, or None if unreadable."""
    tree = _parse(pattern)
    if tree is None:
        return None
    shapes = [_arm_shape(arm, method) for arm in _arms(tree)]
    chars: frozenset[int] | None = frozenset()
    for found in shapes:
        chars = None if chars is None or found.chars is None else chars | found.chars
    return Shape(
        tuple(sorted({text for s in shapes for text in s.starts})),
        tuple(sorted({text for s in shapes for text in s.ends})),
        chars,
        all(s.fixed for s in shapes),
    )


def matches_every(pattern: str, characters: str) -> bool:
    """Whether the pattern finds each of these characters, wherever it stands."""
    tree = _parse(pattern)
    if tree is None or len(tree) != 1:
        return False
    allowed = _chars(tree)
    name, value = str(tree[0][0]), tree[0][1]
    if name in REPEATS and value[0] > 1:
        return False
    return name in REPEATS | {"IN", "ANY", "NOT_LITERAL"} and all(
        ord(c) in allowed for c in characters
    )


def _parse(pattern: str) -> list[Any] | None:
    if len(pattern) > MAX_PATTERN:
        return None
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            return list(re._parser.parse(pattern))  # type: ignore[attr-defined]
    except (re.error, RecursionError, OverflowError, ValueError):
        return None


def _arms(tree: list[Any]) -> list[list[Any]]:
    """The alternatives of a pattern, each as one sequence: `a(b|c)?` is `a`, `ab` and `ac`.

    The parser itself turns `web-01|web-02` into `web-0[12]`, so small sets are split too.
    """
    arms: list[list[Any]] = [[]]
    for item in tree:
        name, value = str(item[0]), item[1]
        if name == "SUBPATTERN":
            inner = _arms(list(value[3]))
        elif name == "BRANCH":
            inner = [arm for branch in value[1] for arm in _arms(list(branch))]
        elif name == "IN" and len(value) <= 10 and all(str(v[0]) == "LITERAL" for v in value):
            inner = [[v] for v in value]
        elif name in REPEATS and value[0] == 0 and value[1] == 1:
            inner = [[], *_arms(list(value[2]))]
        else:
            inner = [[item]]
        if len(arms) * len(inner) > 64:
            inner = [[item]]
        arms = [left + right for left in arms for right in inner]
    return arms


def _arm_shape(items: list[Any], method: str) -> Shape:
    tied_start = method in ("match", "fullmatch")
    tied_end = method == "fullmatch"
    body = [item for item in items if str(item[0]) not in ("ASSERT", "ASSERT_NOT")]
    if body and _is_at(body[0], ("AT_BEGINNING", "AT_BEGINNING_STRING")):
        tied_start, body = True, body[1:]
    if body and _is_at(body[-1], ("AT_END", "AT_END_STRING")):
        tied_end, body = True, body[:-1]
    body = [item for item in body if str(item[0]) != "AT"]
    start = _literals(body) if tied_start else ""
    end = _literals(body[::-1])[::-1] if tied_end else ""
    if not (tied_start and tied_end):
        return Shape((start,), (end,))
    fixed = all(str(item[0]) == "LITERAL" for item in body)
    return Shape((start,), (end,), _chars(body), fixed)


def _is_at(item: Any, names: tuple[str, ...]) -> bool:
    return str(item[0]) == "AT" and str(item[1]) in names


def _literals(items: Iterable[Any]) -> str:
    text = ""
    for item in items:
        if str(item[0]) != "LITERAL":
            break
        text += chr(item[1])
    return text


def _chars(items: Iterable[Any]) -> frozenset[int]:
    found: set[int] = set()
    for item in items:
        name, value = str(item[0]), item[1]
        if name == "LITERAL":
            found |= {value} & ASCII
        elif name == "NOT_LITERAL":
            found |= ASCII - {value}
        elif name == "IN":
            found |= _set(value)
        elif name in REPEATS:
            found |= _chars(value[2])
        elif name == "SUBPATTERN":
            found |= _chars(value[3])
        elif name == "ATOMIC_GROUP":
            found |= _chars(value)
        elif name == "BRANCH":
            for branch in value[1]:
                found |= _chars(branch)
        elif name in ("AT", "ASSERT", "ASSERT_NOT"):
            continue
        else:
            return ASCII
    return frozenset(found)


def _set(items: Iterable[Any]) -> frozenset[int]:
    found: set[int] = set()
    negated = False
    for item in items:
        name, value = str(item[0]), item[1]
        if name == "NEGATE":
            negated = True
        elif name == "LITERAL":
            found |= {value} & ASCII
        elif name == "RANGE":
            found |= set(range(value[0], min(value[1], 127) + 1))
        elif name == "CATEGORY":
            found |= CATEGORIES.get(str(value), ASCII)
    return ASCII - found if negated else frozenset(found)
