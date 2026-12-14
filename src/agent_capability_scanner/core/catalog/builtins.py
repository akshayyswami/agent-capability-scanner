"""Python built-ins, and the methods of dicts, lists and strings.

Built-ins not listed here are treated like any other outside call: the result carries the
data of the arguments.
"""

from __future__ import annotations

from agent_capability_scanner.core.catalog.base import (
    CallCtx,
    ExtHandler,
    InstHandler,
    dict_lookup,
    merge_dicts,
    new_list,
    put_entry,
    register,
    tagged,
)
from agent_capability_scanner.core.values import (
    ANY_KEY,
    ELEMENTS,
    EMPTY,
    KEYS,
    Atom,
    DictV,
    Ext,
    Inst,
    ListV,
    Meth,
    Str,
    Values,
)

EXT: dict[str, ExtHandler] = {}
INST: dict[str, InstHandler] = {}
PARTIAL = "functools.partial"


@register(EXT, "builtins.input")
def _input(ctx: CallCtx) -> Values:
    return frozenset({ctx.source("user-input", "builtins.input")})


@register(
    EXT,
    "builtins.list",
    "builtins.tuple",
    "builtins.set",
    "builtins.frozenset",
    "builtins.sorted",
    "builtins.reversed",
    "collections.deque",
)
def _collect(ctx: CallCtx) -> Values:
    return new_list(ctx.interp, ctx.site, ctx.interp.heap.iterate(ctx.arg(0, "iterable")))


@register(EXT, "builtins.dict", "collections.OrderedDict")
def _dict(ctx: CallCtx) -> Values:
    return _fill_dict(ctx, ctx.arg(0, ""))


@register(EXT, "collections.defaultdict")
def _defaultdict(ctx: CallCtx) -> Values:
    from agent_capability_scanner.core.interpreter import Args

    # Every missing key reads as the one object the factory makes.
    factory = ctx.arg(0, "default_factory")
    made = ctx.interp.call(ctx.frame, factory, Args(), None, tagged(ctx.site, "default"))
    ctx.interp.heap_add(ctx.site, ANY_KEY, made)
    return _fill_dict(ctx, ctx.arg(1, ""))


def _fill_dict(ctx: CallCtx, initial: Values) -> Values:
    for atom in initial:
        if isinstance(atom, DictV):
            merge_dicts(ctx.interp, ctx.site, frozenset({atom}))
        else:
            ctx.interp.heap_add(ctx.site, ANY_KEY, ctx.deep(frozenset({atom})))
    for name, values in ctx.args.kw.items():
        put_entry(ctx.interp, ctx.site, frozenset({Str(name)}), values)
    return frozenset({DictV(ctx.site)})


@register(EXT, "builtins.iter")
def _iter(ctx: CallCtx) -> Values:
    return ctx.arg(0, "")


@register(EXT, "builtins.next")
def _next(ctx: CallCtx) -> Values:
    return ctx.interp.heap.iterate(ctx.arg(0, "")) | ctx.arg(1, "default")


@register(EXT, "builtins.max", "builtins.min")
def _pick(ctx: CallCtx) -> Values:
    if len(ctx.args.pos) == 1:
        return ctx.interp.heap.iterate(ctx.args.pos[0])
    return ctx.args.all()


@register(EXT, "builtins.enumerate")
def _enumerate(ctx: CallCtx) -> Values:
    pair = tagged(ctx.site, "pair")
    items = ctx.interp.heap.iterate(ctx.arg(0, "iterable"))
    ctx.interp.heap_add(pair, "i:1", items)
    ctx.interp.heap_add(pair, ELEMENTS, items)
    return new_list(ctx.interp, ctx.site, frozenset({ListV(pair)}))


@register(EXT, "builtins.zip")
def _zip(ctx: CallCtx) -> Values:
    pair = tagged(ctx.site, "pair")
    for index, values in enumerate(ctx.args.pos):
        items = ctx.interp.heap.iterate(values)
        ctx.interp.heap_add(pair, f"i:{index}", items)
        ctx.interp.heap_add(pair, ELEMENTS, items)
    return new_list(ctx.interp, ctx.site, frozenset({ListV(pair)}))


