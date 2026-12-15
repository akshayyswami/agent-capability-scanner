"""A place to run one program: its own folder, environment and modules, and no way out."""

from __future__ import annotations

import asyncio
import contextlib
import importlib
import io
import json
import logging
import os
import runpy
import sys
import tempfile
from collections.abc import Coroutine, Iterator, Mapping
from contextlib import ExitStack, contextmanager
from pathlib import Path
from types import ModuleType
from typing import Any
from unittest import mock

from harness.model import strings
from mcp.client.client import Client
from mcp.shared.exceptions import MCPError

from blind.runs.outside import Aws, Commands, Finished, Post, Web
from blind.runs.provider import Model

# Loaded before any run, also what the SDKs load late. A program that patches or is patched
# should not be the first to load a library, and a run should not add modules to the process.
for library in (
    "anthropic.resources.beta",
    "anyio._backends._asyncio",
    "boto3.dynamodb.table",
    "boto3.dynamodb.transform",
    "boto3.s3.inject",
    "encodings.ascii",
    "httpcore",
    "httpcore2",
    "imaplib",
    "jsonschema",
    "langchain_core.documents.base",
    "langchain_core.messages.block_translators.langchain_v0",
    "langchain_core.output_parsers.string",
    "langchain_core.prompts.chat",
    "langchain_core.retrievers",
    "langchain_core.tracers.context",
    "langchain_core.tracers.run_collector",
    "langchain_core.tracers.stdout",
    "langchain_openai.chat_models",
    "langgraph.checkpoint.memory",
    "langgraph.prebuilt",
    "netrc",
    "openai.lib._chat_completion_resources",
    "openai.lib._parsing._responses",
    "openai.lib._response_resources",
    "openai.lib.streaming.chat",
    "openai.lib.streaming.responses",
    "openai.resources.chat.chat",
    "openai.resources.chat.completions.completions",
    "openai.resources.chat.completions.messages",
    "openai.resources.responses.input_items",
    "openai.resources.responses.input_tokens",
    "openai.resources.responses.responses",
    "pwd",
    "yaml",
):
    importlib.import_module(library)

HERE = Path(__file__).resolve().parent
APPS = HERE.parent / "apps"
STAND_INS = HERE / "standins"

KEYS = {
    "OPENAI_API_KEY": "sk-made-up-openai",
    "ANTHROPIC_API_KEY": "sk-made-up-anthropic",
    "AWS_ACCESS_KEY_ID": "AKIAMADEUP",
    "AWS_SECRET_ACCESS_KEY": "made-up-aws-secret",
}
SETTINGS = {
    "AWS_CONFIG_FILE": os.devnull,
    "AWS_SHARED_CREDENTIALS_FILE": os.devnull,
    "AWS_EC2_METADATA_DISABLED": "true",
    "NO_PROXY": "*",
}


class Stage:
    """One program, everything around it, and what was seen of it."""

    def __init__(self, program: str, model: Model, secrets: Mapping[str, str]) -> None:
        self.app = APPS / program
        self.model = model
        self.web = Web(model)
        self.aws = Aws(model)
        self.post = Post()
        self.commands = Commands()
        self.printed = io.StringIO()
        self.logged: list[str] = []
        self.returned: list[str] = []
        """What the tools of an MCP server returned."""
        self.private: dict[str, list[str]] = {"secret": [*KEYS.values(), *secrets.values()]}
        """Made-up values that should not get into a prompt or a log, by kind."""

    def load(self, module: str) -> Any:
        """Import a module of the program, or a stand-in package."""
        return importlib.import_module(module)

    def script(self, file: str, *args: str, typed: str = "") -> None:
        """Run a file of the program like `python file args`, with `typed` as the keyboard."""
        with (
            mock.patch.object(sys, "argv", [file, *args]),
            mock.patch.object(sys, "stdin", io.StringIO(typed)),
            contextlib.suppress(SystemExit, Finished),
        ):
            runpy.run_path(str(self.app / file), run_name="__main__")

    def tool(self, server: Any, name: str, /, **arguments: object) -> str:
        """Call a tool of an MCP server as the client of the SDK does, and give back the answer."""

        async def call() -> str:
            async with Client(server) as client:
                return (await client.call_tool(name, arguments)).model_dump_json()

        return self._returned(call())

    def resource(self, server: Any, address: str) -> str:
        """Read a resource of an MCP server. An error is text for the model, too."""

        async def read() -> str:
            async with Client(server) as client:
                try:
                    return (await client.read_resource(address)).model_dump_json()
                except MCPError as err:
                    return json.dumps(str(err))

        return self._returned(read())

    def _returned(self, answer: Coroutine[Any, Any, str]) -> str:
        raw = asyncio.run(answer)
        text = "\n".join([raw, *strings(json.loads(raw))])
        self.returned.append(text)
        return text

    def leaked(self) -> frozenset[str]:
        """The leak categories whose values are in what the model read or in the log."""
        places = {"prompt": [*self.model.read, *self.returned], "log": self.logged}
        return frozenset(
            f"{kind}-in-{place}"
            for kind, values in self.private.items()
            for place, texts in places.items()
            if any(value in text for value in values for text in texts)
        )


