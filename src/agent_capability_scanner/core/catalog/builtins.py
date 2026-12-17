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
    Cls,
    DictV,
    Ext,
    Inst,
    ListV,
    Meth,
    Obj,
    Str,
    Values,
    is_column,
    is_record,
    strings,
    union,
    without_columns,
    without_records,
)

EXT: dict[str, ExtHandler] = {}
INST: dict[str, InstHandler] = {}
PARTIAL = "functools.partial"
# With this many partials in each other, the ways through them are not told apart.
MAX_PARTS = 8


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
    given = ctx.arg(0, "iterable")
    made = new_list(ctx.interp, ctx.site, without_columns(ctx.interp.heap.iterate(given)))
    return made | {a for a in given if is_column(a) and not is_record(a)}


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
        elif atom == Ext("os.environ"):
            every = ctx.interp.leak(ctx.frame, "secret", ctx.site, "the environment", "env")
            ctx.interp.heap_add(ctx.site, ANY_KEY, frozenset({every}))
        else:
            ctx.interp.heap_add(ctx.site, ANY_KEY, without_columns(ctx.deep(frozenset({atom}))))
    for name, values in ctx.args.kw.items():
        put_entry(ctx.interp, ctx.site, frozenset({Str(name)}), values)
    return frozenset({DictV(ctx.site)}) | {a for a in initial if is_column(a)}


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
    for name in names:
        found |= ctx.interp.attributes(ctx.frame, ctx.arg(0, ""), name, ctx.site)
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
    # A plain number has no value here, so the count is kept apart from the values.
    interp.heap_add(site, "count", frozenset({Str(str(len(ctx.args.pos) - 1))}))
    interp.heap_add(site, "star", ctx.args.star)
    interp.heap_add(site, "kwstar", ctx.args.kwstar)
    return frozenset({Inst(PARTIAL, site)})


def _call_partial(inst: Inst, ctx: CallCtx) -> Values | None:
    from agent_capability_scanner.core.interpreter import Args

    if inst.member:
        return None
    entries = ctx.interp.heap.entries(inst.site)
    parts, circle = _parts(inst, ctx)
    if circle or len(parts) > MAX_PARTS:
        return _call_in_any_order(parts, ctx)
    count = max((int(text) for text in strings(frozenset(entries.get("count", ())))), default=0)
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


def _parts(inst: Inst, ctx: CallCtx) -> tuple[list[Inst], bool]:
    """The partials this one is made of, and whether it is one of them: `f = partial(f, x)`."""
    parts, at, circle = [inst], 0, False
    while at < len(parts):
        for atom in sorted(ctx.interp.heap.get(parts[at].site, "func"), key=repr):
            if isinstance(atom, Inst) and atom.kind == PARTIAL and not atom.member:
                circle = circle or atom == inst
                if atom not in parts:
                    parts.append(atom)
        at += 1
    return parts, circle


def _call_in_any_order(parts: list[Inst], ctx: CallCtx) -> Values:
    """In a circle, each lap puts more arguments before the others: any can end up anywhere."""
    from agent_capability_scanner.core.interpreter import Args

    funcs: set[Atom] = set()
    star = set(union(*ctx.args.pos, ctx.args.star))
    kwstar = set(ctx.args.kwstar)
    keywords = dict(ctx.args.kw)
    for part in parts:
        for key, values in ctx.interp.heap.entries(part.site).items():
            if key == "func":
                funcs |= {a for a in values if a not in parts}
            elif key == "kwstar":
                kwstar |= values
            elif key == "star" or key.startswith("i:"):
                star |= values
            elif key.startswith("k:"):
                keywords[key[2:]] = keywords.get(key[2:], EMPTY) | values
    args = Args((), keywords, frozenset(star), frozenset(kwstar))
    return ctx.interp.call(ctx.frame, frozenset(funcs), args, ctx.node, ctx.site)


INST[PARTIAL] = _call_partial


@register(EXT, "builtins.setattr")
def _setattr(ctx: CallCtx) -> Values:
    from agent_capability_scanner.core.catalog.orm import is_row, set_on_row

    for atom in ctx.arg(0, "obj"):
        if isinstance(atom, Obj) and is_row(atom):
            set_on_row(ctx, atom, ctx.arg(1, "name"), ctx.arg(2, "value"))
    return EMPTY


@register(EXT, "builtins.delattr", "builtins.id")
def _nothing(ctx: CallCtx) -> Values:
    return EMPTY


