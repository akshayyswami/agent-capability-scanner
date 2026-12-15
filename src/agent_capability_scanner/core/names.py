"""Names of things outside the project: `httpx.Client`, or the `chat.completions` of a client.

`node = node.next` in a loop reads `next` of everything it has read before. With a few such
attributes in a recursive function, every step doubles or triples the number of names, and
longer names say nothing new. A project of 40,000 lines made more than a hundred thousand.

Names are therefore kept in full up to a length, as long as a project does not make too many
that nobody wrote. When it does, the analysis starts again with short names. A name that
somebody wrote, or that the catalog may know, is still kept in full. Any other keeps where it
starts and its last part: `lib.a.b.c.d` becomes `lib..d`.
"""

from __future__ import annotations

import ast
import builtins
from collections.abc import Iterable

from agent_capability_scanner.core import catalog
from agent_capability_scanner.core.catalog.base import starts
from agent_capability_scanner.core.values import Inst

# Longest names kept apart; a longer one stands for the same thing. The longest member in
# the catalog is `beta.chat.completions.parse`.
MAX_DOTS = 10
MAX_MEMBER_DOTS = 5
# How many names that nobody wrote a project can make before they are kept short.
MAX_MADE = 1000


class TooManyNamesError(Exception):
    """The code makes more names than are worth keeping apart."""


class Names:
    def __init__(self, trees: Iterable[ast.Module], *, short: bool = False) -> None:
        self.short = short
        # Whether too many names end the run.
        self.limited = True
        # Names that nobody wrote. Only counted while names are kept in full.
        self.made: set[str] = set()
        # What the project imports, and every step on the way there.
        self._imported = {f"builtins.{name}" for name in dir(builtins)}
        # Chains of attributes in the code: `x.a.b.c` has `a`, `b`, `c`, `a.b`, `b.c`, `a.b.c`.
        self._written: set[str] = set()
        self._paths: dict[tuple[str, str], str] = {}
        self._members: dict[tuple[str, str, str], str] = {}
        for tree in trees:
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        self._imported.update(starts(alias.name))
                elif isinstance(node, ast.ImportFrom) and not node.level:
                    for alias in node.names:
                        self._imported.update(starts(f"{node.module}.{alias.name}"))
                elif isinstance(node, ast.Attribute):
                    self._written.update(_chains(node))

    def attribute(self, path: str, name: str) -> str:
        """The name of `path.name`."""
        found = self._paths.get((path, name))
        if found is None:
            full = path if path.count(".") >= MAX_DOTS else f"{path}.{name}"
            found = self._paths[path, name] = self._choose(full, self._short_path(path, name))
        return found

    def member(self, inst: Inst, name: str) -> str:
        """The member that `name` of this object is: `chat.completions` and `create`."""
        key = (inst.kind, inst.member, name)
        found = self._members.get(key)
        if found is None:
            full = f"{inst.member}.{name}" if inst.member else name
            if inst.member.count(".") >= MAX_MEMBER_DOTS:
                full = inst.member
            short = full if full in self._written else catalog.short_member(inst, full)
            found = self._members[key] = self._choose(full, short)
        return found

    def _choose(self, full: str, short: str) -> str:
        if self.short:
            return short
        if short != full:
            self.made.add(full)
            if self.limited and len(self.made) > MAX_MADE:
                raise TooManyNamesError
        return full

    def _short_path(self, path: str, name: str) -> str:
        if ".." in path:
            return f"{path.partition('..')[0]}..{name}"
        full = f"{path}.{name}"
        start = max(
            (s for s in starts(full) if s in self._imported or catalog.may_know(s)),
            key=len,
            default=path.partition(".")[0],
        )
        rest = full[len(start) + 1 :]
        if not rest or rest in self._written:
            return full
        return f"{start}..{name}"


def _chains(node: ast.Attribute) -> list[str]:
    found = [node.attr]
    inner = node.value
    while isinstance(inner, ast.Attribute):
        found.append(f"{inner.attr}.{found[-1]}")
        inner = inner.value
    return found
