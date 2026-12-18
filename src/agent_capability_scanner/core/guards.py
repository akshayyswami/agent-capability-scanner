"""Judge the conditions on a path: does the code limit what the model can choose?

A condition from `conditions.py` is syntax. Here its expressions are evaluated once more with
the settled values of the context they run in, so a check can be matched with the argument it
looks at. A check only counts as a guard when what it lets through is known: a person's
answer, a fixed list, a pattern that fixes the target. Anything that looks like a check but
cannot be read is reported as unclear, never as a guard and never as missing.
"""

from __future__ import annotations

import ast
import copy
import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, replace

from agent_capability_scanner.core import catalog
from agent_capability_scanner.core.conditions import (
    AllOf,
    AnyOf,
    Cond,
    Conds,
    Drawn,
    Exit,
    Flow,
    Rebound,
    Returned,
    Test,
    flow_of,
)
from agent_capability_scanner.core.evaluate import Walker
from agent_capability_scanner.core.expressions import url_host
from agent_capability_scanner.core.interpreter import Interpreter
from agent_capability_scanner.core.patterns import Shape, shape
from agent_capability_scanner.core.record import PersonAsked
from agent_capability_scanner.core.sensitive import names_secret, quoted
from agent_capability_scanner.core.values import (
    ELEMENTS,
    KEYS,
    Atom,
    Cls,
    DictV,
    Ext,
    Func,
    Inst,
    ListV,
    Site,
    Taint,
    Values,
    constants,
)
from agent_capability_scanner.core.verdicts import (
    ASKED,
    IMPOSSIBLE,
    NOTHING,
    SWITCH,
    WHOLE,
    Note,
    Question,
    Verdict,
    either,
    every,
    part_name,
    strong,
    unclear,
    weak,
)
from agent_capability_scanner.core.watch import CtxKey

MAX_DEPTH = 5
MAX_TEXT = 90
# Functions to look through for what was printed before a question.
MAX_SCREEN = 20
# Names that say a function or a value decides about permission.
APPROVAL = re.compile(
    r"approv|confirm|allow|authori[sz]|permi(?:t|ssion)|consent|polic|guard|enforce|sandbox"
    r"|is_safe|check_|_check|validat|verif|require_|ensure_|whitelist",
    re.IGNORECASE,
)
QUIT = {"q", "quit", "exit", "bye", "stop", "end", ""}
NEGATED: dict[type[ast.cmpop], type[ast.cmpop]] = {
    ast.Eq: ast.NotEq,
    ast.NotEq: ast.Eq,
    ast.In: ast.NotIn,
    ast.NotIn: ast.In,
    ast.Is: ast.IsNot,
    ast.IsNot: ast.Is,
    ast.Lt: ast.GtE,
    ast.GtE: ast.Lt,
    ast.Gt: ast.LtE,
    ast.LtE: ast.Gt,
}
FLIPPED: dict[type[ast.cmpop], type[ast.cmpop]] = {
    ast.Lt: ast.Gt,
    ast.Gt: ast.Lt,
    ast.LtE: ast.GtE,
    ast.GtE: ast.LtE,
}
NUMBERS = {"int", "float", "abs", "round", "Decimal", "Fraction"}
# Calls that answer something about a value without limiting it to known ones.
FORMAT_ONLY = {
    "isinstance",
    "len",
    "bool",
    "str",
    "any",
    "all",
    "hasattr",
    "callable",
    "isfinite",
    "isnan",
    "isinf",
    "isspace",
    "islower",
    "isupper",
    "istitle",
    "isascii",
    "isprintable",
    "strip",
    "lower",
    "upper",
    "exists",
    "is_file",
    "is_dir",
    "isfile",
    "isdir",
    "is_absolute",
    "isabs",
    "keys",
    "values",
    "items",
    "get",
    "pop",
    "split",
    "splitlines",
    "count",
    "find",
    "index",
    "parseaddr",
}
CHARSETS = {"isalnum", "isalpha", "isdigit", "isdecimal", "isnumeric", "isidentifier"}
SHELL_SPECIAL = ";&|$`<>()\n\"'\\*?{}~# "


# Which part of a function's result a check looks at: an index, a key or a field.
Pick = str | int | None


@dataclass
class Scope:
    """One function in one calling context, ready to evaluate its expressions again."""

    key: CtxKey
    walker: Walker
    flow: Flow
    file: str
    params: frozenset[str]


