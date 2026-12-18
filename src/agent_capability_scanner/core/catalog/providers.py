"""Model SDKs and agent frameworks: where a model reads a context and which tools it gets."""

from __future__ import annotations

import ast
from collections.abc import Iterable

from agent_capability_scanner.core.catalog.base import (
    CallCtx,
    ExtHandler,
    InstHandler,
    merge_dicts,
    method,
    register,
    tagged,
)
from agent_capability_scanner.core.catalog.people import MCP_CONTEXT
from agent_capability_scanner.core.record import GraphBranch, GraphFlow, GraphNode
from agent_capability_scanner.core.values import (
    ANY_KEY,
    ELEMENTS,
    EMPTY,
    KEYS,
    Atom,
    DictV,
    Ext,
    Func,
    Inst,
    ListV,
    Site,
    Str,
    Taint,
    Values,
    strings,
    unmarked,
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
SEND = "langgraph.types.Send"
SERVER = "mcp.server"
MCP_DECORATOR = "mcp.decorator"
APPROVALS = "langchain.agents.middleware.approvals"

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
# Both SDKs offer every method also as `messages.with_raw_response.create`, which returns the raw
# response (`.parse()` gives the message) and as `with_streaming_response`: the same model call.
WRAPPERS = ("with_raw_response", "with_streaming_response")


def wrapped(methods: Iterable[str]) -> set[str]:
    """`messages.create` with a wrapper before the last name, or before the whole path.

    `client.messages.with_raw_response.create` and `client.with_raw_response.messages.create` are
    both the SDKs' own forms, and either can be held in a name on the way.
    """
    found = set()
    for name in methods:
        head, _, last = name.rpartition(".")
        found |= {f"{head}.{wrapper}.{last}" for wrapper in WRAPPERS}
        found |= {f"{wrapper}.{name}" for wrapper in WRAPPERS}
    return found


def unwrapped(member: str) -> str:
    return ".".join(part for part in member.split(".") if part not in WRAPPERS)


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


# `client.with_options(timeout=5)` and `client.copy(...)` give a client of the same SDK.
DERIVED = ("with_options", "copy")


def _openai_method(inst: Inst, ctx: CallCtx) -> Values | None:
    if inst.member in DERIVED:
        return frozenset({ctx.new(OPENAI)})
    member = unwrapped(inst.member)
    if member in OPENAI_METHODS:
        return model_call(ctx, f"openai.{member}", "openai")
    return None


def _anthropic_method(inst: Inst, ctx: CallCtx) -> Values | None:
    if inst.member in DERIVED:
        return frozenset({ctx.new(ANTHROPIC)})
    member = unwrapped(inst.member)
    if member in ANTHROPIC_METHODS:
        return model_call(ctx, f"anthropic.{member}", "anthropic")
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
    from agent_capability_scanner.core.catalog.sinks import boto3_resource

    if method(inst) == "client":
        return _boto3_client(ctx)
    return boto3_resource(ctx) if method(inst) == "resource" else None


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
    # A node of tools runs when the graph gets there. `routes.py` follows that.
    node = frozenset(a for a in node if not (isinstance(a, Inst) and a.kind == TOOL_NODE))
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


def flow_of(ctx: CallCtx, inst: Inst) -> GraphFlow:
    return ctx.interp.record.graphs.setdefault(inst.site, GraphFlow())


ENDS = {"START": "__start__", "END": "__end__"}
TOOLS_CONDITIONS = (
    "langgraph.prebuilt.tools_condition",
    "langgraph.prebuilt.tool_node.tools_condition",
)


def node_label(atom: Atom) -> str | None:
    if isinstance(atom, Str):
        return atom.value
    if isinstance(atom, Ext):
        return ENDS.get(atom.path.rsplit(".", 1)[-1])
    return None


def node_names(ctx: CallCtx, flow: GraphFlow, values: Values) -> list[str]:
    """The graph nodes a value names. What cannot be read is kept in `flow.unread`."""
    found: set[str] = set()
    todo = list(unmarked(values))
    while todo:
        atom = todo.pop()
        label = node_label(atom)
        if label is not None:
            found.add(label)
        elif isinstance(atom, ListV):
            todo += ctx.interp.heap.get(atom.site, ELEMENTS)
        elif isinstance(atom, Func):
            info = ctx.interp.project.functions.get(atom.qual)
            found.add(info.name if info else atom.qual)
        else:
            flow.unread.add(ctx.site)
    return sorted(found)


def _add_node(ctx: CallCtx, inst: Inst) -> None:
    flow = flow_of(ctx, inst)
    action = ctx.arg(1, "action")
    node = action or ctx.arg(0, "node")
    for name in node_names(ctx, flow, ctx.arg(0, "node")):
        held = flow.nodes.setdefault(name, GraphNode(name, ctx.site))
        held.values.update(node)
    run_node(ctx, inst, node)


def _add_branch(ctx: CallCtx, inst: Inst, starts: list[str], path: Values, at: int) -> None:
    flow = flow_of(ctx, inst)
    for start in starts:
        branch = flow.branches.setdefault((start, ctx.site), GraphBranch(ctx.site))
        branch.path.update(path)
        for atom in ctx.arg(at, "path_map"):
            if branch.mapping is None:
                branch.mapping = {}
            if isinstance(atom, DictV):
                for entry, values in ctx.interp.heap.entries(atom.site).items():
                    targets = node_names(ctx, flow, frozenset(values)) if entry != KEYS else []
                    for target in targets:
                        ctx.interp.keep_last(branch.mapping, entry.removeprefix("k:"), target)
            else:
                for name in node_names(ctx, flow, frozenset({atom})):
                    ctx.interp.keep_last(branch.mapping, name, name)
    run_node(ctx, inst, path)


def _paused(ctx: CallCtx, flow: GraphFlow, name: str) -> list[str]:
    """The nodes named in `interrupt_before` or `interrupt_after`."""
    return node_names(ctx, flow, ctx.args.kw[name]) if name in ctx.args.kw else []


def _graph_method(inst: Inst, ctx: CallCtx) -> Values | None:
    name = method(inst)
    flow = flow_of(ctx, inst)
    if name == "add_node":
        _add_node(ctx, inst)
    elif name == "add_edge":
        for start in node_names(ctx, flow, ctx.arg(0, "start_key")):
            for end in node_names(ctx, flow, ctx.arg(1, "end_key")):
                flow.edges.add((start, end))
    elif name == "add_sequence":
        flow.unread.add(ctx.site)
        run_node(ctx, inst, ctx.interp.heap.iterate(ctx.arg(0, "nodes")))
    elif name == "add_conditional_edges":
        starts = node_names(ctx, flow, ctx.arg(0, "source"))
        _add_branch(ctx, inst, starts, ctx.arg(1, "path"), 2)
    elif name == "set_conditional_entry_point":
        _add_branch(ctx, inst, ["__start__"], ctx.arg(0, "path"), 1)
    elif name == "set_entry_point":
        flow.edges |= {("__start__", n) for n in node_names(ctx, flow, ctx.arg(0, "key"))}
    elif name == "compile":
        for node in _paused(ctx, flow, "interrupt_before"):
            ctx.interp.keep_last(flow.paused_before, node, ctx.site)
        for node in _paused(ctx, flow, "interrupt_after"):
            ctx.interp.keep_last(flow.paused_after, node, ctx.site)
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
    ctx.interp.heap_add(made.site, "kw:goto", ctx.args.kw.get("goto", EMPTY))
    return frozenset({made})


@register(EXT, "langgraph.types.Send", "langgraph.constants.Send")
def _send(ctx: CallCtx) -> Values:
    made = ctx.new(SEND, ctx.everything())
    ctx.interp.heap_add(made.site, "node", ctx.arg(0, "node"))
    return frozenset({made})


@register(EXT, "langgraph.prebuilt.ToolNode", "langgraph.prebuilt.tool_node.ToolNode")
def _tool_node(ctx: CallCtx) -> Values:
    made = ctx.new(TOOL_NODE)
    ctx.interp.heap_add(made.site, "tools", ctx.interp.heap.iterate(ctx.arg(0, "tools")))
    if {"wrap_tool_call", "awrap_tool_call"} & set(ctx.args.kw):
        ctx.interp.hook(made.site.node_id("context"), ctx.site)
    return frozenset({made})


def _tool_node_method(inst: Inst, ctx: CallCtx) -> Values | None:
    """`ToolNode(tools).invoke(state)` called by hand: it runs what the model asked for."""
    from agent_capability_scanner.core.interpreter import Args

    if inst.member and method(inst) not in INVOKE:
        return None
    asked = frozenset(a for a in ctx.everything() if isinstance(a, Taint) and a.kind == "model")
    found: set[Atom] = set()
    for tool in ctx.interp.heap.get(inst.site, "tools"):
        if isinstance(tool, Inst) and tool.kind == TOOL_FN:
            impls = ctx.interp.heap.get(tool.site, "impl")
        else:
            impls = frozenset({tool}) if isinstance(tool, Func) else EMPTY
        found |= ctx.interp.call(ctx.frame, impls, Args(kwstar=asked), None, ctx.site)
    return ctx.deep(frozenset(found))


def _agent(api: str, provider: str) -> ExtHandler:
    def handler(ctx: CallCtx) -> Values:
        tools = ctx.interp.heap.iterate(ctx.arg(1, "tools"))
        prompt = EMPTY
        for name in ("prompt", "system_prompt", "state_modifier", "messages_modifier"):
            prompt |= ctx.args.kw.get(name, EMPTY)
        made = ctx.interp.model_call(ctx.frame, ctx.site, api, provider, prompt, tools)
        _agent_checks(ctx, made.node)
        return frozenset({Inst(AGENT, ctx.site)})

    return handler


for _path in (
    "langgraph.prebuilt.create_react_agent",
    "langgraph.prebuilt.chat_agent_executor.create_react_agent",
):
    EXT[_path] = _agent("langgraph.create_react_agent", "langgraph")
for _path in ("langchain.agents.create_agent", "langchain.agents.factory.create_agent"):
    EXT[_path] = _agent("langchain.create_agent", "langchain")


def _agent_checks(ctx: CallCtx, agent: str) -> None:
    """What the agent is told to do between a model's answer and its tools."""
    record = ctx.interp.record
    flow = GraphFlow()
    before = _paused(ctx, flow, "interrupt_before")
    after = _paused(ctx, flow, "interrupt_after")
    if {"tools", "*"} & set(before) or {"agent", "*"} & set(after):
        ctx.interp.keep_last(record.paused_agents, agent, ctx.site)
    if flow.unread or "post_model_hook" in ctx.args.kw:
        ctx.interp.hook(agent, ctx.site)
    for atom in ctx.arg(1, "tools"):
        # `create_react_agent(model, ToolNode(tools, wrap_tool_call=...))`
        if isinstance(atom, Inst) and ctx.interp.hooked(atom.site.node_id("context")):
            ctx.interp.hook(agent, atom.site)
    for atom in ctx.interp.heap.iterate(ctx.args.kw.get("middleware", EMPTY)):
        if isinstance(atom, Inst) and atom.kind == APPROVALS:
            approved = record.approved_tools.setdefault(agent, {})
            for name, site in _approvals(ctx, atom).items():
                ctx.interp.keep_last(approved, name, site)
        elif not isinstance(atom, Inst) or not atom.kind.startswith("langchain.agents.middleware"):
            ctx.interp.hook(agent, ctx.site)


def _approvals(ctx: CallCtx, atom: Inst) -> dict[str, Site]:
    """`HumanInTheLoopMiddleware(interrupt_on={"send_email": True})`"""
    found: dict[str, Site] = {}
    for table in ctx.interp.heap.get(atom.site, "interrupt_on"):
        if isinstance(table, DictV):
            off = ctx.interp.heap.get(atom.site, "off")
            names = strings(ctx.interp.heap.get(table.site, KEYS))
            found |= {name: atom.site for name in names if Str(name) not in off}
    return found


@register(
    EXT,
    "langchain.agents.middleware.HumanInTheLoopMiddleware",
    "langchain.agents.middleware.human_in_the_loop.HumanInTheLoopMiddleware",
)
def _approval_middleware(ctx: CallCtx) -> Values:
    made = ctx.new(APPROVALS)
    ctx.interp.heap_add(made.site, "interrupt_on", ctx.arg(0, "interrupt_on"))
    node = ctx.node
    tables = (
        [*node.args[:1], *[k.value for k in node.keywords if k.arg == "interrupt_on"]]
        if (node)
        else []
    )
    for table in tables:
        if isinstance(table, ast.Dict):
            # `{"read_mail": False}` turns the approval off for that tool.
            off = {
                Str(str(key.value))
                for key, value in zip(table.keys, table.values, strict=True)
                if isinstance(key, ast.Constant)
                and isinstance(value, ast.Constant)
                and value.value is False
            }
            ctx.interp.heap_add(made.site, "off", frozenset(off))
    return frozenset({made})


def _agent_method(inst: Inst, ctx: CallCtx) -> Values | None:
    name = method(inst) if inst.member else "invoke"
    if name not in INVOKE:
        return None
    node_id = inst.site.node_id("context")
    context = ctx.interp.known_context(node_id)
    if context is not None:
        context.inputs.update(ctx.args.all())
    return frozenset({Taint("model", node_id)})


INST[GRAPH] = _graph_method
INST[COMPILED] = _compiled_method
INST[AGENT] = _agent_method
INST[TOOL_NODE] = _tool_node_method

OLD_AGENTS = (
    "AgentExecutor",
    "initialize_agent",
    "create_tool_calling_agent",
    "create_openai_tools_agent",
    "create_openai_functions_agent",
    "create_structured_chat_agent",
    "create_json_chat_agent",
    "create_xml_agent",
    "create_react_agent",
)


def _old_agent(ctx: CallCtx) -> Values:
    ctx.not_checked("an agent built with the older LangChain agent API is not analyzed")
    return EMPTY


for _name in OLD_AGENTS:
    for _package in ("langchain.agents", "langchain_classic.agents"):
        EXT[f"{_package}.{_name}"] = _old_agent

# MCP servers ----------------------------------------------------------------------------


@register(EXT, *SERVERS)
def _server(ctx: CallCtx) -> Values:
    context = ctx.interp.context(ctx.frame, ctx.site, "mcp.server", "mcp")
    # Text the server gives its clients about how to use it.
    context.inputs.update(ctx.args.kw.get("instructions", EMPTY))
    server = ctx.new(SERVER)
    _start(ctx, server, ctx.args.kw.get("lifespan", EMPTY))
    return frozenset({server})


def _start(ctx: CallCtx, server: Inst, lifespan: Values) -> None:
    """`lifespan=`: the server enters it once. Its tools get what it yields from their context."""
    from agent_capability_scanner.core.interpreter import Args

    if lifespan:
        place = tagged(ctx.site, "lifespan")
        made = ctx.interp.call(ctx.frame, lifespan, Args((frozenset({server}),)), None, place)
        ctx.interp.start_server(server.site, ctx.interp.enter(ctx.frame, made))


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
    if name == "get_context":
        _belongs_to(ctx, ctx.site, inst.site)
        return frozenset({ctx.new(MCP_CONTEXT)})
    return EMPTY


INST[SERVER] = _server_method


def _belongs_to(ctx: CallCtx, context: Site, server: Site) -> None:
    interp = ctx.interp
    interp.watch.grow(interp.context_servers, context, frozenset({Inst(SERVER, server)}))


def register_mcp(ctx: CallCtx, server: Site, kind: str, names: list[str], target: Values) -> Values:
    ctx_id = server.node_id("context")
    context = ctx.interp.known_context(ctx_id)
    for atom in target:
        if not isinstance(atom, Func):
            continue
        info = ctx.interp.project.functions.get(atom.qual)
        if info is None:
            continue
        for param in info.params():
            # Where `annotate_parameters` puts the context object of `ctx: Context`.
            place = Site(info.file, param.lineno, param.col_offset, "annotation")
            _belongs_to(ctx, place, server)
        if kind == "tool":
            for name in names or [info.name]:
                ctx.interp.register(info.site, name, "mcp", atom, ctx_id)
        else:
            ctx.interp.seed(ctx_id, atom, tag="mcp-input")
            if context is not None:
                context.input_functions.add(atom.qual)
    return target
