"""The APIs the analyzer knows: which calls are model calls, sources, effects or tool setups.

The tables are in `builtins`, `sinks` and `providers`. This module only chooses a handler.
A call no handler claims is still followed as data in, data out.
"""

from __future__ import annotations

import sys
from collections.abc import Iterable

from agent_capability_scanner.core.catalog import builtins as _builtins
from agent_capability_scanner.core.catalog import (
    orm,
    people,
    private,
    providers,
    requests,
    runners,
    sinks,
    tables,
)
from agent_capability_scanner.core.catalog.base import (
    CallCtx,
    dict_lookup,
    merge_dicts,
    method,
    put_entry,
    starts,
)
from agent_capability_scanner.core.catalog.orm import (
    base_class,
    cell,
    class_column,
    class_query,
    is_cells,
    is_row,
    row_attribute,
    set_on_row,
)
from agent_capability_scanner.core.catalog.people import MCP_CONTEXT
from agent_capability_scanner.core.catalog.private import (
    ext_item,
    fill_settings,
    keeps_text,
    settings_field,
    take_out,
)
from agent_capability_scanner.core.catalog.providers import chain
from agent_capability_scanner.core.catalog.requests import WHOLE_RECORD, cloud_function
from agent_capability_scanner.core.catalog.sinks import FILE_READ, PATH
from agent_capability_scanner.core.catalog.sql import ONE_ROW, ONE_VALUE, UNPLACED, waiting
from agent_capability_scanner.core.mapped import BASES, SHOWN
from agent_capability_scanner.core.values import CONTENTS, Atom, Ext, Inst, Site, Values, strings

__all__ = [
    "CONTENTS",
    "MCP_CONTEXT",
    "ONE_ROW",
    "ONE_VALUE",
    "PATH",
    "STAND_INS",
    "UNPLACED",
    "WHOLE_RECORD",
    "CallCtx",
    "annotation_instance",
    "base_class",
    "call_ext",
    "call_inst",
    "call_method",
    "cell",
    "chain",
    "class_column",
    "class_query",
    "cloud_function",
    "decorate",
    "dict_lookup",
    "ext_attribute",
    "ext_item",
    "fallback_method",
    "fill_settings",
    "inst_attribute",
    "is_cells",
    "is_class_method",
    "is_described",
    "is_model_method",
    "is_row",
    "is_tool_decorator",
    "keeps_text",
    "merge_dicts",
    "put_entry",
    "row_attribute",
    "set_on_row",
    "settings_field",
    "take_out",
    "unsupported",
    "waiting",
]

_TABLES = (_builtins, sinks, providers, private, people, runners, tables, requests, orm)
EXT = {path: handler for table in _TABLES for path, handler in table.EXT.items()}
INST = {kind: handler for table in _TABLES for kind, handler in table.INST.items()}
call_method = _builtins.call_method
is_class_method = _builtins.is_class_method
is_model_method = _builtins.is_model_method

DESCRIBED = (
    {
        "builtins",
        "openai",
        "anthropic",
        "boto3",
        "botocore",
        "httpx",
        "requests",
        "aiohttp",
        "langchain",
        "langchain_core",
        "langgraph",
        "mcp",
        "fastmcp",
        "slack_sdk",
        "slack",
        "twilio",
        "chromadb",
        "pydantic",
        "typing_extensions",
        "fastapi",
        "flask",
        "starlette",
        "typer",
        "click",
        "yaml",
        "dotenv",
        "anyio",
        "decouple",
        "keyring",
        "structlog",
        "loguru",
        "rich",
        "questionary",
        "streamlit",
        "jinja2",
        "werkzeug",
        "aiosmtplib",
        "pandas",
        "pydantic_settings",
    }
    | providers.CHAT_PACKAGES
    | set(sys.stdlib_module_names)
)

UNSUPPORTED = {
    "crewai": "CrewAI",
    "autogen": "AutoGen",
    "autogen_agentchat": "AutoGen",
    "autogen_core": "AutoGen",
    "llama_index": "LlamaIndex",
    "pydantic_ai": "Pydantic AI",
    "smolagents": "smolagents",
    "semantic_kernel": "Semantic Kernel",
    "agents": "the OpenAI Agents SDK",
    "haystack": "Haystack",
    "dspy": "DSPy",
    "google.adk": "the Google Agent Development Kit",
    "strands": "Strands Agents",
    "agno": "Agno",
    # Model SDKs this version does not describe: their calls would otherwise go unseen.
    "google.genai": "the Google Gen AI SDK",
    "google.generativeai": "the Google Generative AI SDK",
    "vertexai": "the Vertex AI SDK",
    "mistralai": "the Mistral SDK",
    "cohere": "the Cohere SDK",
    "ollama": "the Ollama client",
    "litellm": "LiteLLM",
    "groq": "the Groq SDK",
    "together": "the Together SDK",
}