class Judge:
    def __init__(self, interp: Interpreter) -> None:
        self.interp = interp
        self.heap = interp.heap
        self._scopes: dict[CtxKey, Scope] = {}
        self._flows: dict[str, Flow] = {}
        self._reads: dict[str, str] = {}
        # What a set of checks came to, by function, checks, question and depth.
        self._answers: dict[tuple[CtxKey, Conds, Question, int], Verdict] = {}
        # Requests whose answer a check depends on.
        self.consulted: set[Site] = set()

    # Scopes -----------------------------------------------------------------------------

    def scope(self, key: CtxKey) -> Scope:
        if key not in self._scopes:
            walker = self.interp.walker(key)
            info, module = walker.frame.info, walker.frame.module
            params: frozenset[str] = frozenset()
            if info is not None:
                params = frozenset(a.arg for a in [*info.params(), *info.node.args.kwonlyargs])
            if key[0] not in self._flows:
                self._flows[key[0]] = flow_of(info.node if info else module.tree)
            self._scopes[key] = Scope(key, walker, self._flows[key[0]], module.file, params)
        return self._scopes[key]

    def too_long(self) -> Iterator[tuple[str, int]]:
        """Where the functions are whose conditions were wanted and were too many to carry."""
        for qual, flow in self._flows.items():
            if not flow.too_long:
                continue
            info = self.interp.project.functions.get(qual)
            if info is not None:
                yield info.file, info.node.lineno
            else:
                yield self.interp.project.modules[qual.removesuffix(":<module>")].file, 0

    def at(self, key: CtxKey, site: Site, q: Question) -> Verdict:
        """The checks that stand before the call at `site` in this function."""
        scope = self.scope(key)
        return self.all_of(scope, scope.flow.at(site.line, site.col), q, 0)

    # Combinations -----------------------------------------------------------------------

    def all_of(self, scope: Scope, conds: Iterable[Cond], q: Question, depth: int) -> Verdict:
        """What all of these checks guarantee, worked out once for each function and question.

        The same checks come up again for every path to an action, every exit of a function
        and every call that leads to it, and nothing in the project changes while they are
        judged. Only the answer is kept, after it is complete.
        """
        checks = tuple(conds)
        key = (scope.key, checks, q, depth)
        if key not in self._answers:
            self._answers[key] = self._all_of(scope, checks, q, depth)
        return self._answers[key]

    def _all_of(self, scope: Scope, conds: Conds, q: Question, depth: int) -> Verdict:
        found: list[tuple[frozenset[str], Verdict]] = []
        # Names the code gave a value of its own, in order: a later value replaces it.
        own: dict[str, Verdict] = {}
        for cond in conds:
            for change in _changes(cond):
                own.pop(change.name, None)
                fresh = self.replaced(scope, change, q)
                if fresh:
                    # `if to in KNOWN: ...; to = other`: the check was on the old value.
                    found = [
                        (names, _without(verdict, fresh) if change.name in names else verdict)
                        for names, verdict in found
                    ]
            if isinstance(cond, Rebound):
                if cond.value is not None:
                    own[cond.name] = self.rebound(scope, cond.name, cond.value, q)
                continue
            found.append((_names(cond), self.cond(scope, cond, q, depth)))
        return every([*(verdict for _, verdict in found), *own.values()])

    def replaced(self, scope: Scope, change: Rebound, q: Question) -> frozenset[str]:
        """The arguments a name newly holds after an assignment that does not build on it."""
        if change.value is None or change.name in _names(Test(change.value, True)):
            return frozenset()
        return self.parts(scope.walker.ev(change.value), q)

    def cond(self, scope: Scope, cond: Cond, q: Question, depth: int) -> Verdict:
        if isinstance(cond, Test):
            return self.test(scope, cond.expr, cond.wanted, q, depth)
        if isinstance(cond, Returned):
            return self.returned(scope, cond.call, q, depth)
        if isinstance(cond, Drawn):
            return self.drawn(scope, cond.source, q, depth)
        if isinstance(cond, AllOf | Rebound):
            return self.all_of(scope, cond.parts if isinstance(cond, AllOf) else (cond,), q, depth)
        split = _split(cond)
        if split is None:
            return either([self.cond(scope, part, q, depth) for part in cond.parts])
        # Both arms of one `if` go on. If the test says the same either way, as a question
        # whose answer is not used does, then only what the arms do counts.
        (test, yes), (other, no) = split
        tests = [self.cond(scope, test, q, depth), self.cond(scope, other, q, depth)]
        arms = [self.all_of(scope, yes, q, depth), self.all_of(scope, no, q, depth)]
        full = [every([tests[0], arms[0]]), every([tests[1], arms[1]])]
        both = {part for part in tests[0].covers | tests[0].unclear if tests[1].maybe(part)}
        if not both:
            return either(full)
        return every([either([full[0], arms[1]]), either([arms[0], full[1]])])

    def rebound(self, scope: Scope, name: str, value: ast.expr, q: Question) -> Verdict:
        """`to = DEFAULT`: from here on the name no longer holds what the model wrote."""
        if self.parts(scope.walker.ev(value), q):
            return NOTHING
        held = self.parts(scope.walker.lookup(name), q) - {WHOLE}
        if not held:
            return NOTHING
        what = f"`{name}` is set by the code"
        note = self.note(scope, value, "fixed-target", what, secret=names_secret(name))
        return strong(held, note)

    # Tests ------------------------------------------------------------------------------

    def test(self, scope: Scope, expr: ast.expr, wanted: bool, q: Question, depth: int) -> Verdict:
        found = self._test(scope, expr, wanted, q, depth)
        if q.deciding and not any(note.kind in ASKED for note in found.limits):
            return replace(found, covers=frozenset(), limits=frozenset())
        return found

    def _test(self, scope: Scope, expr: ast.expr, wanted: bool, q: Question, depth: int) -> Verdict:
        if depth > MAX_DEPTH:
            return NOTHING
        if isinstance(expr, ast.UnaryOp) and isinstance(expr.op, ast.Not):
            return self.test(scope, expr.operand, not wanted, q, depth)
        if isinstance(expr, ast.BoolOp):
            each = [self.test(scope, value, wanted, q, depth) for value in expr.values]
            return every(each) if isinstance(expr.op, ast.And) is wanted else either(each)
        if isinstance(expr, ast.NamedExpr | ast.Await):
            return self.test(scope, expr.value, wanted, q, depth)
        known = _truth_of(expr)
        if known is not None:
            return NOTHING if known is wanted else IMPOSSIBLE
        if isinstance(expr, ast.IfExp):
            yes = [self.test(scope, e, wanted, q, depth) for e in (expr.test, expr.body)]
            no = [
                self.test(scope, expr.test, False, q, depth),
                self.test(scope, expr.orelse, wanted, q, depth),
            ]
            if not wanted:
                yes[0] = self.test(scope, expr.test, True, q, depth)
            return either([every(yes), every(no)])
        if isinstance(expr, ast.Compare):
            return self.comparison(scope, expr, wanted, q, depth)
        if isinstance(expr, ast.ListComp | ast.SetComp):
            return self.filtered(scope, expr, wanted, q, depth)
        if isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.Sub) and not wanted:
            # `set(to) - KNOWN` is empty: every address is a known one.
            return self.difference(scope, expr, q)
        if isinstance(expr, ast.Name):
            found = self.name(scope, expr, wanted, q, depth)
            if found is not None:
                return found
        return self.truth(scope, expr, wanted, q, depth)

    def filtered(
        self,
        scope: Scope,
        expr: ast.ListComp | ast.SetComp,
        wanted: bool,
        q: Question,
        depth: int,
    ) -> Verdict:
        """`[a for a in to if not a.endswith("@example.com")]` is empty: none is left over."""
        tests = [test for generator in expr.generators for test in generator.ifs]
        if wanted or not tests:
            return weak(self.note(scope, expr, "weak", "only checks that something is in it"))
        return either([self.test(scope, test, False, q, depth + 1) for test in tests])

    def difference(self, scope: Scope, expr: ast.BinOp, q: Question) -> Verdict:
        left, right = scope.walker.ev(expr.left), scope.walker.ev(expr.right)
        parts = self.parts(left, q)
        if not parts or self.parts(right, q):
            return weak(self.note(scope, expr, "weak", "does not limit which value it is"))
        return self.equal(scope, expr, parts, expr.left, right, q)

    def name(
        self, scope: Scope, expr: ast.Name, wanted: bool, q: Question, depth: int
    ) -> Verdict | None:
        """A name that holds the result of a check: `ok = confirm(...)`, or a flag."""
        definitions = scope.flow.names.get(expr.id, [])
        if expr.id in scope.params or not 0 < len(definitions) <= 4:
            return None
        arms = []
        for definition in definitions:
            if definition.value is None:
                return None
            before = self.all_of(scope, definition.conds, q, depth + 1)
            result = self.test(scope, definition.value, wanted, q, depth + 1)
            arms.append(every([before, result]) if len(definitions) > 1 else result)
        return either(arms)

    def truth(self, scope: Scope, expr: ast.expr, wanted: bool, q: Question, depth: int) -> Verdict:
        """The expression itself is truthy or falsy."""
        if isinstance(expr, ast.Call):
            found = self.call(scope, expr, wanted, q, depth)
            if found is not None:
                return found
        made = self.made_by(scope, expr)
        if made is not None:
            keys, pick = made
            return either([self.predicate(self.scope(k), wanted, q, depth + 1, pick) for k in keys])
        values = scope.walker.ev(expr)
        asked = self.asked(scope, expr, values, q)
        if asked is not None:
            return asked
        parts = self.parts(values, q)
        if parts and self.foreign(values):
            return unclear(parts, self.note(scope, expr, "unread", "comes from code not read"))
        if parts:
            note = self.note(scope, expr, "weak", "only checks that there is a value")
            return weak(note, parts - {WHOLE})
        return self.unrelated(scope, expr, values, q)

    def made_by(self, scope: Scope, expr: ast.expr) -> tuple[list[CtxKey], Pick] | None:
        """The project functions that made this value, and which part of their result it is."""
        pick: Pick = None
        node = self.inline(scope, expr)
        if isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Constant):
            place = node.slice.value
            if not isinstance(place, str | int):
                return None
            pick, node = place, self.inline(scope, node.value)
        elif isinstance(node, ast.Attribute):
            pick, node = node.attr, self.inline(scope, node.value)
        if not isinstance(node, ast.Call):
            return None
        callee, untraced = scope.walker.callee(node.func)
        site = scope.walker.site(node)
        keys: list[CtxKey] = [(a.qual, site, "") for a in callee if isinstance(a, Func)]
        if untraced or not keys or len(keys) != len(callee):
            return None
        return sorted((k for k in keys if k in self.interp.envs), key=repr), pick

    def foreign(self, values: Values) -> bool:
        """The value went through a package whose code the analysis does not know."""
        return any(t.kind == "outside" for t in self.interp.deep(values))

    def unrelated(self, scope: Scope, expr: ast.expr, values: Values, q: Question) -> Verdict:
        """A test on something the model did not write."""
        looked_up = self.looked_up(values, q)
        if not looked_up and self.reads_answer(scope, expr):
            looked_up = self.answered(values, q)
        if looked_up:
            return unclear(
                looked_up,
                self.note(scope, expr, "lookup", "depends on what a lookup returns"),
            )
        found = self.interp.deep(values)
        if any(t.kind == "model" for t in found):
            return weak(self.note(scope, expr, "weak", "leaves the decision to a model"))
        if any(t.kind == "source" and not self.is_operator(t) for t in found):
            return NOTHING
        named = " ".join(
            [n.id for n in ast.walk(expr) if isinstance(n, ast.Name)]
            + [n.attr for n in ast.walk(expr) if isinstance(n, ast.Attribute)]
        )
        if not values and APPROVAL.search(named) and not _is_setting(expr):
            return unclear(
                {WHOLE}, self.note(scope, expr, "unread", "could not be traced to a check")
            )
        return SWITCH

    def is_operator(self, taint: Taint) -> bool:
        event = self.interp.record.sources.get(taint.node)
        return event is not None and event.kind == "user-input"

    def looked_up(self, values: Values, q: Question) -> frozenset[str]:
        """Arguments of the model that were used to look this value up."""
        found: set[str] = set()
        for taint in self.interp.deep(values):
            event = self.interp.record.sources.get(taint.node)
            if taint.kind == "source" and event is not None and event.kind != "web":
                found |= self.parts(frozenset(event.asked_with), q)
        return frozenset(found)

    def answered(self, values: Values, q: Question) -> frozenset[str]:
        """Arguments of the model that a service at a fixed address was asked about."""
        found: set[str] = set()
        for taint in self.interp.deep(values):
            event = self.interp.record.sources.get(taint.node)
            if taint.kind != "source" or event is None or event.kind != "web":
                continue
            request = self.interp.record.effects.get(event.site.node_id("effect"))
            url = self.interp.deep(frozenset(request.arguments.get("url", ()) if request else ()))
            if any(t.kind == "model" and t.bound != "host" for t in url):
                # The model picked who answers.
                continue
            parts = self.parts(frozenset(event.asked_with), q)
            if parts:
                self.consulted.add(event.site)
            found |= parts
        return frozenset(found)

    def reads_answer(self, scope: Scope, expr: ast.expr) -> bool:
        """Whether a test on a response looks at what it says, not only at its status."""
        seen = [expr]
        for node in seen:
            for inner in ast.walk(node):
                if isinstance(inner, ast.Attribute) and inner.attr in ("json", "text", "content"):
                    return True
                if isinstance(inner, ast.Name) and len(seen) < MAX_DEPTH:
                    held = self.inline(scope, inner)
                    if held is not inner and held not in seen:
                        seen.append(held)
        return False

    # A person's answer ------------------------------------------------------------------

    def asked(self, scope: Scope, expr: ast.expr, values: Values, q: Question) -> Verdict | None:
        """The test depends on what a person answered to a question about this tool call."""
        for taint in sorted(self.interp.deep(values), key=repr):
            event = self.interp.record.asked.get(taint.node)
            if taint.kind != "source" or event is None:
                continue
            shown = {t for t in self.interp.deep(frozenset(event.shown)) if t.kind == "model"}
            mine = {t for t in shown if t.node == q.context}
            if taint.node not in q.heard:
                mine |= {t for t in self.printed(event) if t.node == q.context}
            about_call = any(t.part.strip(".[]") not in ("content", "text") for t in mine)
            led_to = any(
                t.kind == "model" and t.node == q.context
                for t in self.interp.deep(frozenset(event.control))
            )
            if about_call or q.between_nodes or (led_to and taint.node not in q.heard):
                kind = "interrupt" if event.api.startswith("langgraph") else "confirmation"
                text = f"a person answers {event.api.removeprefix('builtins.')}() first"
                if event.api.startswith("mcp."):
                    text += "; a client may be set up to answer by itself"
                note = Note(event.site.file, event.site.line, kind, text)
                return strong({WHOLE}, note)
        return None

    def printed(self, event: PersonAsked) -> frozenset[Taint]:
        """What was on the screen when the question came: printed before it on the way there."""
        found: set[Taint] = set()
        todo = [(key, event.site.line) for key in sorted(event.keys, key=repr)]
        for key, line in todo:
            for site, marks in self.interp.record.printed.get(key, {}).items():
                if site.line <= line:
                    found |= self.interp.deep(frozenset(marks))
            if len(todo) < MAX_SCREEN:
                todo += [
                    (step.caller, step.site.line)
                    for step in self.interp.record.steps.values()
                    if step.callee == key and (step.caller, step.site.line) not in todo
                ]
        return frozenset(found)

    # Comparisons ------------------------------------------------------------------------

    def comparison(
        self, scope: Scope, expr: ast.Compare, wanted: bool, q: Question, depth: int
    ) -> Verdict:
        sides = [expr.left, *expr.comparators]
        pairs = []
        for index, op in enumerate(expr.ops):
            kind = type(op) if wanted else NEGATED[type(op)]
            pairs.append(self.compare(scope, expr, sides[index], kind, sides[index + 1], q, depth))
        return every(pairs) if wanted or len(pairs) == 1 else either(pairs)

    def compare(
        self,
        scope: Scope,
        whole: ast.expr,
        left: ast.expr,
        op: type[ast.cmpop],
        right: ast.expr,
        q: Question,
        depth: int,
    ) -> Verdict:
        decided = self.decided(scope, left, op, right)
        if decided is not None:
            return NOTHING if decided else IMPOSSIBLE
        ev = scope.walker.ev
        lvals, rvals = ev(left), ev(right)
        made = self.made_by(scope, left)
        fixed = self.literal(scope, right)
        if made is not None and fixed is not None and op in (ast.Eq, ast.NotEq, ast.In, ast.NotIn):
            # `decide(args) == "allow"`: the answers of `decide` that make this true.
            keys, pick = made
            test = (op, fixed)
            return either(
                [self.predicate(self.scope(k), True, q, depth + 1, pick, test) for k in keys]
            )
        asked = self.asked(scope, whole, lvals | rvals, q)
        if asked is not None:
            return self.answer(asked, op, constants(rvals))
        if op in (ast.Is, ast.IsNot, ast.Eq, ast.NotEq) and _is_none(right):
            present = op in (ast.IsNot, ast.NotEq)
            return self.presence(scope, left, present, q, depth)
        if isinstance(right, ast.Constant) and isinstance(right.value, bool):
            positive = op in (ast.Is, ast.Eq)
            return self.test(scope, left, positive is right.value, q, depth + 1)
        named = self.tool_name(lvals, op, rvals, q)
        if named is not None:
            return named
        within = isinstance(right, ast.Attribute) and right.attr == "parents"
        if op in (ast.In, ast.NotIn) and isinstance(right, ast.Attribute) and within:
            # `FOLDER in path.parents`
            return self.inside(scope, whole, right.value, op is ast.In, q)
        for side, other in ((left, rvals), (right, lvals)):
            if op is ast.Eq and isinstance(side, ast.Attribute) and side.attr == "parent":
                # `path.parent == FOLDER`: `..` in the name would change the parent.
                held = self.parts(ev(side), q)
                if held and not self.parts(other, q):
                    note = self.note(scope, whole, "folder", "has to be right in one folder")
                    return strong(held, note)
        lparts, rparts = self.parts(lvals, q), self.parts(rvals, q)
        if (lparts or rparts) and self.foreign(lvals if lparts else rvals):
            note = self.note(scope, whole, "unread", "comes from code not read")
            return unclear(lparts | rparts, note)
        if op in FLIPPED:
            return self.bound(scope, whole, left, right, op, q)
        if not lparts and not rparts:
            return self.unrelated(scope, whole, lvals | rvals, q)
        if lparts and rparts:
            return weak(self.note(scope, whole, "weak", "compares the model's answer with itself"))
        if op in (ast.NotEq, ast.NotIn, ast.IsNot):
            return weak(self.note(scope, whole, "weak", "only rejects some values"))
        if op is ast.In and lparts:
            keyed = self.table_key(scope, right, q)
            if keyed is not None:
                key, table = keyed
                return every(
                    [
                        self.equal(scope, whole, lparts, left, rvals, q),
                        self.equal(scope, whole, self.parts(ev(key), q), key, table, q),
                    ]
                )
        if op is ast.In and rparts:
            note = self.note(scope, whole, "weak", "only looks for some text in it")
            return weak(note, rparts - {WHOLE})
        parts, other = (lparts, rvals) if lparts else (rparts, lvals)
        node = left if lparts else right
        return self.equal(scope, whole, parts, node, other, q)

    def table_key(
        self, scope: Scope, node: ast.expr, q: Question
    ) -> tuple[ast.expr, Values] | None:
        """`value in CHOICES.get(name, ())` is only true for a name that is in the table."""
        node = self.inline(scope, node)
        if isinstance(node, ast.Subscript):
            key, owner = node.slice, node.value
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            if node.func.attr != "get" or not node.args or node.keywords:
                return None
            if len(node.args) > 1 and not _is_empty(node.args[1]):
                return None
            key, owner = node.args[0], node.func.value
        else:
            return None
        table = scope.walker.ev(owner)
        if not any(isinstance(a, DictV) for a in table):
            return None
        return (key, table) if self.parts(scope.walker.ev(key), q) else None

    def literal(self, scope: Scope, node: ast.expr) -> ast.expr | None:
        """The expression as constants only, so it can be compared in another function."""
        if isinstance(node, ast.Constant):
            return node
        if isinstance(node, ast.Tuple | ast.List | ast.Set):
            return node if all(isinstance(e, ast.Constant) for e in node.elts) else None
        if isinstance(node, ast.Attribute):
            owner = scope.walker.ev(node.value)
            if owner and all(isinstance(a, Cls) for a in owner):
                return node
        return None

    def decided(
        self, scope: Scope, left: ast.expr, op: type[ast.cmpop], right: ast.expr
    ) -> bool | None:
        """The answer, when both sides are written out: `"deny" == "allow"`."""
        a, b = self.literal(scope, left), self.literal(scope, right)
        if a is None or b is None or isinstance(a, ast.Tuple | ast.List | ast.Set):
            return None
        positive = op in (ast.Eq, ast.In, ast.Is)
        if not positive and op not in (ast.NotEq, ast.NotIn, ast.IsNot):
            return None
        options = b.elts if isinstance(b, ast.Tuple | ast.List | ast.Set) else [b]
        texts = {ast.unparse(option) for option in options}
        same_kind = {type(option) for option in options} == {type(a)}
        return ((ast.unparse(a) in texts) is positive) if same_kind else None

    def equal(
        self,
        scope: Scope,
        whole: ast.expr,
        parts: frozenset[str],
        node: ast.expr,
        other: Values,
        q: Question,
    ) -> Verdict:
        """The argument is one of `other`: a guard, if the model's input cannot set `other`."""
        if any(t.kind == "model" for t in self.interp.deep(other)):
            return weak(self.note(scope, whole, "weak", "compares with what a model wrote"))
        if self.same_source(other, q):
            note = self.note(
                scope, whole, "same-source", "compares with text that also reaches the model"
            )
            return unclear(parts, note)
        measured = self.measured(node)
        if measured:
            return weak(self.note(scope, whole, "weak", f"only checks {measured}"))
        if self.program_only(scope, node, q):
            note = self.note(
                scope, whole, "program", "checks the program, not the arguments after it"
            )
            return unclear(parts, note) if q.kind == "process" else weak(_as_weak(note))
        return strong(parts, self.note(scope, whole, "allowlist", "only lets known values through"))

    def same_source(self, values: Values, q: Question) -> bool:
        """The values come from a source the model has read, or from the same file once more."""
        read = {self.read_by(node) for node in q.exposed}
        return any(
            t.kind == "source" and (t.node in q.exposed or self.read_by(t.node) in read)
            for t in self.interp.deep(values)
        )

    def read_by(self, node: str) -> str:
        """The text of the call that reads a source, `open("inbox.txt")` for example."""
        if node not in self._reads:
            event = self.interp.record.sources.get(node)
            text = node
            if event is not None:
                place = (event.site.line, event.site.col)
                for module in self.interp.project.modules.values():
                    if module.file == event.site.file:
                        calls = [
                            n
                            for n in ast.walk(module.tree)
                            if isinstance(n, ast.Call) and (n.lineno, n.col_offset) == place
                        ]
                        # Calls that start at the same place are nested in each other.
                        if any(isinstance(n, ast.Constant) for c in calls for n in ast.walk(c)):
                            text = min((ast.unparse(c) for c in calls), key=len)
            self._reads[node] = text
        return self._reads[node]

    @staticmethod
    def measured(node: ast.expr) -> str:
        """`len(x) == 3` and `type(x) is str` say nothing about what x names."""
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            return {"len": "the length", "type": "the type", "hash": "the hash"}.get(
                node.func.id, ""
            )
        return ""

    def program_only(self, scope: Scope, node: ast.expr, q: Question) -> bool:
        """`shlex.split(command)[0] in ALLOWED`: the rest of the command is still free."""
        if q.kind not in ("shell", "process"):
            return False
        node = self.inline(scope, node)
        return isinstance(node, ast.Subscript) and (
            isinstance(node.slice, ast.Constant) and node.slice.value == 0
        )

    @staticmethod
    def answer(asked: Verdict, op: type[ast.cmpop], words: list[str]) -> Verdict:
        """`if answer == "quit": break` is how a chat ends, not a question about a tool call."""
        if op in (ast.NotEq, ast.NotIn) and words and set(map(str.lower, words)) <= QUIT:
            return NOTHING
        return asked

    def tool_name(
        self, left: Values, op: type[ast.cmpop], right: Values, q: Question
    ) -> Verdict | None:
        """`call.name == "send_email"`: which tool this is, not a limit on its arguments."""
        for side, other in ((left, right), (right, left)):
            marks = [t for t in self.interp.deep(side) if t.kind == "model" and t.node == q.context]
            if not marks or any(part_name(t.part) is not None for t in marks):
                continue
            labels = {t.part.strip(".[]") for t in marks}
            names = set(constants(other)) or set(constants(self.members(other)))
            if labels == {"name"} and q.tool and names:
                inside = q.tool in names
                if op in (ast.Eq, ast.In):
                    return NOTHING if inside else IMPOSSIBLE
                if op in (ast.NotEq, ast.NotIn):
                    return IMPOSSIBLE if inside else NOTHING
            return NOTHING
        return None

    def members(self, values: Values) -> Values:
        found: set[Atom] = set()
        for atom in values:
            if isinstance(atom, DictV):
                found |= self.heap.get(atom.site, KEYS)
            elif isinstance(atom, ListV):
                found |= self.heap.get(atom.site, ELEMENTS)
        return frozenset(found)

    def bound(
        self,
        scope: Scope,
        whole: ast.expr,
        left: ast.expr,
        right: ast.expr,
        op: type[ast.cmpop],
        q: Question,
    ) -> Verdict:
        """`amount <= LIMIT`. A lower bound, or a bound on a length, limits nothing."""
        ev = scope.walker.ev
        lvals, rvals = ev(left), ev(right)
        lparts, rparts = self.parts(lvals, q), self.parts(rvals, q)
        if bool(lparts) == bool(rparts):
            if lparts:
                return weak(self.note(scope, whole, "weak", "compares the model's answer"))
            return self.unrelated(scope, whole, lvals | rvals, q)
        node, parts, other = (left, lparts, rvals) if lparts else (right, rparts, lvals)
        if rparts:
            op = FLIPPED[op]
        if _is_subset(node):
            # `set(recipients) <= ALLOWED`
            if op in (ast.LtE, ast.Lt):
                return self.equal(scope, whole, parts, node, other, q)
            return weak(self.note(scope, whole, "weak", "only asks for some values"))
        if op in (ast.Lt, ast.LtE) and self.is_number(scope, node):
            if self.same_source(other, q):
                note = self.note(scope, whole, "same-source", "the limit also reaches the model")
                return unclear(parts, note)
            return strong(parts, self.note(scope, whole, "limit", "keeps it below a limit"))
        return weak(self.note(scope, whole, "weak", "does not limit which value it is"))

    def is_number(self, scope: Scope, node: ast.expr) -> bool:
        node = self.inline(scope, node)
        if isinstance(node, ast.Call):
            func = node.func
            name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
            return name in NUMBERS
        return isinstance(node, ast.Name | ast.Attribute | ast.Subscript | ast.BinOp)

    def presence(
        self, scope: Scope, expr: ast.expr, present: bool, q: Question, depth: int
    ) -> Verdict:
        """`x is not None`, where `x` is what a lookup in a table or a pattern gave."""
        inner = self.inline(scope, expr)
        if isinstance(inner, ast.Call):
            if not present:
                return weak(self.note(scope, expr, "weak", "only goes on without a match"))
            found = self.call(scope, inner, True, q, depth)
            if found is not None:
                return found
        values = scope.walker.ev(expr)
        if self.parts(values, q):
            return weak(self.note(scope, expr, "weak", "only checks that there is a value"))
        return self.unrelated(scope, expr, values, q)

    # Calls ------------------------------------------------------------------------------

    def returned(self, scope: Scope, call: ast.Call, q: Question, depth: int) -> Verdict:
        """A call earlier on the path came back without raising."""
        if depth > MAX_DEPTH:
            return NOTHING
        callee, untraced = scope.walker.callee(call.func)
        name = _called(call)
        results = []
        for atom in sorted(callee, key=repr):
            if isinstance(atom, Func):
                key: CtxKey = (atom.qual, scope.walker.site(call), "")
                if key in self.interp.envs:
                    inner = self.scope(key)
                    exits = [self.all_of(inner, e.conds, q, depth + 1) for e in inner.flow.exits]
                    results.append(_only_if_raising(either(exits)) if exits else IMPOSSIBLE)
            elif isinstance(atom, Cls):
                results.append(self.constructed(scope, atom, call, q))
            elif (
                isinstance(atom, Ext)
                and atom.path in ABORTING
                and any(k.arg == "abort" and _is_true(k.value) for k in call.keywords)
            ):
                asked = self.asked(scope, call, scope.walker.ev(call), q)
                results.append(asked or NOTHING)
        if results:
            return either(results)
        if name == "relative_to" and isinstance(call.func, ast.Attribute):
            return self.inside(scope, call, call.func.value, True, q)
        args = self.parts(self.arguments(scope, call), q)
        outside = any(self.is_outside(atom) for atom in callee) or (not callee and not untraced)
        if args and outside and APPROVAL.search(name):
            return unclear(args, self.note(scope, call, "unread", f"{name}() is not read"))
        return NOTHING

    def constructed(self, scope: Scope, atom: Cls, call: ast.Call, q: Question) -> Verdict:
        """`Region(name)` raises unless the name is a member of the enum."""
        parts = self.parts(self.arguments(scope, call), q)
        bases = {
            base.rsplit(".", 1)[-1]
            for cls in self.interp.mro(atom.qual)
            for base in self.interp.class_ext_bases.get(cls, ())
        }
        if not parts:
            return NOTHING
        if bases & {"Enum", "StrEnum", "IntEnum"}:
            return strong(parts, self.note(scope, call, "allowlist", "has to be in the enum"))
        info = self.interp.project.classes.get(atom.qual)
        decorated = [
            d
            for stmt in (info.node.body if info else [])
            if isinstance(stmt, ast.FunctionDef)
            for d in stmt.decorator_list
        ]
        if any("validator" in ast.unparse(d) for d in decorated):
            note = self.note(scope, call, "unread", "a validator of the class may limit it")
            return unclear(parts, note)
        return NOTHING

    def is_outside(self, atom: Atom) -> bool:
        path = atom.path if isinstance(atom, Ext) else atom.kind if isinstance(atom, Inst) else ""
        return bool(path) and not catalog.is_described(path.split(".")[0])

    def arguments(self, scope: Scope, call: ast.Call) -> Values:
        args = scope.walker.eval_args(call)
        return args.all()

    def call(
        self, scope: Scope, call: ast.Call, wanted: bool, q: Question, depth: int
    ) -> Verdict | None:
        """A test that is a call. None when the value itself has to tell."""
        walker = scope.walker
        name = _called(call)
        if name == "bool" and len(call.args) == 1:
            return self.test(scope, call.args[0], wanted, q, depth + 1)
        if name in ("all", "any") and len(call.args) == 1:
            return self.quantified(scope, call, name, wanted, q, depth)
        callee, _ = walker.callee(call.func)
        answers = []
        for atom in sorted(callee, key=repr):
            if isinstance(atom, Func):
                key: CtxKey = (atom.qual, walker.site(call), "")
                if key in self.interp.envs:
                    answers.append(self.predicate(self.scope(key), wanted, q, depth + 1))
        if answers:
            return either(answers)
        asked = self.asked(scope, call, walker.ev(call), q)
        if asked is not None:
            return asked
        receiver = call.func.value if isinstance(call.func, ast.Attribute) else None
        if receiver is not None:
            held = self.parts(walker.ev(receiver), q)
            if held:
                return self.text_method(scope, call, receiver, name, held, wanted, q)
        args = self.parts(self.arguments(scope, call), q)
        pattern = self.pattern(scope, call, name, callee)
        if pattern is not None:
            text, shown = pattern
            tested = self.parts(walker.ev(text), q)
            if not tested:
                return None
            if not wanted:
                return weak(self.note(scope, call, "weak", "only rejects some text"))
            return self.shaped(scope, call, text, tested, shown, q)
        if not args:
            return None
        if receiver is not None and name in ("get", "pop", "index"):
            # A table written in the code: only its own keys have a value.
            if wanted and not self.parts(walker.ev(call), q):
                return self.equal(scope, call, args, call.args[0], walker.ev(receiver), q)
            return weak(self.note(scope, call, "weak", "has a default for other values"))
        if name in ("issuperset",) and wanted and receiver is not None:
            return self.equal(scope, call, args, call, walker.ev(receiver), q)
        if name == "compare_digest" and wanted:
            return strong(args, self.note(scope, call, "allowlist", "has to equal a known value"))
        if name in FORMAT_ONLY:
            return weak(self.note(scope, call, "weak", "does not limit which value it is"))
        if any(isinstance(atom, Func | Cls) for atom in callee):
            return None
        return unclear(args, self.note(scope, call, "unread", f"{name}() is not read"))

    def predicate(
        self,
        scope: Scope,
        wanted: bool,
        q: Question,
        depth: int,
        pick: Pick = None,
        compared: tuple[type[ast.cmpop], ast.expr] | None = None,
    ) -> Verdict:
        """What holds when this function of the project answered `wanted`.

        `pick` is the part of the result that was tested, `compared` what it was compared with.
        """
        if depth > MAX_DEPTH:
            return unclear({WHOLE}, Note(scope.file, 1, "unread", "checks are nested too deeply"))
        return either(
            [self.exit(scope, e, wanted, q, depth, pick, compared) for e in scope.flow.exits]
        )

    def exit(
        self,
        scope: Scope,
        way: Exit,
        wanted: bool,
        q: Question,
        depth: int,
        pick: Pick,
        compared: tuple[type[ast.cmpop], ast.expr] | None,
    ) -> Verdict:
        value = way.value if way.value is not None else ast.Constant(value=None)
        if pick is not None:
            value = self.picked(scope, value, pick)
        if compared is not None:
            op, other = compared
            value = ast.copy_location(ast.Compare(value, [op()], [other]), other)
        result = self.test(scope, value, wanted, q, depth)
        if result.impossible:
            return IMPOSSIBLE
        return every([self.all_of(scope, way.conds, q, depth), result])

    def picked(self, scope: Scope, value: ast.expr, pick: Pick) -> ast.expr:
        """`(False, "no")[0]`, `{"ok": False}["ok"]`, `Decision(ok=False).ok`."""
        value = self.inline(scope, value)
        if isinstance(value, ast.Tuple | ast.List) and isinstance(pick, int):
            if -len(value.elts) <= pick < len(value.elts):
                return value.elts[pick]
        elif isinstance(value, ast.Dict):
            for key, item in zip(value.keys, value.values, strict=True):
                if isinstance(key, ast.Constant) and key.value == pick:
                    return item
        elif isinstance(value, ast.Call):
            for keyword in value.keywords:
                if keyword.arg == pick:
                    return keyword.value
            for atom in scope.walker.ev(value.func):
                info = self.interp.project.classes.get(atom.qual) if isinstance(atom, Cls) else None
                if info and pick in info.fields and info.fields.index(str(pick)) < len(value.args):
                    return value.args[info.fields.index(str(pick))]
        if isinstance(pick, str) and pick.isidentifier() and not isinstance(value, ast.Dict):
            return ast.copy_location(ast.Attribute(value, pick, ast.Load()), value)
        place = ast.copy_location(ast.Constant(pick), value)
        return ast.copy_location(ast.Subscript(value, place, ast.Load()), value)

    def quantified(
        self, scope: Scope, call: ast.Call, name: str, wanted: bool, q: Question, depth: int
    ) -> Verdict | None:
        """`all(a in KNOWN for a in to)`, or `any(a not in KNOWN for a in to)` being false."""
        inner = call.args[0]
        if not isinstance(inner, ast.GeneratorExp | ast.ListComp):
            return None
        if (name == "all") == wanted:
            if any(generator.ifs for generator in inner.generators):
                return None
            return self.test(scope, inner.elt, wanted, q, depth + 1)
        # `any(to == known for known in KNOWN)`: it holds for one of them, which is enough
        # if the code wrote them all.
        drawn = [scope.walker.ev(generator.iter) for generator in inner.generators]
        if any(self.parts(values, q) for values in drawn):
            return None
        return self.test(scope, inner.elt, wanted, q, depth + 1)

    def text_method(
        self,
        scope: Scope,
        call: ast.Call,
        receiver: ast.expr,
        name: str,
        parts: frozenset[str],
        wanted: bool,
        q: Question,
    ) -> Verdict:
        """A method of the text the model wrote: `to.endswith("@example.com")`."""
        if name in ("is_relative_to",):
            return self.inside(scope, call, receiver, wanted, q)
        if not wanted:
            return weak(self.note(scope, call, "weak", "only rejects some values"))
        if name in ("issubset",):
            return self.equal(
                scope,
                call,
                parts,
                receiver,
                scope.walker.ev(call.args[0]) if call.args else frozenset(),
                q,
            )
        if name in ("startswith", "endswith", "removeprefix") and call.args:
            given = scope.walker.ev(call.args[0])
            texts = constants(given) or constants(self.members(given))
            if not texts:
                if name == "startswith" and self.is_resolved(scope, receiver):
                    return self.inside(scope, call, receiver, wanted, q)
                note = self.note(scope, call, "unread", "compares with text set at run time")
                return unclear(parts, note)
            if name == "startswith" and self.is_resolved(scope, receiver):
                return self.inside(scope, call, receiver, wanted, q)
            found = Shape(starts=tuple(texts)) if name == "startswith" else Shape(ends=tuple(texts))
            return self.shaped(scope, call, receiver, parts, found, q)
        if name in CHARSETS:
            letters = frozenset(c for c in range(128) if chr(c).isalnum() or chr(c) == "_")
            return self.shaped(scope, call, receiver, parts, Shape(chars=letters), q)
        if name in FORMAT_ONLY:
            return weak(self.note(scope, call, "weak", "does not limit which value it is"))
        # The arguments are tested too: `policy_from(a).allows(b)`.
        parts |= self.parts(self.arguments(scope, call), q)
        return unclear(parts, self.note(scope, call, "unread", f"{name}() is not read"))

    def drawn(self, scope: Scope, source: ast.expr, q: Question, depth: int) -> Verdict:
        """`for a in [x for x in to if x in KNOWN]`: every `a` passed the filter."""
        node = self.inline(scope, source)
        if isinstance(node, ast.Call) and _called(node) in ("list", "set", "sorted", "tuple"):
            node = self.inline(scope, node.args[0]) if node.args else node
        if isinstance(node, ast.ListComp | ast.SetComp | ast.GeneratorExp):
            tests = [test for generator in node.generators for test in generator.ifs]
            return every([self.test(scope, test, True, q, depth + 1) for test in tests])
        return NOTHING

    # Paths and patterns -----------------------------------------------------------------

    def inside(
        self, scope: Scope, call: ast.expr, node: ast.expr, wanted: bool, q: Question
    ) -> Verdict:
        """`path.is_relative_to(FOLDER)` holds only for a path without `..` left in it."""
        parts = self.parts(scope.walker.ev(node), q)
        if not parts:
            return NOTHING
        if not wanted:
            return weak(self.note(scope, call, "weak", "only rejects one folder"))
        if not self.is_resolved(scope, node):
            return weak(
                self.note(scope, call, "weak", "`..` in the path gets around it without resolve()")
            )
        return strong(parts, self.note(scope, call, "folder", "has to stay in one folder"))

    def is_resolved(self, scope: Scope, node: ast.expr) -> bool:
        node = self.inline(scope, node)
        return any(
            isinstance(inner, ast.Call)
            and _called(inner) in ("resolve", "realpath", "abspath", "normpath")
            for held in [
                node,
                *[self.inline(scope, n) for n in ast.walk(node) if isinstance(n, ast.Name)],
            ]
            for inner in ast.walk(held)
        )

    def pattern(
        self, scope: Scope, call: ast.Call, name: str, callee: Values
    ) -> tuple[ast.expr, Shape | None] | None:
        """The text a regular expression call tests, and the shape it has to have."""
        if name not in ("match", "fullmatch", "search"):
            return None
        for atom in callee:
            if isinstance(atom, Ext) and atom.path in (f"re.{name}", f"regex.{name}"):
                args = [*call.args, *[k.value for k in call.keywords if k.arg == "string"]]
                if len(args) < 2:
                    return None
                flags = [ast.unparse(a) for a in args[2:]]
                flags += [ast.unparse(k.value) for k in call.keywords if k.arg == "flags"]
                return args[1], self._shape(scope.walker.ev(args[0]), name, " ".join(flags))
            if isinstance(atom, Inst) and atom.kind == "re.pattern" and call.args:
                flags_set = self.heap.get(atom.site, "flags")
                held = self.heap.get(atom.site, "pattern")
                return call.args[0], self._shape(held, name, "X" if flags_set else "")
        return None

    @staticmethod
    def _shape(values: Values, method: str, flags: str) -> Shape | None:
        texts = constants(values)
        if len(texts) != 1 or re.search(r"\bX\b|VERBOSE|MULTILINE|\bM\b", flags):
            return None
        return shape(texts[0], method)

    def shaped(
        self,
        scope: Scope,
        call: ast.expr,
        tested: ast.expr,
        parts: frozenset[str],
        found: Shape | None,
        q: Question,
    ) -> Verdict:
        """Whether text of this shape can still name a target the code did not choose."""
        if found is None:
            note = self.note(scope, call, "unread", "the pattern is not known from the code")
            return unclear(parts, note)
        ok = strong(parts, self.note(scope, call, "pattern", "has to match a fixed form"))
        if found.fixed:
            return ok
        format_only = weak(self.note(scope, call, "weak", "only checks the form"))
        if q.kind in ("outbound-request", "email") and self.is_host(scope, tested):
            return ok if all(end.startswith(".") for end in found.ends) else format_only
        if q.kind == "outbound-request":
            return ok if all(url_host(start) for start in found.starts) else format_only
        if q.kind == "email":
            domains = all(re.fullmatch(r"[^@]*@[\w.-]+", end) for end in found.ends)
            if not domains:
                return format_only
            text = "has to end in a fixed domain; a list of addresses ending in it also passes"
            return strong(parts, self.note(scope, call, "pattern", text))
        if q.kind in ("file-write", "file-delete"):
            return format_only if found.allows("/\\") else ok
        if q.kind in ("shell", "process", "code-execution") and not found.allows(SHELL_SPECIAL):
            note = self.note(scope, call, "charset", "limits the characters, not the value")
            return unclear(parts, note)
        return format_only

    def is_host(self, scope: Scope, node: ast.expr) -> bool:
        """`urlparse(url).hostname`, directly or through a name."""
        node = self.inline(scope, node)
        return any(
            isinstance(n, ast.Attribute) and n.attr in ("hostname", "netloc")
            for n in ast.walk(node)
        )

    # Small helpers ----------------------------------------------------------------------

    def parts(self, values: Values, q: Question) -> frozenset[str]:
        """The arguments of this model's tool call that are in these values."""
        found = {
            part_name(t.part)
            for t in self.interp.deep(values)
            if t.kind == "model" and t.node == q.context
        }
        return frozenset(name for name in found if name is not None)

    def inline(self, scope: Scope, node: ast.expr) -> ast.expr:
        """Follow a name with one definition in this function to the expression behind it."""
        for _ in range(MAX_DEPTH):
            while isinstance(node, ast.Await):
                node = node.value
            if not isinstance(node, ast.Name) or node.id in scope.params:
                return node
            definitions = scope.flow.names.get(node.id, [])
            if len(definitions) != 1 or definitions[0].value is None:
                return node
            node = definitions[0].value
        return node

    def note(
        self, scope: Scope, node: ast.AST, kind: str, what: str, *, secret: bool = False
    ) -> Note:
        """`secret` says the code gives the value of `node` a name that makes it one."""
        shown = _Quoted(secret).visit(copy.deepcopy(node))
        if kind == "unread":
            # Nothing is said about the arguments of code that was not read, and they may hold
            # anything, so they are left out.
            shown = _NoArguments().visit(shown)
        text = " ".join(ast.unparse(shown).split())
        if len(text) > MAX_TEXT:
            text = text[: MAX_TEXT - 3] + "..."
        return Note(scope.file, getattr(node, "lineno", 0), kind, f"`{text}` {what}")


