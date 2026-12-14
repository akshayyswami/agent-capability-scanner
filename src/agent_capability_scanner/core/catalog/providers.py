"""Model SDKs and agent frameworks: where a model reads a context and which tools it gets."""

from __future__ import annotations

from agent_capability_scanner.core.catalog.base import (
    CallCtx,
    ExtHandler,
    InstHandler,
    merge_dicts,
    method,
    register,
    tagged,
)
from agent_capability_scanner.core.values import (
    ANY_KEY,
    EMPTY,
    Atom,
    DictV,
    Func,
    Inst,
    Site,
    Str,
    Taint,
    Values,
    strings,
)

EXT: dict[str, ExtHandler] = {}
INST: dict[str, InstHandler] = {}

OPENAI = "openai.client"
ANTHROPIC = "anthropic.client"
BEDROCK = "boto3.client:bedrock-runtime"
CHAT = "langchain.chat_model"
TOOL_FN = "tool.function"
TOOL_DECORATOR = "tool.decorator"
GRAPH = "langgraph.graph"
COMPILED = "langgraph.compiled"
AGENT = "langgraph.agent"
TOOL_NODE = "langgraph.tool_node"
COMMAND = "langgraph.command"
SERVER = "mcp.server"
MCP_DECORATOR = "mcp.decorator"
WEB_APP = "web.app"
WEB_ROUTE = "web.route"

OPENAI_CLIENTS = {
    "openai.OpenAI",
    "openai.AsyncOpenAI",
    "openai.AzureOpenAI",
    "openai.AsyncAzureOpenAI",
}
ANTHROPIC_CLIENTS = {
    f"anthropic.{name}"
    for name in (
        "Anthropic",
        "AsyncAnthropic",
        "AnthropicBedrock",
        "AsyncAnthropicBedrock",
        "AnthropicVertex",
        "AsyncAnthropicVertex",
    )
}
OPENAI_METHODS = {
    "chat.completions.create",
    "chat.completions.parse",
    "chat.completions.stream",
    "beta.chat.completions.parse",
    "beta.chat.completions.stream",
    "responses.create",
    "responses.parse",
    "responses.stream",
    "completions.create",
}
ANTHROPIC_METHODS = {
    "messages.create",
    "messages.stream",
    "messages.parse",
    "beta.messages.create",
    "beta.messages.stream",
    "beta.messages.parse",
    "beta.messages.tool_runner",
}
BEDROCK_METHODS = {
    "converse",
    "converse_stream",
    "invoke_model",
    "invoke_model_with_response_stream",
}
TOOL_ARGS = {"tools", "functions", "toolConfig"}
NOT_INPUT = TOOL_ARGS | {"model", "modelId", "tool_choice", "response_format", "max_tokens"}
CHAT_PACKAGES = {
    "langchain_openai",
    "langchain_anthropic",
    "langchain_aws",
    "langchain_google_genai",
    "langchain_google_vertexai",
    "langchain_mistralai",
    "langchain_groq",
    "langchain_ollama",
    "langchain_community",
    "langchain_fireworks",
    "langchain_together",
    "langchain_deepseek",
    "langchain_xai",
    "langchain_huggingface",
    "langchain_cohere",
}
CHAT_FACTORIES = {
    "langchain.chat_models.init_chat_model",
    "langchain.chat_models.base.init_chat_model",
}
INVOKE = {
    "invoke",
    "ainvoke",
    "stream",
    "astream",
    "batch",
    "abatch",
    "predict",
    "apredict",
    "generate",
    "agenerate",
}
SERVERS = {
    "mcp.server.MCPServer",
    "mcp.server.mcpserver.MCPServer",
    "mcp.server.mcpserver.server.MCPServer",
    "mcp.server.fastmcp.FastMCP",
    "mcp.server.fastmcp.server.FastMCP",
    "fastmcp.FastMCP",
    "fastmcp.server.FastMCP",
    "fastmcp.server.server.FastMCP",
}
LOW_LEVEL_SERVERS = {
    "mcp.server.Server",
    "mcp.server.lowlevel.Server",
    "mcp.server.lowlevel.server.Server",
}
LC_TOOL_DECORATORS = {
    "langchain_core.tools.tool",
    "langchain_core.tools.convert.tool",
    "langchain.tools.tool",
    "langchain.agents.tool",
}
ANTHROPIC_TOOL_DECORATORS = {
    "anthropic.beta_tool",
    "anthropic.beta_async_tool",
    "anthropic.lib.tools.beta_tool",
}
WEB_APPS = {"fastapi.FastAPI", "fastapi.APIRouter", "flask.Flask", "flask.Blueprint"}
ROUTE_METHODS = {"get", "post", "put", "patch", "delete", "route", "api_route", "websocket"}


