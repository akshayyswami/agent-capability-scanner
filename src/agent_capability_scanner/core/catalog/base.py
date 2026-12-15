"""What a catalog handler sees of a call, and helpers shared by the handlers."""

from __future__ import annotations

import ast
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING

from agent_capability_scanner.core.values import (
    ANY_KEY,
    CONTENTS,
    ELEMENTS,
    EMPTY,
    KEYS,
    Atom,
    DictV,
    Inst,
    ListV,
    Site,
    Taint,
    Values,
    constants,
    strings,
)

if TYPE_CHECKING:
    from agent_capability_scanner.core.interpreter import Args, Frame, Interpreter
    from agent_capability_scanner.core.record import Heap

MISSING = object()


@dataclass
class CallCtx:
    """One call as a handler sees it: the evaluated arguments and the analysis services."""

    interp: Interpreter
    frame: Frame
    node: ast.Call | None
    site: Site
    args: Args

    def arg(self, index: int, name: str) -> Values:
        """The value passed as positional `index` or as keyword `name`, whichever was used."""
        pos = self.args.pos
        if 0 <= index < len(pos):
            return pos[index]
        if name in self.args.kw:
            return self.args.kw[name]
        found: set[Atom] = set(self.args.star) if index >= len(pos) else set()
        for atom in self.args.kwstar:
            if isinstance(atom, DictV):
                found |= self.interp.heap.get(atom.site, f"k:{name}")
                found |= self.interp.heap.get(atom.site, ANY_KEY)
            else:
                found.add(atom)
        return frozenset(found)

    def has(self, index: int, name: str) -> bool:
        return (
            0 <= index < len(self.args.pos)
            or name in self.args.kw
            or bool(self.args.star)
            or bool(self.args.kwstar)
        )

    def keyword(self, name: str) -> object:
        """A keyword argument written as a literal, or MISSING."""
        if self.node is None:
            return MISSING
        for keyword in self.node.keywords:
            if keyword.arg == name and isinstance(keyword.value, ast.Constant):
                return keyword.value.value
        return MISSING

    def strings(self, index: int, name: str) -> list[str]:
        return strings(self.arg(index, name))

    def deep(self, values: Values) -> Values:
        return self.interp.deep(values)

    def everything(self) -> Values:
        return self.interp.deep(self.args.all())

    def source(self, kind: str, api: str, site: Site | None = None) -> Taint:
        taint = self.interp.source(self.frame, site or self.site, kind, api)
        self.interp.record.sources[taint.node].asked_with.update(self.everything())
        return taint

    def effect(
        self,
        kind: str,
        api: str,
        arguments: Mapping[str, Values],
        detail: Mapping[str, str | bool] | None = None,
        requires_model: tuple[str, ...] = (),
    ) -> None:
        self.interp.effect(self.frame, self.site, kind, api, arguments, detail, requires_model)

    def new(self, kind: str, contents: Values = EMPTY, site: Site | None = None) -> Inst:
        where = site or self.site
        self.interp.heap_add(
            where, CONTENTS, frozenset(a for a in contents if isinstance(a, Taint))
        )
        return Inst(kind, where)

    def present(self, names: Mapping[str, tuple[int, str]]) -> dict[str, Values]:
        """The arguments that were passed, by name: {"url": (0, "url")}."""
        return {label: self.arg(i, n) for label, (i, n) in names.items() if self.has(i, n)}

    def keywords(self, *skip: str) -> dict[str, Values]:
        """The keyword arguments by name, including those unpacked with `**`."""
        found = {name: values for name, values in self.args.kw.items() if name not in skip}
        for atom in self.args.kwstar:
            if not isinstance(atom, DictV):
                found["**"] = found.get("**", EMPTY) | {atom}
                continue
            for entry, held in self.interp.heap.entries(atom.site).items():
                name = entry[2:] if entry.startswith("k:") else "**" if entry == ANY_KEY else ""
                if name and name not in skip:
                    found[name] = found.get(name, EMPTY) | frozenset(held)
        return found

    def not_checked(self, reason: str) -> None:
        self.interp.not_checked(self.frame, self.site, reason)


ExtHandler = Callable[[CallCtx], Values]
InstHandler = Callable[[Inst, CallCtx], Values | None]


def register(table: dict[str, ExtHandler], *paths: str) -> Callable[[ExtHandler], ExtHandler]:
    def decorator(handler: ExtHandler) -> ExtHandler:
        for path in paths:
            table[path] = handler
        return handler

    return decorator


def starts(path: str) -> list[str]:
    """`a.b.c` gives `a`, `a.b` and `a.b.c`."""
    parts = path.split(".")
    return [".".join(parts[: count + 1]) for count in range(len(parts))]


def method(inst: Inst) -> str:
    """The method name of a call on an outside object: `chat.completions.create` -> `create`."""
    return inst.member.rsplit(".", 1)[-1]


def dict_lookup(heap: Heap, atom: DictV, key: Values) -> Values:
    entries = heap.entries(atom.site)
    names = constants(key)
    found: set[Atom] = set(entries.get(ANY_KEY, ()))
    if names:
        for name in names:
            found |= entries.get(f"k:{name}", set())
    else:
        for entry, values in entries.items():
            if entry.startswith("k:"):
                found |= values
    return frozenset(found)


def put_entry(interp: Interpreter, site: Site, key: Values, values: Values) -> None:
    names = constants(key)
    if names:
        for name in names:
            interp.heap_add(site, f"k:{name}", values)
    else:
        interp.heap_add(site, ANY_KEY, values)
    interp.heap_add(site, KEYS, key)


def merge_dicts(interp: Interpreter, site: Site, values: Values) -> None:
    """Copy every entry of the dicts in `values` into the dict at `site`."""
    for atom in values:
        if isinstance(atom, DictV):
            interp.heap.merge(site, atom.site)
        elif isinstance(atom, Taint):
            interp.heap_add(site, ANY_KEY, frozenset({atom}))


def new_list(interp: Interpreter, site: Site, elements: Values) -> Values:
    interp.heap_add(site, ELEMENTS, elements)
    return frozenset({ListV(site)})


def tagged(site: Site, tag: str) -> Site:
    return Site(site.file, site.line, site.col, tag)