class _Quoted(ast.NodeTransformer):
    """Code as it may be shown in a report: without what is written in it and must not be."""

    def __init__(self, secret: bool = False) -> None:
        self.secret = secret

    def visit_Constant(self, node: ast.Constant) -> ast.Constant:
        if isinstance(node.value, str):
            node.value = "***" if self.secret else quoted(node.value)
        elif isinstance(node.value, bytes):
            node.value = "***"
        return node

    def visit_Compare(self, node: ast.Compare) -> ast.AST:
        return self.hidden(node, [node.left, *node.comparators])

    def visit_Call(self, node: ast.Call) -> ast.AST:
        for keyword in node.keywords:
            if keyword.arg and _secret_name(keyword.arg):
                _Hidden().visit(keyword.value)
        return self.hidden(node, node.args)

    def visit_Dict(self, node: ast.Dict) -> ast.AST:
        for key, value in zip(node.keys, node.values, strict=True):
            if isinstance(key, ast.Constant) and _secret_name(str(key.value)):
                _Hidden().visit(value)
        return self.generic_visit(node)

    def hidden(self, node: ast.AST, sides: list[ast.expr]) -> ast.AST:
        """`password == "..."`: what a secret is compared with is the secret."""
        if any(_names_secret(side) for side in sides):
            for side in sides:
                _Hidden().visit(side)
        return self.generic_visit(node)


