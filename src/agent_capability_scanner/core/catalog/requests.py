"""Text that comes in with a request: web handlers, cloud functions, and what a request holds."""

from __future__ import annotations

import ast

from agent_capability_scanner.core.catalog.base import (
    CallCtx,
    ExtHandler,
    InstHandler,
    method,
    register,
)
from agent_capability_scanner.core.values import EMPTY, Cls, Func, Inst, Obj, Values

EXT: dict[str, ExtHandler] = {}
INST: dict[str, InstHandler] = {}

WEB_APP = "web.app"
WEB_ROUTE = "web.route"
WEB_APPS = {
    "fastapi.FastAPI",
    "fastapi.APIRouter",
    "flask.Flask",
    "flask.Blueprint",
    "starlette.applications.Starlette",
    "starlette.routing.Router",
}
ROUTE_METHODS = {"get", "post", "put", "patch", "delete", "route", "api_route", "websocket"}
# The same without a decorator, and where the handler is among the arguments.
ADD_ROUTE = {
    "add_route": (1, "route"),
    "add_websocket_route": (1, "route"),
    "add_api_route": (1, "endpoint"),
    "add_api_websocket_route": (1, "endpoint"),
    "add_url_rule": (2, "view_func"),
}
# The methods of a class that handles requests.
HANDLERS = ("get", "post", "put", "patch", "delete", "head", "options", "on_receive")


@register(EXT, *WEB_APPS)
def _web_app(ctx: CallCtx) -> Values:
    return frozenset({ctx.new(WEB_APP)})


def _web_method(inst: Inst, ctx: CallCtx) -> Values | None:
    name = method(inst)
    if name in ADD_ROUTE:
        index, keyword = ADD_ROUTE[name]
        route(ctx, ctx.arg(index, keyword) | ctx.args.kw.get("endpoint", EMPTY))
        return EMPTY
    if name in ROUTE_METHODS:
        return frozenset({ctx.new(WEB_ROUTE)})
    return None


INST[WEB_APP] = _web_method


@register(EXT, "starlette.routing.Route", "starlette.routing.WebSocketRoute")
def _starlette_route(ctx: CallCtx) -> Values:
    route(ctx, ctx.arg(1, "endpoint"))
    return EMPTY


def route(ctx: CallCtx, target: Values) -> Values:
    """The parameters of a web route come from whoever sends the request."""
    for atom in target:
        if isinstance(atom, Cls):
            made = Obj(atom.qual, ctx.site)
            for name in HANDLERS:
                _from_request(ctx, ctx.interp.class_attribute(atom.qual, name, made), own=True)
    _from_request(ctx, target, own=False)
    return target


def _from_request(ctx: CallCtx, handlers: Values, *, own: bool) -> None:
    for atom in handlers:
        info = ctx.interp.project.functions.get(atom.qual) if isinstance(atom, Func) else None
        if isinstance(atom, Func) and info is not None and info.params():
            # One class can handle several kinds of request. Each is a source of its own.
            site = info.site if own else ctx.site
            taint = ctx.interp.source(ctx.frame, site, "http-request", "route parameters")
            ctx.interp.reads_for(taint, info.display)
            ctx.interp.seed_with(atom, taint, "route")


# Cloud functions ------------------------------------------------------------------------


def cloud_function(ctx: CallCtx, func: Func) -> None:
    """`def handler(event, context)`: AWS Lambda calls it, and no code in the project does.

    The event is a web request, a message, a mail or a file name, whatever the function is
    connected to.
    """
    info = ctx.interp.project.functions[func.qual]
    node = info.node
    if isinstance(node, ast.Lambda) or not _takes_an_event(node):
        return
    taint = ctx.interp.source(ctx.frame, ctx.site, "cloud-event", "the event of a cloud function")
    ctx.interp.reads_for(taint, info.display)
    event: Values = frozenset({taint})
    event |= ctx.interp.whole(ctx.frame, ctx.site, event)
    ctx.interp.started(func, info.params()[0].arg, event)


def _takes_an_event(node: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    given = [*node.args.posonlyargs, *node.args.args]
    if len(given) != 2 or node.args.defaults or node.args.kwonlyargs:
        return False
    event, context = (arg.arg.strip("_").lower() for arg in given)
    shape = ast.unparse(given[1].annotation) if given[1].annotation else ""
    if shape.rsplit(".", 1)[-1] == "LambdaContext" or node.name == "lambda_handler":
        return True
    return event in ("event", "evt") and context in ("context", "ctx", "lambda_context")


# Whole records --------------------------------------------------------------------------

# Methods of a request or a response that read all of it.
WHOLE_RECORD = frozenset({"json", "form", "get_json"})


@register(EXT, "json.loads", "json.load", "yaml.safe_load", "yaml.load", "orjson.loads")
def _parse(ctx: CallCtx) -> Values:
    data = ctx.everything()
    return data | ctx.interp.whole(ctx.frame, ctx.site, data)