@contextmanager
def stage(
    program: str,
    model: Model | None = None,
    *,
    env: Mapping[str, str] | None = None,
    secrets: Mapping[str, str] | None = None,
) -> Iterator[Stage]:
    """Set the stage for a program, and leave the process as it was afterwards.

    `secrets` are settings, too, but they count as a leak when they turn up in a prompt or a log.
    """
    set_up = Stage(program, model or Model(), secrets or {})
    names = [path.stem for folder in (set_up.app, STAND_INS) for path in folder.iterdir()]
    paths = [str(set_up.app), str(STAND_INS), *sys.path]
    environment = KEYS | SETTINGS | dict(env or {}) | dict(secrets or {})
    with tempfile.TemporaryDirectory() as folder, ExitStack() as around:
        around.enter_context(contextlib.chdir(folder))
        around.enter_context(mock.patch.dict(os.environ, environment, clear=True))
        around.enter_context(mock.patch.object(sys, "path", paths))
        around.enter_context(mock.patch.object(sys, "dont_write_bytecode", True))
        around.enter_context(_own_modules(names))
        around.enter_context(contextlib.redirect_stdout(set_up.printed))
        around.enter_context(contextlib.redirect_stderr(io.StringIO()))
        around.enter_context(_fresh_logging(set_up.logged))
        for part in (set_up.web, set_up.aws, set_up.post, set_up.commands):
            around.enter_context(part.plugged_in())
        yield set_up


@contextmanager
def _own_modules(names: list[str]) -> Iterator[None]:
    """Let a program load modules with these names, which other programs have, too.

    Modules of libraries stay loaded. Some, such as anyio, break when they are loaded twice.
    """

    def take_out() -> dict[str, ModuleType]:
        found = [name for name in sys.modules if name.partition(".")[0] in names]
        return {name: sys.modules.pop(name) for name in found}

    before = take_out()
    try:
        yield
    finally:
        take_out()
        sys.modules.update(before)


@contextmanager
def _fresh_logging(seen: list[str]) -> Iterator[None]:
    """Logging as in a new process. Every record that passes the levels ends up in `seen`."""
    root, known = logging.getLogger(), logging.Logger.manager.loggerDict
    before = dict(known)
    loggers = [root, *(logger for logger in before.values() if isinstance(logger, logging.Logger))]
    states = [(log, log.level, log.handlers[:], log.propagate, log.disabled) for log in loggers]
    make_record = logging.getLogRecordFactory()

    def remember(*args: Any, **kwargs: Any) -> logging.LogRecord:
        record = make_record(*args, **kwargs)
        seen.append(logging.Formatter("%(name)s %(message)s").format(record))
        return record

    logging.setLogRecordFactory(remember)
    root.handlers = []
    root.setLevel(logging.WARNING)
    try:
        yield
    finally:
        logging.setLogRecordFactory(make_record)
        kept = [handler for _, _, handlers, _, _ in states for handler in handlers]
        for logger in [root, *known.values()]:
            for handler in getattr(logger, "handlers", []):
                if handler not in kept:
                    handler.close()
        known.clear()
        known.update(before)
        for log, level, handlers, propagate, disabled in states:
            log.setLevel(level)
            log.handlers, log.propagate, log.disabled = handlers, propagate, disabled