class _Hidden(ast.NodeTransformer):
    """Blank all the text written under a node, but not the names things are looked up by."""

    def visit_Constant(self, node: ast.Constant) -> ast.Constant:
        if isinstance(node.value, str | bytes):
            node.value = "***"
        return node

    def visit_Subscript(self, node: ast.Subscript) -> ast.AST:
        node.value = self.visit(node.value)
        return node

    def visit_Call(self, node: ast.Call) -> ast.AST:
        # A lookup with a default: the name looked up stays, the default goes.
        func = node.func
        name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
        node.func = self.visit(func)
        node.args = [
            given if position == 0 and name in ("get", "getenv", "pop") else self.visit(given)
            for position, given in enumerate(node.args)
        ]
        for keyword in node.keywords:
            keyword.value = self.visit(keyword.value)
        return node


class _NoArguments(ast.NodeTransformer):
    """Every call written as `name(...)`."""

    def visit_Call(self, node: ast.Call) -> ast.AST:
        node.func = self.visit(node.func)
        if node.args or node.keywords:
            node.args, node.keywords = [ast.Constant(value=...)], []
        return node


def _secret_name(name: str) -> bool:
    # `auth=("user", "password")` and the `Authorization` header are not leaks by their names
    # alone, but what is written in them is not to be repeated.
    return names_secret(name) or name.lower() in ("auth", "authorization")