# Outside decorators that make a function a tool, as (package, last name): `from crewai import
# tool` and `from crewai.tools import tool` are both `("crewai", "tool")`. Each was checked against
# the library's documentation on 2026-12-18. Comparing the first and the last part keeps a name that
# was shortened for a very large project.
TOOL_DECORATORS = frozenset(
    {
        ("langchain_core", "tool"),
        ("langchain", "tool"),
        ("anthropic", "beta_tool"),
        ("anthropic", "beta_async_tool"),
        ("agents", "function_tool"),
        ("agents", "tool"),
        ("crewai", "tool"),
        ("smolagents", "tool"),
        ("strands", "tool"),
        ("semantic_kernel", "kernel_function"),
        ("claude_agent_sdk", "tool"),
    }
)

MODEL_SUFFIXES = (
    ".chat.completions.create",
    ".responses.create",
    ".messages.create",
    ".messages.stream",
    ".converse",
    ".converse_stream",
    ".invoke_model",
    ".generate_content",
    ".chat.complete",
)
BASE_CHAT = {
    "langchain_core.language_models.BaseChatModel",
    "langchain_core.language_models.chat_models.BaseChatModel",
    "langchain.chat_models.base.BaseChatModel",
}
# Classes outside the project that a parameter annotation can name.
ANNOTATED = {
    "sqlite3.Connection": sinks.DB,
    "sqlite3.Cursor": sinks.DB,
    "httpx.Client": sinks.HTTP,
    "httpx.AsyncClient": sinks.HTTP,
    "requests.Session": sinks.HTTP,
    "smtplib.SMTP": "smtp",
    "mcp.ClientSession": "mcp.client",
    "logging.Logger": private.LOGGER,
} | dict.fromkeys(runners.BACKGROUND_TASKS, runners.BACKGROUND)
ANNOTATED |= orm.ANNOTATED


# Packages the scanner knows a name in, whether or not it describes all they do. A file or a
# folder of the project with one of these names may not be what runs.
STAND_INS = DESCRIBED | {
    name.partition(".")[0]
    for name in (*EXT, *ANNOTATED, *BASE_CHAT, *providers.CHAT_FACTORIES, *orm.FUNCTIONS)
}


def _all_starts(names: Iterable[str]) -> frozenset[str]:
    return frozenset(start for name in names for start in starts(name))


# Every name that `core` compares with a name in the code, and the steps on the way there.
STARTS = _all_starts(
    [
        *EXT,
        *BASE_CHAT,
        *ANNOTATED,
        *providers.CHAT_FACTORIES,
        *providers.TOOLS_CONDITIONS,
        "os.environ",
        "streamlit.secrets",
        "flask.globals.request",
        *BASES,
        *SHOWN,
        *orm.FUNCTIONS,
    ]
)
# The calls on a client that are told apart by all their names.
CHAINS = {
    providers.OPENAI: _all_starts(
        providers.OPENAI_METHODS | providers.wrapped(providers.OPENAI_METHODS)
    ),
    providers.ANTHROPIC: _all_starts(
        providers.ANTHROPIC_METHODS | providers.wrapped(providers.ANTHROPIC_METHODS)
    ),
}


def is_described(package: str) -> bool:
    return package in DESCRIBED


def is_tool_decorator(dotted: str) -> bool:
    """Whether code from outside the project, used as a decorator, makes its function a tool."""
    return (dotted.partition(".")[0], dotted.rpartition(".")[2]) in TOOL_DECORATORS


def unsupported(dotted: str) -> str | None:
    for prefix, name in UNSUPPORTED.items():
        if dotted == prefix or dotted.startswith(prefix + "."):
            return f"uses {name}, which this version does not analyze"
    return None


def call_ext(path: str, ctx: CallCtx) -> Values | None:
    handler = EXT.get(path) or sinks.ext_prefix_handler(path)
    if handler is None and orm.is_function(path):
        handler = orm.function
    if handler is not None:
        return handler(ctx)
    if providers.is_chat_class(path):
        return frozenset({ctx.new(providers.CHAT)})
    return None