def model_call(ctx: CallCtx, api: str, provider: str, extra_inputs: Values = EMPTY) -> Values:
    inputs: set[Atom] = set(extra_inputs)
    for values in ctx.args.pos:
        inputs |= values
    for name, values in ctx.args.kw.items():
        if name not in NOT_INPUT:
            inputs |= values
    inputs |= ctx.args.star | ctx.args.kwstar
    tools: set[Atom] = set()
    for name in TOOL_ARGS:
        tools |= ctx.args.kw.get(name, EMPTY)
    found = ctx.interp.model_call(
        ctx.frame, ctx.site, api, provider, frozenset(inputs), frozenset(tools)
    )
    context = ctx.interp.record.contexts[found.node]
    context.tools_given = context.tools_given or any(name in ctx.args.kw for name in TOOL_ARGS)
    if "mcp_servers" in ctx.args.kw:
        ctx.not_checked("tools of a remote MCP server are not analyzed")
    return frozenset({found})


# OpenAI, Anthropic, Bedrock -------------------------------------------------------------


@register(EXT, *OPENAI_CLIENTS)
def _openai(ctx: CallCtx) -> Values:
    return frozenset({ctx.new(OPENAI)})


@register(EXT, *ANTHROPIC_CLIENTS)
def _anthropic(ctx: CallCtx) -> Values:
    return frozenset({ctx.new(ANTHROPIC)})


def _openai_method(inst: Inst, ctx: CallCtx) -> Values | None:
    if inst.member in OPENAI_METHODS:
        return model_call(ctx, f"openai.{inst.member}", "openai")
    return None


def _anthropic_method(inst: Inst, ctx: CallCtx) -> Values | None:
    if inst.member in ANTHROPIC_METHODS:
        return model_call(ctx, f"anthropic.{inst.member}", "anthropic")
    return None


INST[OPENAI] = _openai_method
INST[ANTHROPIC] = _anthropic_method


def _openai_module_handler(method: str) -> ExtHandler:
    return lambda ctx: model_call(ctx, f"openai.{method}", "openai")


for _method in OPENAI_METHODS:
    EXT[f"openai.{_method}"] = _openai_module_handler(_method)


@register(EXT, "boto3.client", "boto3.session.Session.client", "boto3.Session.client")
def _boto3_client(ctx: CallCtx) -> Values:
    services = ctx.strings(0, "service_name") or ["?"]
    return frozenset({Inst(f"boto3.client:{service}", ctx.site) for service in services})


@register(EXT, "boto3.Session", "boto3.session.Session")
def _boto3_session(ctx: CallCtx) -> Values:
    return frozenset({ctx.new("boto3.session")})


def _boto3_session_method(inst: Inst, ctx: CallCtx) -> Values | None:
    if method(inst) == "client":
        return _boto3_client(ctx)
    return None


INST["boto3.session"] = _boto3_session_method


def boto3_client_method(inst: Inst, ctx: CallCtx) -> Values | None:
    from agent_capability_scanner.core.catalog.sinks import boto3_method

    service = inst.kind.split(":", 1)[1]
    name = method(inst)
    if service in ("bedrock-runtime", "?") and name in BEDROCK_METHODS:
        return model_call(ctx, f"bedrock.{name}", "bedrock")
    return boto3_method(service, name, ctx)


# LangChain ------------------------------------------------------------------------------


def is_chat_class(path: str) -> bool:
    if path in CHAT_FACTORIES:
        return True
    name = path.rsplit(".", 1)[-1]
    return path.split(".")[0] in CHAT_PACKAGES and name.startswith(("Chat", "AzureChat"))