def _is_empty(node: ast.expr) -> bool:
    """`()`, `[]`, `{}`, `set()` and `frozenset()`."""
    if isinstance(node, ast.Tuple | ast.List):
        return not node.elts
    if isinstance(node, ast.Dict):
        return not node.keys
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id in ("set", "frozenset", "tuple", "list", "dict")
        and not node.args
        and not node.keywords
    )


def _names_secret(node: ast.expr) -> bool:
    if isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Constant):
        return names_secret(str(node.slice.value))
    name = node.attr if isinstance(node, ast.Attribute) else getattr(node, "id", "")
    return bool(name) and names_secret(name)


def _truth_of(expr: ast.expr) -> bool | None:
    """Whether an expression is truthy, when the syntax alone says so."""
    if isinstance(expr, ast.Constant):
        return bool(expr.value)
    if isinstance(expr, ast.JoinedStr):
        texts = [v.value for v in expr.values if isinstance(v, ast.Constant)]
        return True if any(texts) else None
    if isinstance(expr, ast.Tuple | ast.List | ast.Set):
        return bool(expr.elts)
    if isinstance(expr, ast.Dict):
        return bool(expr.keys)
    return None


ABORTING = {"typer.confirm", "click.confirm"}


def _called(call: ast.Call) -> str:
    func = call.func
    return func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")


