"""Turn judged paths and leaks into the report: findings, guarded paths, what was not checked."""

from __future__ import annotations

import ast
import hashlib
from collections.abc import Iterable, Mapping
from itertools import pairwise
from typing import Any

from agent_capability_scanner.core.graph import GraphBuilder
from agent_capability_scanner.core.leaks import Leak
from agent_capability_scanner.core.paths import LIMITED, OPEN, Action, Paths, Way
from agent_capability_scanner.core.record import LeakEvent
from agent_capability_scanner.core.sensitive import quoted, rules, stems
from agent_capability_scanner.core.values import Site, constants
from agent_capability_scanner.core.verdicts import WHOLE, Note

SCHEMA = "agent-capability-scanner/findings/1"
UNGUARDED, PROMPT_ONLY = "unguarded", "prompt-only"

# What each kind of effect does, in words a rule in a prompt may use for it.
VOCABULARY = {
    "shell": "shell command commands run execute system",
    "process": "command commands run execute program process",
    "code-execution": "code run execute script",
    "database-write": "delete update change modify write remove record database",
    "email": "email mail send forward recipient address",
    "message": "message send post channel notify",
    "outbound-request": "request send post url website webhook upload",
    "file-write": "file write save overwrite path folder",
    "file-delete": "file delete remove",
    "cloud-write": "delete update change modify write create remove",
}
DOES = {
    "shell": "run a shell command",
    "process": "start a program",
    "code-execution": "run code",
    "database-write": "write to a database",
    "email": "send mail",
    "message": "send a message",
    "outbound-request": "send a request",
    "file-write": "write a file",
    "file-delete": "delete a file",
    "cloud-write": "change something in the cloud",
}
VALUES = {
    "secret": "A key or password",
    "pii": "Personal data",
    "hostname": "An internal host name",
    "ip": "An IP address",
}
ORIGINS = {
    "env": "is read from the environment",
    "text": "is written in the code",
    "call": "is read from a secret store or a person",
    "field": "is read from a record",
    "record": "is a field of the record that is read here",
}