def _chat_model(ctx: CallCtx) -> Values:
    return frozenset({ctx.new(CHAT)})


def bind_tools(ctx: CallCtx, previous: Values) -> Values:
    made = ctx.new(CHAT)
    ctx.interp.heap_add(made.site, "tools", previous | ctx.interp.heap.iterate(ctx.arg(0, "tools")))
    return frozenset({made})


def _chat_method(inst: Inst, ctx: CallCtx) -> Values | None:
    name = method(inst) if inst.member else "invoke"
    tools = ctx.interp.heap.get(inst.site, "tools")
    if name == "bind_tools":
        return bind_tools(ctx, tools)
    if name in ("with_structured_output", "with_retry", "with_config", "bind", "with_fallbacks"):
        return frozenset({Inst(CHAT, inst.site)})
    if name in INVOKE:
        found = ctx.interp.model_call(
            ctx.frame,
            ctx.site,
            f"langchain.chat_model.{name}",
            "langchain",
            ctx.args.all() | ctx.deep(frozenset({Inst(CHAT, inst.site)})),
            tools,
        )
        return frozenset({found})
    return None


INST[CHAT] = _chat_method


def chain(interp: object, site: Site, values: Values) -> Values:
    """`prompt | model`: the result is a model that also carries the prompt's data."""
    from agent_capability_scanner.core.interpreter import Interpreter

    assert isinstance(interp, Interpreter)  # noqa: S101 - typed loosely to avoid a cycle
    models = [a for a in values if isinstance(a, Inst) and a.kind == CHAT]
    if not models:
        return EMPTY
    made = Inst(CHAT, tagged(site, "chain"))
    for model in models:
        interp.heap_add(made.site, "tools", interp.heap.get(model.site, "tools"))
    interp.heap_add(made.site, "~", interp.deep(values))
    return frozenset({made})


def make_tool(ctx: CallCtx, target: Values, names: list[str], framework: str) -> Values:
    found: set[Atom] = set()
    for atom in target:
        if not isinstance(atom, Func):
            continue
        info = ctx.interp.project.functions.get(atom.qual)
        site = info.site if info else ctx.site
        tool = Inst(TOOL_FN, site)
        ctx.interp.heap_add(site, "impl", frozenset({atom}))
        labels = names or [info.name if info else atom.qual]
        ctx.interp.heap_add(site, "name", frozenset(Str(n) for n in labels))
        ctx.interp.heap_add(site, "framework", frozenset({Str(framework)}))
        found.add(tool)
    return frozenset(found)


def _tool_call(framework: str) -> ExtHandler:
    def handler(ctx: CallCtx) -> Values:
        first = ctx.arg(0, "name_or_callable")
        if any(isinstance(a, Func) for a in first):
            return make_tool(ctx, first, ctx.strings(-1, "name"), framework)
        made = ctx.new(TOOL_DECORATOR)
        names = strings(first) + ctx.strings(-1, "name")
        ctx.interp.heap_add(made.site, "name", frozenset(Str(n) for n in names))
        ctx.interp.heap_add(made.site, "framework", frozenset({Str(framework)}))
        return frozenset({made})

    return handler


for _path in LC_TOOL_DECORATORS:
    EXT[_path] = _tool_call("langchain")
for _path in ANTHROPIC_TOOL_DECORATORS:
    EXT[_path] = _tool_call("anthropic")


@register(
    EXT,
    "langchain_core.tools.StructuredTool.from_function",
    "langchain_core.tools.Tool.from_function",
    "langchain.tools.StructuredTool.from_function",
    "langchain.tools.Tool.from_function",
)
def _from_function(ctx: CallCtx) -> Values:
    impl = ctx.arg(0, "func") | ctx.args.kw.get("coroutine", EMPTY)
    return make_tool(ctx, impl, ctx.strings(1, "name"), "langchain")


@register(EXT, "langchain_core.tools.Tool", "langchain.tools.Tool", "langchain.agents.Tool")
def _tool_class(ctx: CallCtx) -> Values:
    impl = ctx.arg(1, "func") | ctx.args.kw.get("coroutine", EMPTY)
    return make_tool(ctx, impl, ctx.strings(0, "name"), "langchain")


