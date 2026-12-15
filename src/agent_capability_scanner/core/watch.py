"""Which calling contexts have read which values, so the analysis can leave out repeated work.

Evaluating a context a second time gives the same values if nothing it has read is different.
The interpreter therefore evaluates a context again only when a place it has read was written
since. A place is a name in one of the tables below, or any other value that can be a key.
"""

from __future__ import annotations

from collections.abc import Hashable, Iterable, Set
from typing import Any

from agent_capability_scanner.core.values import EMPTY, Atom, Site, Values

# A function analysed for one call site: (function, call site, tag). A function nobody in
# the project calls is analysed once with no call site, as an entry point.
CtxKey = tuple[str, Site | None, str]
Place = Hashable


class Cells[K: Hashable](dict[K, Values]):
    """Values by name. Compared by identity, so that a table can be part of a place."""

    __slots__ = ("version",)
    __hash__ = object.__hash__  # type: ignore[assignment]

    def __init__(self) -> None:
        # Goes up with every change.
        self.version = 0

    def __eq__(self, other: object) -> bool:
        return self is other


class Watch:
    """The reads and writes of the running evaluation, and the contexts to evaluate again."""

    def __init__(self) -> None:
        self.stale: set[CtxKey] = set()
        # Whether a value grew. This is what decides that another round is needed.
        self.changed = False
        self._readers: dict[Place, set[CtxKey]] = {}
        self._known: dict[CtxKey, set[Place]] = {}
        self._seen: set[Place] = set()
        self._again = False

    # One evaluation ---------------------------------------------------------------------

    def start(self) -> None:
        self._seen = set()
        self._again = False

    def stop(self, key: CtxKey) -> None:
        known = self._known.setdefault(key, set())
        for place in self._seen - known:
            self._readers.setdefault(place, set()).add(key)
        known |= self._seen
        self._seen = set()
        # What the evaluation read after its own write, it has already seen.
        if self._again:
            self.stale.add(key)
        else:
            self.stale.discard(key)

    def read(self, place: Place) -> None:
        self._seen.add(place)

    def read_all(self, places: Iterable[Place]) -> None:
        self._seen.update(places)

    def wrote(self, place: Place) -> None:
        if place in self._seen:
            self._again = True
        readers = self._readers.get(place)
        if readers:
            self.stale |= readers

    # Tables -----------------------------------------------------------------------------

    def get[K: Hashable](self, table: Cells[K], name: K) -> Values | None:
        self._seen.add((table, name))
        return table.get(name)

    def every[K: Hashable](self, table: Cells[K]) -> Cells[K]:
        """The whole table, for code that goes through its names."""
        self._seen.add(table)
        return table

    def grow[K: Hashable](self, table: Cells[K], name: K, values: Set[Atom]) -> bool:
        """Add values to a name. True if there was something new."""
        held = table.get(name)
        if held is None:
            held = table[name] = EMPTY
            self._wrote_name(table, name)
        if values <= held:
            return False
        table[name] = held | values if held else frozenset(values)
        self.changed = True
        self._wrote_name(table, name)
        return True

    def replace(self, table: dict[Any, Any], name: Hashable, value: object, place: Place) -> None:
        """Set a name that keeps its last value only.

        Writers count as readers: when two contexts set different values, both run in every
        round, and the later one has the last word each time.
        """
        if name not in table or table[name] != value:
            table[name] = value
            self.wrote(place)
        self._seen.add(place)

    def _wrote_name(self, table: Cells[Any], name: Hashable) -> None:
        table.version += 1
        self.wrote((table, name))
        self.wrote(table)