def call_method(meth: Meth, ctx: CallCtx) -> Values:
    """A method of a dict, list or string written in the project."""
    receiver, name = meth.receiver, meth.name
    if isinstance(receiver, ListV):
        return _list_method(receiver, name, ctx)
    if isinstance(receiver, DictV):
        return _dict_method(receiver, name, ctx)
    if isinstance(receiver, Obj):
        return _model_method(receiver, name, ctx)
    if isinstance(receiver, Cls):
        return _class_method(receiver, name, ctx)
    # `", ".join(record)` has the names of its fields.
    return without_records(ctx.everything()) if name == "join" else ctx.everything()


# What pydantic models, dataclasses and named tuples can do without any code in the project.
COPIES = frozenset({"model_copy", "copy", "_replace"})
DUMPS = frozenset({"model_dump", "dict", "_asdict", "model_dump_json", "json"})


# Class methods that make an object from data.
READERS = frozenset(
    {"model_validate", "model_validate_json", "parse_obj", "parse_raw", "from_orm", "_make"}
)


def is_model_method(name: str) -> bool:
    return name in COPIES or name in DUMPS


def is_class_method(name: str) -> bool:
    return name in READERS or name == "model_construct"


def _class_method(receiver: Cls, name: str, ctx: CallCtx) -> Values:
    """`Claim.model_validate(row)`: an object of the class with what the data holds."""
    from agent_capability_scanner.core.interpreter import Args

    if name == "model_construct":
        return ctx.interp.instantiate(ctx.frame, receiver, ctx.args, ctx.site)
    given = ctx.arg(0, "obj") | ctx.arg(0, "json_data")
    tables = frozenset(a for a in given if isinstance(a, DictV))
    made: Values = EMPTY
    if tables:
        made = ctx.interp.instantiate(ctx.frame, receiver, Args(kwstar=tables), ctx.site)
    rest = ctx.deep(given - tables) | {a for a in given if is_column(a)}
    return made | ctx.interp.read_as(ctx.frame, rest, receiver.qual, ctx.site)


@register(EXT, "dataclasses.asdict", "builtins.vars")
def _as_dict(ctx: CallCtx) -> Values:
    """Every field of an object by its name, as `model_dump` gives them."""
    from agent_capability_scanner.core.catalog.orm import every_column, is_row

    given = ctx.arg(0, "obj")
    objects = [a for a in sorted(given, key=repr) if isinstance(a, Obj)]
    found = set(ctx.deep(given - frozenset(objects)))
    for atom in objects:
        found |= _model_method(atom, "model_dump", ctx)
        if is_row(atom):
            found |= every_column(ctx.interp, ctx.frame, atom, ctx.site)
    return frozenset(found)


@register(EXT, "dataclasses.field", "pydantic.Field", "pydantic.fields.Field", "attrs.field")
def _field(ctx: CallCtx) -> Values:
    """A field's value when nobody gives one: the default, or what its factory returns."""
    from agent_capability_scanner.core.interpreter import Args

    default = ctx.arg(0, "default") if ctx.has(0, "default") else EMPTY
    factory = ctx.args.kw.get("default_factory", EMPTY) | ctx.args.kw.get("factory", EMPTY)
    made = ctx.interp.call(ctx.frame, factory, Args(), ctx.node, ctx.site) if factory else EMPTY
    return default | made


def _model_method(receiver: Obj, name: str, ctx: CallCtx) -> Values:
    """`settings.model_dump()` holds every field, apart from those it is told to leave out."""
    heap = ctx.interp.heap
    if name in COPIES:
        return frozenset({receiver}) | ctx.everything()
    left_out = set(strings(heap.iterate(ctx.args.kw.get("exclude", EMPTY))))
    asked_for = set(strings(heap.iterate(ctx.args.kw.get("include", EMPTY))))
    held: set[Atom] = set()
    for entry, values in list(heap.entries(receiver.site).items()):
        field = entry.removeprefix("a:")
        if field == entry or field in left_out or (asked_for and field not in asked_for):
            continue
        held |= values
        if not name.endswith("json"):
            put_entry(ctx.interp, ctx.site, frozenset({Str(field)}), frozenset(values))
    return ctx.deep(frozenset(held)) if name.endswith("json") else frozenset({DictV(ctx.site)})


# Methods after which an element may sit at a different index than before.
SHIFTING = {"insert", "pop", "popleft", "remove", "sort", "reverse", "rotate", "appendleft"}
SHIFTING |= {"extendleft"}


def _list_method(receiver: ListV, name: str, ctx: CallCtx) -> Values:
    from agent_capability_scanner.core.catalog.orm import ROW_AS_A_WHOLE, change_list

    heap = ctx.interp.heap
    change_list(ctx, receiver, name)
    if name in ROW_AS_A_WHOLE:
        return frozenset({receiver})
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
        found = interp.lookup(ctx.frame, receiver, ctx.arg(0, ""), ctx.site)
        return found | ctx.arg(1, "")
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