@register(EXT, "builtins.map")
def _map(ctx: CallCtx) -> Values:
    from agent_capability_scanner.core.interpreter import Args

    columns = tuple(ctx.interp.heap.iterate(values) for values in ctx.args.pos[1:])
    made = ctx.interp.call(ctx.frame, ctx.arg(0, "function"), Args(columns), None, ctx.site)
    return new_list(ctx.interp, ctx.site, made)


@register(EXT, "builtins.filter")
def _filter(ctx: CallCtx) -> Values:
    from agent_capability_scanner.core.interpreter import Args

    items = ctx.interp.heap.iterate(ctx.arg(1, "iterable"))
    ctx.interp.call(ctx.frame, ctx.arg(0, "function"), Args((items,)), None, ctx.site)
    return new_list(ctx.interp, ctx.site, items)


@register(EXT, "builtins.getattr")
def _getattr(ctx: CallCtx) -> Values:
    names = ctx.strings(1, "name")
    found: set[Atom] = set(ctx.arg(2, "default"))
    if not names:
        ctx.not_checked("an attribute chosen at run time is not followed")
        return frozenset(found | ctx.deep(ctx.arg(0, "")))
    for atom in ctx.arg(0, ""):
        for name in names:
            found |= ctx.interp.attribute(ctx.frame, atom, name, ctx.site)
    return frozenset(found)


@register(EXT, "builtins.globals", "builtins.locals", "builtins.vars", "builtins.__import__")
def _dynamic(ctx: CallCtx) -> Values:
    ctx.not_checked("names looked up at run time are not followed")
    return EMPTY


@register(EXT, "importlib.import_module")
def _import_module(ctx: CallCtx) -> Values:
    ctx.not_checked("a module chosen at run time is not followed")
    return EMPTY


@register(EXT, "builtins.eval", "builtins.exec")
def _eval(ctx: CallCtx) -> Values:
    api = "builtins.eval" if ctx.node is None else _name(ctx)
    ctx.effect("code-execution", api, {"source": ctx.arg(0, "source")})
    return ctx.everything()


def _name(ctx: CallCtx) -> str:
    func = ctx.node.func if ctx.node else None
    name = getattr(func, "id", None) or getattr(func, "attr", None) or "eval"
    return f"builtins.{name}"


@register(
    EXT,
    "builtins.staticmethod",
    "builtins.classmethod",
    "builtins.property",
    "functools.cached_property",
    "functools.wraps()",
    "functools.lru_cache",
    "functools.cache",
)
def _same(ctx: CallCtx) -> Values:
    return ctx.arg(0, "")


@register(EXT, "functools.wraps")
def _wraps(ctx: CallCtx) -> Values:
    # `functools.wraps(f)` makes a decorator that returns the function it decorates.
    return frozenset({Ext("functools.wraps()")})


@register(EXT, "functools.partial")
def _partial(ctx: CallCtx) -> Values:
    interp, site = ctx.interp, ctx.site
    interp.heap_add(site, "func", ctx.arg(0, "func"))
    for index, values in enumerate(ctx.args.pos[1:]):
        interp.heap_add(site, f"i:{index}", values)
    for name, values in ctx.args.kw.items():
        interp.heap_add(site, f"k:{name}", values)
    interp.heap_add(site, "star", ctx.args.star)
    interp.heap_add(site, "kwstar", ctx.args.kwstar)
    return frozenset({Inst(PARTIAL, site)})


def _call_partial(inst: Inst, ctx: CallCtx) -> Values | None:
    from agent_capability_scanner.core.interpreter import Args

    if inst.member:
        return None
    entries = ctx.interp.heap.entries(inst.site)
    count = sum(1 for key in entries if key.startswith("i:"))
    stored = tuple(frozenset(entries.get(f"i:{index}", ())) for index in range(count))
    keywords = {key[2:]: frozenset(v) for key, v in entries.items() if key.startswith("k:")}
    for name, values in ctx.args.kw.items():
        keywords[name] = keywords.get(name, EMPTY) | values
    args = Args(
        stored + ctx.args.pos,
        keywords,
        frozenset(entries.get("star", ())) | ctx.args.star,
        frozenset(entries.get("kwstar", ())) | ctx.args.kwstar,
    )
    func = frozenset(entries.get("func", ()))
    return ctx.interp.call(ctx.frame, func, args, ctx.node, ctx.site)