def _tool_method(inst: Inst, ctx: CallCtx) -> Values | None:
    from agent_capability_scanner.core.interpreter import Args

    if inst.member and method(inst) not in ("invoke", "ainvoke", "run", "arun"):
        return None
    impls = ctx.interp.heap.get(inst.site, "impl")
    args = Args(kwstar=ctx.arg(0, "input"))
    return ctx.interp.call(ctx.frame, impls, args, None, ctx.site)


INST[TOOL_FN] = _tool_method

# LangGraph ------------------------------------------------------------------------------


@register(
    EXT,
    "langgraph.graph.StateGraph",
    "langgraph.graph.state.StateGraph",
    "langgraph.graph.MessageGraph",
    "langgraph.graph.message.MessageGraph",
)
def _state_graph(ctx: CallCtx) -> Values:
    return frozenset({ctx.new(GRAPH)})


def state_of(inst: Inst) -> DictV:
    return DictV(tagged(inst.site, "state"))


def run_node(ctx: CallCtx, graph: Inst, node: Values) -> None:
    from agent_capability_scanner.core.interpreter import Args

    state = state_of(graph)
    made = ctx.interp.call(ctx.frame, node, Args((frozenset({state}),)), None, ctx.site)
    merge_state(ctx, state, made)


def merge_state(ctx: CallCtx, state: DictV, values: Values) -> None:
    for atom in values:
        if isinstance(atom, DictV):
            merge_dicts(ctx.interp, state.site, frozenset({atom}))
        elif isinstance(atom, Inst) and atom.kind == COMMAND:
            merge_state(ctx, state, ctx.interp.heap.get(atom.site, "kw:update"))
        elif isinstance(atom, Taint):
            ctx.interp.heap_add(state.site, ANY_KEY, frozenset({atom}))


def _graph_method(inst: Inst, ctx: CallCtx) -> Values | None:
    name = method(inst)
    if name == "add_node":
        node = ctx.arg(1, "action") if len(ctx.args.pos) > 1 else ctx.arg(0, "node")
        run_node(ctx, inst, node | ctx.args.kw.get("action", EMPTY))
        return frozenset({Inst(GRAPH, inst.site)})
    if name == "add_sequence":
        run_node(ctx, inst, ctx.interp.heap.iterate(ctx.arg(0, "nodes")))
        return frozenset({Inst(GRAPH, inst.site)})
    if name == "add_conditional_edges":
        run_node(ctx, inst, ctx.arg(1, "path"))
        return frozenset({Inst(GRAPH, inst.site)})
    if name == "compile":
        return frozenset({Inst(COMPILED, inst.site)})
    return frozenset({Inst(GRAPH, inst.site)})


def _compiled_method(inst: Inst, ctx: CallCtx) -> Values | None:
    name = method(inst) if inst.member else "invoke"
    state = state_of(inst)
    if name in INVOKE:
        merge_state(ctx, state, frozenset(a for a in ctx.arg(0, "input") if isinstance(a, DictV)))
    return frozenset({state})


@register(EXT, "langgraph.types.Command")
def _command(ctx: CallCtx) -> Values:
    made = ctx.new(COMMAND, ctx.everything())
    ctx.interp.heap_add(made.site, "kw:update", ctx.args.kw.get("update", EMPTY))
    return frozenset({made})


@register(EXT, "langgraph.prebuilt.ToolNode", "langgraph.prebuilt.tool_node.ToolNode")
def _tool_node(ctx: CallCtx) -> Values:
    made = ctx.new(TOOL_NODE)
    ctx.interp.heap_add(made.site, "tools", ctx.interp.heap.iterate(ctx.arg(0, "tools")))
    return frozenset({made})


def _agent(api: str, provider: str) -> ExtHandler:
    def handler(ctx: CallCtx) -> Values:
        tools = ctx.interp.heap.iterate(ctx.arg(1, "tools"))
        prompt = EMPTY
        for name in ("prompt", "system_prompt", "state_modifier", "messages_modifier"):
            prompt |= ctx.args.kw.get(name, EMPTY)
        ctx.interp.model_call(ctx.frame, ctx.site, api, provider, prompt, tools)
        return frozenset({Inst(AGENT, ctx.site)})

    return handler