def _only_if_raising(verdict: Verdict) -> Verdict:
    return NOTHING if verdict.switch else verdict


def _changes(cond: Cond) -> list[Rebound]:
    """The assignments in a condition, also those in only one arm of an `if`."""
    if isinstance(cond, Rebound):
        return [cond]
    if isinstance(cond, AllOf | AnyOf):
        return [change for part in cond.parts for change in _changes(part)]
    return []


def _names(cond: Cond) -> frozenset[str]:
    """The names a condition looks at."""
    if isinstance(cond, AllOf | AnyOf):
        return frozenset().union(*(_names(part) for part in cond.parts))
    if isinstance(cond, Rebound):
        return frozenset()
    if isinstance(cond, Test):
        node = cond.expr
    else:
        node = cond.call if isinstance(cond, Returned) else cond.source
    return frozenset(n.id for n in ast.walk(node) if isinstance(n, ast.Name))


def _without(verdict: Verdict, parts: frozenset[str]) -> Verdict:
    return replace(verdict, covers=verdict.covers - parts, unclear=verdict.unclear - parts)


def _split(cond: AnyOf) -> tuple[tuple[Test, Conds], tuple[Test, Conds]] | None:
    """The two arms of one `if` that both go on, each with its test taken off."""
    if len(cond.parts) != 2:
        return None
    a, b = cond.parts
    if not isinstance(a, AllOf) or not isinstance(b, AllOf) or not a.parts or not b.parts:
        return None
    yes, no = a.parts[0], b.parts[0]
    if not isinstance(yes, Test) or not isinstance(no, Test) or yes.expr is not no.expr:
        return None
    return (yes, a.parts[1:]), (no, b.parts[1:])


def _as_weak(note: Note) -> Note:
    return Note(note.file, note.line, "weak", note.text)


def _is_none(node: ast.expr) -> bool:
    return isinstance(node, ast.Constant) and node.value is None


def _is_true(node: ast.expr) -> bool:
    return isinstance(node, ast.Constant) and node.value is True


def _is_subset(node: ast.expr) -> bool:
    return isinstance(node, ast.Set | ast.SetComp) or (
        isinstance(node, ast.Call) and _called(node) in ("set", "frozenset", "keys")
    )


def _is_setting(expr: ast.expr) -> bool:
    """`settings.auto_approve`, `AUTO_APPROVE`, or an environment lookup of the latter."""
    if isinstance(expr, ast.Name):
        return expr.id.isupper()
    if isinstance(expr, ast.Attribute):
        owner = ast.unparse(expr.value).lower()
        return any(word in owner for word in ("setting", "config", "args", "options", "flags"))
    return isinstance(expr, ast.Call) and "env" in ast.unparse(expr.func).lower()
