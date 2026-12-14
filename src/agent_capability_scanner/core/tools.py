"""Read a tool list: the dicts given to a model SDK, or the tools given to a framework."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from agent_capability_scanner.core.catalog import providers
from agent_capability_scanner.core.values import (
    ELEMENTS,
    Atom,
    DictV,
    Func,
    Inst,
    ListV,
    Obj,
    Site,
    Values,
    strings,
)

if TYPE_CHECKING:
    from agent_capability_scanner.core.interpreter import Interpreter

# Tools that run at the provider. Those that read the web or files bring outside text in.
HOSTED = (
    "web_search",
    "web_fetch",
    "file_search",
    "code_interpreter",
    "code_execution",
    "image_generation",
    "mcp",
    "tool_search",
)
HOSTED_READERS = ("web_search", "web_fetch", "file_search", "mcp")
BASE_TOOLS = ("BaseTool", "StructuredTool")


@dataclass(frozen=True)
class ToolDef:
    name: str
    site: Site
    framework: str
    impls: tuple[Func, ...] = ()
    hosted: str | None = None


@dataclass
class Resolved:
    tools: list[ToolDef] = field(default_factory=list)
    unresolved: int = 0
    remote_mcp: bool = False


def resolve(interp: Interpreter, values: Values) -> Resolved:
    found = Resolved()
    seen: set[Site] = set()
    for atom in sorted(values, key=repr):
        _visit(interp, atom, found, seen)
    return found


def _visit(interp: Interpreter, atom: Atom, found: Resolved, seen: set[Site]) -> None:
    heap = interp.heap
    if isinstance(atom, ListV | DictV | Inst | Obj):
        if atom.site in seen and not isinstance(atom, Obj):
            return
        seen.add(atom.site)
    if isinstance(atom, ListV):
        for element in sorted(heap.get(atom.site, ELEMENTS), key=repr):
            _visit(interp, element, found, seen)
    elif isinstance(atom, DictV):
        _visit_dict(interp, atom, found, seen)
    elif isinstance(atom, Inst) and atom.kind == providers.TOOL_FN and not atom.member:
        impls = tuple(
            sorted((a for a in heap.get(atom.site, "impl") if isinstance(a, Func)), key=repr)
        )
        framework = (strings(heap.get(atom.site, "framework")) or ["langchain"])[0]
        for name in strings(heap.get(atom.site, "name")):
            found.tools.append(ToolDef(name, atom.site, framework, impls))
    elif isinstance(atom, Inst) and atom.kind == providers.TOOL_NODE:
        for element in sorted(heap.get(atom.site, "tools"), key=repr):
            _visit(interp, element, found, seen)
    elif isinstance(atom, Func):
        info = interp.project.functions.get(atom.qual)
        if info is None:
            found.unresolved += 1
            return
        found.tools.append(ToolDef(info.name, info.site, "function", (atom,)))
    elif isinstance(atom, Obj) and _is_tool_class(interp, atom.cls):
        _visit_tool_class(interp, atom, found)
    else:
        found.unresolved += 1


def _visit_dict(interp: Interpreter, atom: DictV, found: Resolved, seen: set[Site]) -> None:
    heap = interp.heap
    entries = heap.entries(atom.site)
    names = strings(frozenset(entries.get("k:name", ())))
    kinds = strings(frozenset(entries.get("k:type", ())))
    if "k:toolSpec" in entries:
        for spec in sorted(entries["k:toolSpec"], key=repr):
            spec_names = strings(heap.get(spec.site, "k:name")) if isinstance(spec, DictV) else []
            if not spec_names:
                found.unresolved += 1
            for name in spec_names:
                found.tools.append(ToolDef(name, atom.site, "bedrock"))
        return
    if "k:function" in entries:
        for inner in sorted(entries["k:function"], key=repr):
            inner_names = (
                strings(heap.get(inner.site, "k:name")) if isinstance(inner, DictV) else []
            )
            if not inner_names:
                found.unresolved += 1
            for name in inner_names:
                found.tools.append(ToolDef(name, atom.site, "openai"))
        return
    if "k:tools" in entries and not names:
        for inner in sorted(entries["k:tools"], key=repr):
            _visit(interp, inner, found, seen)
        return
    hosted = [kind for kind in kinds if kind != "function" and kind.startswith(HOSTED)]
    if hosted:
        for kind in hosted:
            found.tools.append(
                ToolDef(names[0] if names else kind, atom.site, "hosted", hosted=kind)
            )
            found.remote_mcp |= kind.startswith("mcp")
        return
    if names:
        framework = "openai" if "function" in kinds else "anthropic"
        for name in names:
            found.tools.append(ToolDef(name, atom.site, framework))
        return
    found.unresolved += 1


def _is_tool_class(interp: Interpreter, qual: str) -> bool:
    for cls in interp.project.mro(qual):
        for base in interp.class_ext_bases.get(cls, ()):
            if base.rsplit(".", 1)[-1] in BASE_TOOLS:
                return True
    return False


def _visit_tool_class(interp: Interpreter, atom: Obj, found: Resolved) -> None:
    names = strings(
        interp.heap.get(atom.site, "a:name") | interp.class_attribute(atom.cls, "name", None)
    )
    impls: list[Func] = []
    for method in ("_run", "_arun"):
        impls += [f for f in interp.class_attribute(atom.cls, method, atom) if isinstance(f, Func)]
    info = interp.project.classes[atom.cls]
    site = Site(info.file, info.node.lineno, info.node.col_offset)
    if not names:
        found.unresolved += 1
    for name in names:
        found.tools.append(ToolDef(name, site, "langchain", tuple(sorted(impls, key=repr))))
