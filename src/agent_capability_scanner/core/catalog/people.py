"""Where a program asks a person, and which checks come with a library."""

from __future__ import annotations

from agent_capability_scanner.core.catalog.base import (
    CallCtx,
    ExtHandler,
    InstHandler,
    method,
    register,
)
from agent_capability_scanner.core.values import EMPTY, Inst, Values

EXT: dict[str, ExtHandler] = {}
INST: dict[str, InstHandler] = {}

MCP_CONTEXT = "mcp.context"
INTERRUPTS = ("langgraph.types.interrupt", "langgraph.graph.interrupt")
PROMPTS = (
    "builtins.input",
    "typer.confirm",
    "typer.prompt",
    "click.confirm",
    "click.prompt",
    "rich.prompt.Confirm.ask",
    "rich.prompt.Prompt.ask",
)


SCREEN = (
    "builtins.print",
    "typer.echo",
    "typer.secho",
    "click.echo",
    "click.secho",
    "rich.print",
    "rich.pretty.pprint",
    "pprint.pprint",
    "pprint.pp",
    "sys.stdout.write",
    "sys.stderr.write",
)
CONSOLE = "rich.console"


def _screen(ctx: CallCtx) -> Values:
    ctx.interp.show(ctx.frame, ctx.site, ctx.args.all())
    return EMPTY


for _path in SCREEN:
    EXT[_path] = _screen


@register(EXT, "rich.console.Console", "rich.get_console")
def _console(ctx: CallCtx) -> Values:
    return frozenset({ctx.new(CONSOLE)})


def _console_method(inst: Inst, ctx: CallCtx) -> Values | None:
    if method(inst) == "input":
        shown = ctx.everything()
        return frozenset({ctx.interp.person(ctx.frame, ctx.site, "rich.Console.input", shown)})
    if method(inst) in ("print", "print_json", "log", "rule"):
        return _screen(ctx)
    return None


INST[CONSOLE] = _console_method


def _prompt(path: str) -> ExtHandler:
    def handler(ctx: CallCtx) -> Values:
        return frozenset({ctx.interp.person(ctx.frame, ctx.site, path, ctx.everything())})

    return handler


for _path in (*PROMPTS, *INTERRUPTS):
    EXT[_path] = _prompt(_path)


@register(EXT, "questionary.confirm", "questionary.text", "questionary.select")
def _questionary(ctx: CallCtx) -> Values:
    return frozenset({ctx.new("questionary", ctx.everything())})


def _questionary_ask(inst: Inst, ctx: CallCtx) -> Values | None:
    if method(inst) in ("ask", "ask_async", "unsafe_ask"):
        shown = ctx.deep(frozenset({Inst("questionary", inst.site)}))
        return frozenset({ctx.interp.person(ctx.frame, ctx.site, "questionary.ask", shown)})
    return None


INST["questionary"] = _questionary_ask


def _mcp_context(inst: Inst, ctx: CallCtx) -> Values | None:
    name = method(inst)
    if name in ("elicit", "elicit_url"):
        # The server asks the client, which normally shows the question to its user.
        return frozenset(
            {ctx.interp.person(ctx.frame, ctx.site, f"mcp.Context.{name}", ctx.everything())}
        )
    if name in ("debug", "info", "warning", "error", "log"):
        ctx.interp.log(ctx.frame, ctx.site, f"mcp.Context.{name}", ctx.args.all())
        return frozenset()
    return None


INST[MCP_CONTEXT] = _mcp_context
