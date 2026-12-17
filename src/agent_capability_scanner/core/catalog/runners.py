"""Standard library and framework calls that run a function they are given."""

from __future__ import annotations

from agent_capability_scanner.core.catalog.base import (
    CallCtx,
    ExtHandler,
    InstHandler,
    method,
    register,
)
from agent_capability_scanner.core.values import CONTENTS, EMPTY, Atom, Func, Inst, Values

EXT: dict[str, ExtHandler] = {}
INST: dict[str, InstHandler] = {}
EXECUTOR = "concurrent.executor"
FUTURE = "concurrent.future"
THREAD = "threading.thread"
LOOP = "asyncio.loop"
BACKGROUND = "web.background"
BACKGROUND_TASKS = (
    "starlette.background.BackgroundTasks",
    "fastapi.BackgroundTasks",
    "fastapi.background.BackgroundTasks",
)


def run(ctx: CallCtx, func: Values, skip: int) -> Values:
    """Call `func` with the arguments after the first `skip`."""
    from agent_capability_scanner.core.interpreter import Args

    args = Args(ctx.args.pos[skip:], ctx.args.kw, ctx.args.star, ctx.args.kwstar)
    return ctx.interp.call(ctx.frame, func, args, ctx.node, ctx.site)


@register(
    EXT,
    "asyncio.to_thread",
    "anyio.to_thread.run_sync",
    "starlette.concurrency.run_in_threadpool",
    "fastapi.concurrency.run_in_threadpool",
)
def _to_thread(ctx: CallCtx) -> Values:
    return run(ctx, ctx.arg(0, "func"), 1)


@register(EXT, "starlette.background.BackgroundTask")
def _background_task(ctx: CallCtx) -> Values:
    """Work for after the response: `BackgroundTask(send, address)`."""
    run(ctx, ctx.arg(0, "func"), 1)
    return frozenset({ctx.new(BACKGROUND)})


@register(EXT, *BACKGROUND_TASKS)
def _background_tasks(ctx: CallCtx) -> Values:
    return frozenset({ctx.new(BACKGROUND)})


def _add_task(inst: Inst, ctx: CallCtx) -> Values | None:
    if method(inst) != "add_task":
        return None
    run(ctx, ctx.arg(0, "func"), 1)
    return EMPTY


INST[BACKGROUND] = _add_task


@register(
    EXT,
    "concurrent.futures.ThreadPoolExecutor",
    "concurrent.futures.ProcessPoolExecutor",
    "multiprocessing.Pool",
    "multiprocessing.pool.ThreadPool",
)
def _executor(ctx: CallCtx) -> Values:
    return frozenset({ctx.new(EXECUTOR)})


def _future(ctx: CallCtx, result: Values) -> Values:
    made = Inst(FUTURE, ctx.site)
    ctx.interp.heap_add(ctx.site, "result", result)
    ctx.interp.heap_add(ctx.site, CONTENTS, ctx.deep(result))
    return frozenset({made})


def _executor_method(inst: Inst, ctx: CallCtx) -> Values | None:
    from agent_capability_scanner.core.interpreter import Args

    name = method(inst)
    if name in ("submit", "apply", "apply_async"):
        return _future(ctx, run(ctx, ctx.arg(0, "fn"), 1))
    if name in ("map", "imap", "imap_unordered", "starmap"):
        columns = tuple(ctx.interp.heap.iterate(values) for values in ctx.args.pos[1:])
        made = ctx.interp.call(ctx.frame, ctx.arg(0, "fn"), Args(columns), None, ctx.site)
        return _future(ctx, made) | made
    return None


INST[EXECUTOR] = _executor_method


def _future_method(inst: Inst, ctx: CallCtx) -> Values | None:
    if method(inst) in ("result", "get"):
        return ctx.interp.heap.get(inst.site, "result")
    return None


INST[FUTURE] = _future_method


@register(EXT, "asyncio.get_event_loop", "asyncio.get_running_loop", "asyncio.new_event_loop")
def _loop(ctx: CallCtx) -> Values:
    return frozenset({ctx.new(LOOP)})


def _loop_method(inst: Inst, ctx: CallCtx) -> Values | None:
    if method(inst) == "run_in_executor":
        return run(ctx, ctx.arg(1, "func"), 2)
    if method(inst) in ("run_until_complete", "create_task"):
        return ctx.arg(0, "future")
    return None


INST[LOOP] = _loop_method


@register(EXT, "asyncio.run", "asyncio.create_task", "asyncio.wait_for", "asyncio.shield")
def _awaited(ctx: CallCtx) -> Values:
    # A project coroutine has already been followed when it was called.
    return ctx.arg(0, "main") | ctx.arg(0, "coro") | ctx.arg(0, "fut")


@register(EXT, "asyncio.gather")
def _gather(ctx: CallCtx) -> Values:
    from agent_capability_scanner.core.catalog.base import new_list

    return new_list(ctx.interp, ctx.site, ctx.args.all())


@register(EXT, "threading.Thread", "threading.Timer", "multiprocessing.Process")
def _thread(ctx: CallCtx) -> Values:
    from agent_capability_scanner.core.interpreter import Args

    positions = {"target": 1, "function": 1, "args": 3}
    target = ctx.arg(positions["target"], "target") | ctx.args.kw.get("function", EMPTY)
    given = ctx.args.kw.get("args", EMPTY)
    columns: list[Values] = []
    for atom in given:
        entries = ctx.interp.heap.entries(atom.site) if hasattr(atom, "site") else {}
        count = sum(1 for key in entries if key.startswith("i:"))
        columns = [frozenset(entries.get(f"i:{index}", ())) for index in range(count)]
    kwargs = ctx.args.kw.get("kwargs", EMPTY)
    funcs: set[Atom] = {atom for atom in target if isinstance(atom, Func | Inst)}
    ctx.interp.call(
        ctx.frame, frozenset(funcs), Args(tuple(columns), kwstar=kwargs), None, ctx.site
    )
    return frozenset({ctx.new(THREAD)})