class Report:
    def __init__(self, builder: GraphBuilder, paths: Paths, files: Mapping[str, str]) -> None:
        self.builder = builder
        self.files = files
        self.paths = paths
        self.record = builder.record
        self.findings: list[dict[str, Any]] = []
        self.guarded: list[dict[str, Any]] = []
        self.not_checked: set[tuple[str, int, str]] = set()

    def add_action(self, action: Action) -> None:
        """One tool and one effect, if text from outside can reach the model behind it."""
        reached = [w for w in action.ways if self.paths.untrusted(w.context)]
        effect = action.effect
        if not reached:
            contexts = sorted({w.context for w in action.ways if w.state != LIMITED})
            packages = sorted({name for c in contexts for name in self.paths.foreign(c)})
            if packages:
                self._unclear(
                    effect.site.file,
                    effect.site.line,
                    f"the model behind this call reads data from {', '.join(packages)},"
                    " which is not analyzed",
                )
            return
        action = Action(action.tool, effect, reached)
        way = action.best()
        if action.state not in (OPEN, LIMITED):
            for note in sorted(way.verdict.doubts):
                self._unclear(
                    note.file,
                    note.line,
                    f"{self._subject(action)}: {note.text}, so it is not known"
                    " whether this path is guarded",
                )
            return
        entry = self._entry(action, way)
        if action.state == LIMITED:
            self.guarded.append(entry | {"limits": self._limits(action)})
            return
        quote = self._rule(action)
        entry["guard"] = PROMPT_ONLY if quote else UNGUARDED
        entry["rule_in_prompt"] = quote
        entry["checks_seen"] = [_note(n) for n in sorted(way.verdict.weak) if n.parts]
        entry["message"] = self._message(action, way, quote)
        self.findings.append(entry)

    def _unclear(self, file: str, line: int, reason: str) -> None:
        self.not_checked.add((file, line, reason))

    # Actions ----------------------------------------------------------------------------

    def _subject(self, action: Action) -> str:
        if action.tool is not None:
            return f"tool {action.tool.name}"
        return f"{action.effect.api} in {action.effect.function}"

    def _entry(self, action: Action, way: Way) -> dict[str, Any]:
        effect = action.effect
        sources = {node for w in self._shown(action) for node in self.paths.untrusted(w.context)}
        return {
            "category": "action",
            "tool": action.tool.name if action.tool else None,
            "sink": self._sink(effect.kind, effect.api, effect.site, effect.function),
            "sources": [self._source(node) for node in sorted(sources)],
            "model_controls": {
                name: [part or "the whole answer" for part in parts]
                for name, parts in sorted(way.controls.items())
            },
            "path": [
                {"file": hop.file, "line": hop.line, "what": hop.what}
                for hop in self.paths.hops(action, way)
            ],
            "graph": {
                "context": way.context,
                "tool": action.tool.node_id if action.tool else None,
                "effect": effect.node_id,
            },
        }

    def _sink(self, kind: str, api: str, site: Site, function: str) -> dict[str, Any]:
        lines = self.files.get(site.file, "").splitlines()
        text = lines[site.line - 1] if 0 < site.line <= len(lines) else ""
        # `ast` counts bytes, a reader counts characters.
        before = text.encode("utf-8")[: site.col].decode("utf-8", errors="ignore")
        return {
            "kind": kind,
            "api": api,
            "file": site.file,
            "line": site.line,
            "column": len(before) + 1,
            "function": function,
        }

    def _shown(self, action: Action) -> list[Way]:
        return [way for way in action.ways if way.state == action.state]

    def _source(self, node: str) -> dict[str, Any]:
        source = self.builder.sources[node]
        return {
            "id": source.node_id,
            "kind": source.kind,
            "api": source.api,
            "file": source.site.file,
            "line": source.site.line,
            "function": source.function,
        }

    def _limits(self, action: Action) -> list[dict[str, Any]]:
        """What holds on every way to this effect, merged over the ways."""
        notes: set[Note] = set()
        for way in action.ways:
            if way.fixed:
                effect = action.effect
                text = (
                    "the code sets every argument"
                    if way.fixed == "fixed-arguments"
                    else "the code sets the target; the model only fills in text"
                )
                notes.add(Note(effect.site.file, effect.site.line, way.fixed, text))
                continue
            wanted = {part for parts in way.controls.values() for part in parts}
            whole = [n for n in way.verdict.limits if WHOLE in n.parts]
            notes |= set(whole) or {n for n in way.verdict.limits if wanted & set(n.parts)}
        return [_note(note) for note in sorted(notes)]

    def _rule(self, action: Action) -> dict[str, Any] | None:
        """A sentence in the prompt or the tool's description that restricts this action."""
        tool, effect = action.tool, action.effect
        about = VOCABULARY[effect.kind]
        texts: list[tuple[str, int, str]] = []
        for way in self._shown(action):
            for mark in self.builder.deep(self.record.contexts[way.context].inputs):
                if mark.kind == "rule":
                    event = self.record.rules[mark.node]
                    texts += [(event.site.file, event.site.line, s) for s in event.sentences]
        own: list[tuple[str, int, str]] = []
        if tool is not None:
            about += f" {tool.name} {self._description(action)}"
            cells = self.builder.interp.heap.entries(tool.site).values()
            for mark in self.builder.deep(atom for cell in cells for atom in cell):
                if mark.kind == "rule":
                    event = self.record.rules[mark.node]
                    own += [(event.site.file, event.site.line, s) for s in event.sentences]
            for qual in sorted(tool.impls):
                info = self.builder.project.functions[qual]
                if not isinstance(info.node, ast.Lambda):
                    doc = ast.get_docstring(info.node) or ""
                    own += [(info.file, info.node.body[0].lineno, s) for s in rules(doc)]
        topic = stems(about)
        for file, line, sentence in [*sorted(set(own)), *sorted(set(texts))]:
            if stems(sentence) & topic:
                return {"file": file, "line": line, "text": quoted(sentence)}
        return None

    def _description(self, action: Action) -> str:
        tool = action.tool
        if tool is None:
            return ""
        heap = self.builder.interp.heap
        held = [heap.get(tool.site, "k:description")]
        for key in ("k:function", "k:toolSpec"):
            for inner in heap.get(tool.site, key):
                if hasattr(inner, "site"):
                    held.append(heap.get(inner.site, "k:description"))
        texts = [text for values in held for text in constants(values)]
        for qual in sorted(tool.impls):
            node = self.builder.project.functions[qual].node
            if not isinstance(node, ast.Lambda):
                texts.append(ast.get_docstring(node) or "")
        return " ".join(texts)

    def _message(self, action: Action, way: Way, quote: dict[str, Any] | None) -> str:
        does = DOES[action.effect.kind]
        kinds = sorted({self.builder.sources[n].kind for n in self.paths.untrusted(way.context)})
        origin = f"Text from outside ({', '.join(kinds)})"
        if way.decides:
            start = f"{origin} can decide whether the code will {does}."
        else:
            parts = sorted({p for parts in way.controls.values() for p in parts if p})
            chosen = f" with {', '.join(parts)} of its choice" if parts else ""
            means = f" through the tool {action.tool.name}" if action.tool else ""
            start = f"{origin} can make the model {does}{means}{chosen}."
        if quote:
            return f"{start} Only the prompt restricts it; no check in the code does."
        return f"{start} No check in the code limits it."

    # Leaks ------------------------------------------------------------------------------

    def add_leak(self, leak: Leak) -> None:
        kind, _, sink = leak.category.partition("-in-")
        origins = sorted(leak.origins.values(), key=lambda e: (e.site, e.label))
        names = ", ".join(sorted({origin.label for origin in origins}))
        where = "a prompt" if sink == "prompt" else "a log"
        if leak.unclear:
            self._unclear(leak.site.file, leak.site.line, leak.unclear.format(names=names))
            return
        first = origins[0]
        path = [_hop(first.site.file, first.site.line, f"{first.label} {ORIGINS[first.origin]}")]
        if first.function != leak.function:
            path += self._between(first, leak)
        path.append(_hop(leak.site.file, leak.site.line, f"it goes into {where} ({leak.api})"))
        self.findings.append(
            {
                "category": leak.category,
                "tool": None,
                "sink": self._sink(sink, leak.api, leak.site, leak.function),
                "sources": [
                    {
                        "id": origin.node,
                        "kind": origin.kind,
                        "api": origin.label,
                        "file": origin.site.file,
                        "line": origin.site.line,
                        "function": origin.function,
                    }
                    for origin in origins
                ],
                "model_controls": {},
                "path": path,
                "graph": {"context": None, "tool": None, "effect": None},
                "guard": UNGUARDED,
                "rule_in_prompt": None,
                "checks_seen": [],
                "message": f"{VALUES[kind]} ({names}) ends up in {where}.",
            }
        )

    def _between(self, origin: LeakEvent, leak: Leak) -> list[dict[str, Any]]:
        """The calls that lead from the function with the sink to the one that reads the value."""
        project = self.builder.project
        named = {qual: (info.file, info.display) for qual, info in project.functions.items()}
        starts = [q for q, place in named.items() if place == (leak.site.file, leak.function)]
        paths = self.builder.reach(starts)
        for qual, path in sorted(paths.items()):
            if named.get(qual) == (origin.site.file, origin.function):
                hops = []
                for caller, callee in pairwise(path):
                    sites = [
                        call.site
                        for call in self.record.calls.values()
                        if call.caller == caller and call.callee == callee
                    ]
                    if sites:
                        site = min(sites)
                        what = f"{named[callee][1]}() returns it to {named[caller][1]}()"
                        hops.append(_hop(site.file, site.line, what))
                return hops[::-1]
        return []

    # Output -----------------------------------------------------------------------------

    def output(
        self,
        graph_not_checked: Iterable[dict[str, Any]],
        unregistered: Iterable[dict[str, Any]] = (),
    ) -> dict[str, Any]:
        """The result. `unregistered` entries carry more than a place and a reason."""
        for item in graph_not_checked:
            self.not_checked.add((item["file"], item["line"], item["reason"]))
        for effect in sorted(self.paths.overflow):
            site = self.record.effects[effect].site
            self._unclear(site.file, site.line, "too many ways lead here to check each of them")
        notes = [
            {"file": file, "line": line, "reason": reason}
            for file, line, reason in sorted(self.not_checked)
        ]
        notes += unregistered
        notes.sort(key=lambda note: (note["file"], note["line"], note["reason"]))
        return {
            "schema": SCHEMA,
            "findings": _numbered(self.findings),
            "guarded": _numbered(self.guarded),
            "not_checked": notes,
        }


def _hop(file: str, line: int, what: str) -> dict[str, Any]:
    return {"file": file, "line": line, "what": what}


def _note(note: Note) -> dict[str, Any]:
    return {"kind": note.kind, "file": note.file, "line": note.line, "what": note.text}


def _numbered(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Sort the entries and give each an id that does not change when lines move."""
    order = sorted(
        entries,
        key=lambda e: (
            e["sink"]["file"],
            e["sink"]["line"],
            e["sink"]["column"],
            e["category"],
            e["tool"] or "",
        ),
    )
    seen: dict[str, int] = {}
    out = []
    for entry in order:
        sink = entry["sink"]
        name = "|".join(
            (
                entry["category"],
                entry["tool"] or "",
                sink["file"],
                sink["function"],
                sink["kind"],
                sink["api"],
            )
        )
        seen[name] = seen.get(name, 0) + 1
        digest = hashlib.sha256(f"{name}|{seen[name]}".encode()).hexdigest()[:16]
        out.append({"id": digest} | entry)
    return out