for _path in (
    "langgraph.prebuilt.create_react_agent",
    "langgraph.prebuilt.chat_agent_executor.create_react_agent",
):
    EXT[_path] = _agent("langgraph.create_react_agent", "langgraph")
for _path in ("langchain.agents.create_agent", "langchain.agents.factory.create_agent"):
    EXT[_path] = _agent("langchain.create_agent", "langchain")


def _agent_method(inst: Inst, ctx: CallCtx) -> Values | None:
    name = method(inst) if inst.member else "invoke"
    if name not in INVOKE:
        return None
    node_id = inst.site.node_id("context")
    context = ctx.interp.record.contexts.get(node_id)
    if context is not None:
        context.inputs.update(ctx.args.all())
    return frozenset({Taint("model", node_id)})


INST[GRAPH] = _graph_method
INST[COMPILED] = _compiled_method
INST[AGENT] = _agent_method

# MCP servers ----------------------------------------------------------------------------


@register(EXT, *SERVERS)
def _server(ctx: CallCtx) -> Values:
    ctx.interp.context(ctx.frame, ctx.site, "mcp.server", "mcp")
    return frozenset({ctx.new(SERVER)})


@register(EXT, *LOW_LEVEL_SERVERS)
def _low_level(ctx: CallCtx) -> Values:
    ctx.not_checked("a low-level MCP Server: its tools are not analyzed")
    return frozenset({ctx.new("mcp.lowlevel")})


def _server_method(inst: Inst, ctx: CallCtx) -> Values | None:
    name = method(inst)
    if name in ("tool", "resource", "prompt"):
        first = ctx.arg(0, "fn")
        if name == "tool" and any(isinstance(a, Func) for a in first):
            return register_mcp(ctx, inst.site, name, ctx.strings(1, "name"), first)
        made = ctx.new(MCP_DECORATOR)
        names = ctx.strings(-1, "name") + (strings(first) if name == "tool" else [])
        ctx.interp.heap_add(made.site, "server", frozenset({Inst(SERVER, inst.site)}))
        ctx.interp.heap_add(made.site, "kind", frozenset({Str(name)}))
        ctx.interp.heap_add(made.site, "name", frozenset(Str(n) for n in names))
        return frozenset({made})
    if name == "add_tool":
        return register_mcp(ctx, inst.site, "tool", ctx.strings(1, "name"), ctx.arg(0, "fn"))
    return EMPTY


INST[SERVER] = _server_method


def register_mcp(ctx: CallCtx, server: Site, kind: str, names: list[str], target: Values) -> Values:
    ctx_id = server.node_id("context")
    context = ctx.interp.record.contexts.get(ctx_id)
    for atom in target:
        if not isinstance(atom, Func):
            continue
        info = ctx.interp.project.functions.get(atom.qual)
        if info is None:
            continue
        if kind == "tool":
            for name in names or [info.name]:
                ctx.interp.register(info.site, name, "mcp", atom, ctx_id)
        else:
            ctx.interp.seed(ctx_id, atom, tag="mcp-input")
            if context is not None:
                context.input_functions.add(atom.qual)
    return target


# Web routes -----------------------------------------------------------------------------


@register(EXT, *WEB_APPS)
def _web_app(ctx: CallCtx) -> Values:
    return frozenset({ctx.new(WEB_APP)})


def _web_method(inst: Inst, ctx: CallCtx) -> Values | None:
    if method(inst) in ROUTE_METHODS:
        return frozenset({ctx.new(WEB_ROUTE)})
    return None


INST[WEB_APP] = _web_method


def route(ctx: CallCtx, target: Values) -> Values:
    """The parameters of a web route come from whoever sends the request."""
    for atom in target:
        info = ctx.interp.project.functions.get(atom.qual) if isinstance(atom, Func) else None
        if isinstance(atom, Func) and info is not None and info.params():
            taint = ctx.interp.source(ctx.frame, ctx.site, "http-request", "route parameters")
            ctx.interp.record.sources[taint.node].function = info.display
            ctx.interp.seed_with(atom, taint, "route")
    return target