def call_inst(inst: Inst, ctx: CallCtx) -> Values | None:
    handler = INST.get(inst.kind)
    if handler is None and inst.kind.startswith("boto3.client:"):
        handler = providers.boto3_client_method
    if handler is None and inst.kind.startswith(sinks.RESOURCE):
        handler = sinks.boto3_resource_method
    if handler is None:
        handler = sinks.inst_prefix_handler(inst.kind)
    if handler is not None:
        handled = handler(inst, ctx)
        if handled is not None:
            return handled
    name = method(inst)
    if name in sinks.RETRIEVAL_METHODS:
        return frozenset({ctx.source("retrieval", f"{inst.kind}.{name}")})
    if name == "as_retriever":
        return frozenset({ctx.new("retriever")})
    if name == "bind_tools":
        return providers.bind_tools(ctx, ctx.interp.heap.get(inst.site, "tools"))
    return None


def ext_attribute(path: str, name: str, ctx: CallCtx) -> Values | None:
    if path == "sys" and name == "argv":
        return frozenset({ctx.source("user-input", "sys.argv")})
    if path == "sys" and name == "stdin":
        return frozenset({ctx.new(FILE_READ, frozenset({ctx.source("user-input", "sys.stdin")}))})
    if path in ("flask.request", "flask.globals.request"):
        data: Values = frozenset({ctx.source("http-request", f"flask.request.{name}")})
        whole = name in WHOLE_RECORD or name == "values"
        return data | ctx.interp.whole(ctx.frame, ctx.site, data) if whole else data
    return None


def may_know(path: str) -> bool:
    """Whether a name of the catalog can start with `path`."""
    return path in STARTS or path.endswith(".document_loaders")


def short_member(inst: Inst, member: str) -> str:
    """A member of this object without the names that no handler asks for.

    Most ask for the last name only, or whether there is more than one.
    """
    if "." not in member or inst.kind == "twilio" or inst.kind.startswith(sinks.RESOURCE):
        return member
    if member in CHAINS.get(inst.kind, ()):
        return member
    return f".{member.rsplit('.', 1)[-1]}"


def inst_attribute(inst: Inst, name: str) -> Values | None:
    if inst.kind == PATH and name in ("parent", "parents"):
        return frozenset({Inst(PATH, inst.site)})
    return None


def decorate(atom: Ext | Inst, target: Values, ctx: CallCtx) -> Values | None:
    """Apply a decorator from outside the project to a project function."""
    if isinstance(atom, Ext):
        if atom.path in providers.LC_TOOL_DECORATORS:
            return providers.make_tool(ctx, target, [], "langchain")
        if atom.path in providers.ANTHROPIC_TOOL_DECORATORS:
            return providers.make_tool(ctx, target, [], "anthropic")
        return None
    heap = ctx.interp.heap
    if atom.kind == providers.SERVER and atom.member in ("tool", "resource", "prompt"):
        return providers.register_mcp(ctx, atom.site, atom.member, [], target)
    if atom.kind == providers.MCP_DECORATOR and not atom.member:
        kinds = strings(heap.get(atom.site, "kind")) or ["tool"]
        names = strings(heap.get(atom.site, "name"))
        for server in heap.get(atom.site, "server"):
            if isinstance(server, Inst):
                for kind in kinds:
                    providers.register_mcp(ctx, server.site, kind, names, target)
        return target
    if atom.kind == providers.TOOL_DECORATOR and not atom.member:
        names = strings(heap.get(atom.site, "name"))
        framework = (strings(heap.get(atom.site, "framework")) or ["langchain"])[0]
        return providers.make_tool(ctx, target, names, framework)
    if atom.kind == requests.WEB_ROUTE and not atom.member:
        return requests.route(ctx, target)
    return None


def fallback_method(attr: str, dotted: str, ctx: CallCtx) -> Values | None:
    """A method called on something the analysis could not trace."""
    rows = orm.untraced(attr, ctx)
    if rows is not None:
        return rows
    if attr == "bind_tools":
        return providers.bind_tools(ctx, frozenset())
    logged = private.untraced_log(dotted, ctx)
    if logged is not None:
        return logged
    if dotted.endswith(MODEL_SUFFIXES):
        ctx.not_checked("this looks like a model call, but the client could not be traced")
        return frozenset()
    return sinks.untraced_execute(attr, ctx)


def annotation_instance(path: str, site: Site) -> Atom | None:
    """The object a parameter annotation promises, for parameters nobody passes."""
    if path in providers.OPENAI_CLIENTS:
        return Inst(providers.OPENAI, site)
    if path in providers.ANTHROPIC_CLIENTS:
        return Inst(providers.ANTHROPIC, site)
    if path in BASE_CHAT or providers.is_chat_class(path):
        return Inst(providers.CHAT, site)
    if path.endswith("BedrockRuntimeClient"):
        return Inst(providers.BEDROCK, site)
    if path.split(".")[0] in ("mcp", "fastmcp") and path.endswith(".Context"):
        return Inst(people.MCP_CONTEXT, site)
    kind = ANNOTATED.get(path)
    return Inst(kind, site) if kind else None