INST[PARTIAL] = _call_partial


@register(EXT, "builtins.print", "builtins.setattr", "builtins.delattr", "builtins.id")
def _nothing(ctx: CallCtx) -> Values:
    return EMPTY


def call_method(meth: Meth, ctx: CallCtx) -> Values:
    """A method of a dict, list or string written in the project."""
    receiver, name = meth.receiver, meth.name
    if isinstance(receiver, ListV):
        return _list_method(receiver, name, ctx)
    if isinstance(receiver, DictV):
        return _dict_method(receiver, name, ctx)
    return ctx.everything()


# Methods after which an element may sit at a different index than before.
SHIFTING = {"insert", "pop", "popleft", "remove", "sort", "reverse", "rotate", "appendleft"}
SHIFTING |= {"extendleft"}


def _list_method(receiver: ListV, name: str, ctx: CallCtx) -> Values:
    heap = ctx.interp.heap
    if name in SHIFTING:
        _forget_positions(receiver, ctx)
    if name in ("append", "add", "appendleft"):
        ctx.interp.heap_add(receiver.site, ELEMENTS, ctx.arg(0, ""))
        return EMPTY
    if name in ("extend", "update", "extendleft"):
        ctx.interp.heap_add(receiver.site, ELEMENTS, heap.iterate(ctx.arg(0, "")))
        _forget_positions(receiver, ctx)
        return EMPTY
    if name == "insert":
        ctx.interp.heap_add(receiver.site, ELEMENTS, ctx.arg(1, ""))
        _forget_positions(receiver, ctx)
        return EMPTY
    if name in ("pop", "popleft"):
        return heap.get(receiver.site, ELEMENTS)
    if name == "copy":
        return frozenset({receiver})
    return ctx.deep(frozenset({receiver}))


def _forget_positions(receiver: ListV, ctx: CallCtx) -> None:
    """Let every known index hold any element, since elements have moved."""
    entries = ctx.interp.heap.entries(receiver.site)
    every: set[Atom] = set(entries.get(ELEMENTS, ()))
    indexes = [key for key in entries if key.startswith("i:")]
    for key in indexes:
        every |= entries[key]
    for key in indexes:
        ctx.interp.heap_add(receiver.site, key, frozenset(every))


def _dict_method(receiver: DictV, name: str, ctx: CallCtx) -> Values:
    heap = ctx.interp.heap
    interp = ctx.interp
    if name in ("get", "pop"):
        return dict_lookup(heap, receiver, ctx.arg(0, "")) | ctx.arg(1, "")
    if name == "setdefault":
        put_entry(interp, receiver.site, ctx.arg(0, ""), ctx.arg(1, ""))
        return dict_lookup(heap, receiver, ctx.arg(0, ""))
    if name == "update":
        merge_dicts(interp, receiver.site, ctx.arg(0, ""))
        for key, values in ctx.args.kw.items():
            put_entry(interp, receiver.site, frozenset({Str(key)}), values)
        return EMPTY
    every = dict_lookup(heap, receiver, EMPTY)
    if name == "items":
        pair = tagged(ctx.site, "pair")
        interp.heap_add(pair, "i:0", heap.get(receiver.site, KEYS))
        interp.heap_add(pair, "i:1", every)
        interp.heap_add(pair, ELEMENTS, heap.get(receiver.site, KEYS) | every)
        return new_list(interp, ctx.site, frozenset({ListV(pair)}))
    if name == "keys":
        return new_list(interp, ctx.site, heap.get(receiver.site, KEYS))
    if name == "values":
        return new_list(interp, ctx.site, every)
    if name == "copy":
        return frozenset({receiver})
    return ctx.deep(frozenset({receiver}))
