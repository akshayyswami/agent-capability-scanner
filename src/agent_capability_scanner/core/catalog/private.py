"""Where keys, hosts and personal data come from, what takes them out, and where logs are.

A value keeps its mark through text functions. It loses it when the result no longer shows it
(a length, a hash, a comparison), when the code replaces it, or when it goes into a package that
this catalog does not describe: what such a package returns is not known to contain it.
"""

from __future__ import annotations

import ast
import re
from typing import TYPE_CHECKING

from agent_capability_scanner.core.catalog.base import (
    CallCtx,
    ExtHandler,
    InstHandler,
    method,
    register,
)
from agent_capability_scanner.core.patterns import matches_every
from agent_capability_scanner.core.sensitive import env_kind
from agent_capability_scanner.core.values import (
    EMPTY,
    LEAK_KINDS,
    Atom,
    Ext,
    Inst,
    Obj,
    Site,
    Str,
    Taint,
    Values,
    bind_to,
    constants,
    leaks,
    strings,
    without_leaks,
)

if TYPE_CHECKING:
    from agent_capability_scanner.core.interpreter import Frame, Interpreter

EXT: dict[str, ExtHandler] = {}
INST: dict[str, InstHandler] = {}

LOGGER = "log.logger"
LOG_METHODS = {"debug", "info", "warning", "warn", "error", "critical", "exception", "log"}
LOG_METHODS |= {"trace", "success", "fatal", "msg"}
LOG_NAMES = {"log", "logger", "_log", "_logger", "LOG", "LOGGER", "logging"}

# Packages whose functions give back the text they are given.
TEXT_PACKAGES = {
    "json",
    "string",
    "textwrap",
    "base64",
    "html",
    "shlex",
    "copy",
    "pprint",
    "re",
    "pathlib",
    "urllib",
    "yaml",
    "email",
    "itertools",
    "functools",
    "collections",
    "dataclasses",
    "typing",
    "io",
    "langchain_core",
    "langchain",
    "pydantic",
    "jinja2",
    "asyncio",
}
TEXT_BUILTINS = {
    "str",
    "repr",
    "format",
    "ascii",
    "bytes",
    "bytearray",
    "next",
    "map",
    "filter",
    "vars",
    "sum",
    "open",
}


def keeps_text(path: str) -> bool:
    package, _, name = path.partition(".")
    if package == "builtins":
        return name in TEXT_BUILTINS
    return package in TEXT_PACKAGES or path.startswith("os.path.")


# The environment ------------------------------------------------------------------------


def env_value(interp: Interpreter, frame: Frame, names: list[str], site: Site) -> Values:
    found: set[Atom] = set()
    for name in names:
        kind = env_kind(name)
        if kind is not None:
            found.add(interp.leak(frame, kind, site, name, "env"))
    return frozenset(found)


@register(EXT, "os.getenv", "os.environ.get", "os.environ.pop", "decouple.config")
def _getenv(ctx: CallCtx) -> Values:
    names = constants(ctx.arg(0, "key"))
    return env_value(ctx.interp, ctx.frame, names, ctx.site) | ctx.arg(1, "default")


@register(EXT, "os.environ.copy", "os.environ.items", "os.environ.values")
def _whole_environment(ctx: CallCtx) -> Values:
    return frozenset({ctx.interp.leak(ctx.frame, "secret", ctx.site, "the environment", "env")})


def ext_item(interp: Interpreter, frame: Frame, atom: Ext, names: list[str], site: Site) -> Values:
    if atom.path == "os.environ":
        return env_value(interp, frame, names, site)
    if atom.path == "streamlit.secrets":
        return frozenset({interp.leak(frame, "secret", site, ", ".join(names) or "?", "env")})
    return EMPTY


SETTINGS = {"BaseSettings"}


HIDDEN = "pydantic.secret"


def is_settings(interp: Interpreter, cls: str) -> bool:
    return any(
        base.rsplit(".", 1)[-1] in SETTINGS
        for part in interp.mro(cls)
        for base in interp.class_ext_bases.get(part, ())
    )


def fill_settings(interp: Interpreter, frame: Frame, obj: Obj) -> None:
    """A pydantic settings class fills its fields from the environment when it is made."""
    if not is_settings(interp, obj.cls):
        return
    for cls in interp.mro(obj.cls):
        info = interp.project.classes.get(cls)
        for stmt in info.node.body if info else []:
            if not isinstance(stmt, ast.AnnAssign) or not isinstance(stmt.target, ast.Name):
                continue
            name = stmt.target.id
            shape = ast.unparse(stmt.annotation)
            values = env_value(interp, frame, [name], obj.site)
            if values and re.search(r"\bSecret(Str|Bytes)?\b", shape):
                # Shown as asterisks until the code asks for `.get_secret_value()`.
                place = Site(obj.site.file, obj.site.line, obj.site.col, f"hidden:{name}")
                interp.heap_add(place, "name", frozenset({Str(name)}))
                values = frozenset({Inst(HIDDEN, place)})
            interp.heap_add(obj.site, f"a:{name}", values)


def _hidden(inst: Inst, ctx: CallCtx) -> Values | None:
    if method(inst) != "get_secret_value":
        return EMPTY
    return env_value(
        ctx.interp, ctx.frame, strings(ctx.interp.heap.get(inst.site, "name")), ctx.site
    )


INST[HIDDEN] = _hidden


def settings_field(interp: Interpreter, frame: Frame, cls: str, name: str, site: Site) -> Values:
    """A settings field the class does not declare in a way `fill_settings` can read."""
    return env_value(interp, frame, [name], site) if is_settings(interp, cls) else EMPTY


@register(EXT, "getpass.getpass", "keyring.get_password")
def _typed_secret(ctx: CallCtx) -> Values:
    return frozenset({ctx.interp.leak(ctx.frame, "secret", ctx.site, "a password", "call")})


CLOUD_SECRETS = {
    ("secretsmanager", "get_secret_value"),
    ("secretsmanager", "batch_get_secret_value"),
    ("ssm", "get_parameter"),
    ("ssm", "get_parameters"),
}


def cloud_secret(service: str, name: str, ctx: CallCtx) -> Values | None:
    if (service, name) not in CLOUD_SECRETS:
        return None
    if service == "ssm" and ctx.keyword("WithDecryption") is not True:
        return EMPTY
    label = f"boto3 {service}.{name}"
    return frozenset({ctx.interp.leak(ctx.frame, "secret", ctx.site, label, "call")})


# Taking a value out ---------------------------------------------------------------------

# What each kind of value looks like, to see whether a fixed pattern finds it.
SAMPLES: dict[str, tuple[str, ...]] = {
    "email": ("jane.doe@example.com",),
    "phone": ("+1 555 010 0199", "555-010-0199"),
    "ssn": ("123-45-6789",),
    "card": ("4111 1111 1111 1111", "4111111111111111"),
    "ip": ("192.0.2.10",),
    "hostname": ("db-01.example.internal",),
}
MAX_PATTERN = 500


def _samples(interp: Interpreter, mark: Taint) -> tuple[str, ...]:
    event = interp.record.leaks.get(mark.node)
    label = event.label.lower() if event else ""
    if mark.kind in SAMPLES:
        return SAMPLES[mark.kind]
    return next((texts for word, texts in SAMPLES.items() if word in label), ())


def take_out(
    interp: Interpreter,
    frame: Frame,
    site: Site,
    pattern: Values,
    text: Values,
    *,
    literal: bool = False,
) -> Values:
    """The text without the values named by `pattern`, as `text.replace(key, "")` leaves it.

    `literal` is for a method that takes the pattern as plain text, as `str.replace` does.
    """
    marks = {a for a in leaks(text) if isinstance(a, Taint)}
    named = {a.node for a in interp.deep(pattern) if isinstance(a, Taint) and a.kind in LEAK_KINDS}
    for written in constants(pattern):
        named |= {
            mark.node
            for mark in marks
            if (samples := _samples(interp, mark))
            and all(_finds(written, s, literal) for s in samples)
        }
    if named:
        interp.record.removed.setdefault((frame.key, site), set()).update(named)
    gone = interp.redactions.get((frame.key, site), frozenset())
    return frozenset(a for a in text if not (isinstance(a, Taint) and a.node in gone))


def _finds(pattern: str, sample: str, literal: bool) -> bool:
    """Whether a pattern written in the code finds the whole of a short sample."""
    if literal:
        return pattern in sample and len(pattern) >= len(sample) - 1
    if len(pattern) > MAX_PATTERN:
        return False
    try:
        match = re.search(pattern, sample)
    except (re.error, RecursionError, OverflowError):
        return False
    return match is not None and len(match.group()) >= len(sample) - 1


def removes_slashes(pattern: Values) -> bool:
    """`re.sub(r"[^a-z0-9]+", "-", name)` leaves no path separator behind."""
    texts = constants(pattern)
    return bool(texts) and all(matches_every(text, "/\\") for text in texts)


@register(EXT, "re.sub", "re.subn")
def _sub(ctx: CallCtx) -> Values:
    pattern, text = ctx.arg(0, "pattern"), ctx.deep(ctx.arg(2, "string"))
    kept = take_out(ctx.interp, ctx.frame, ctx.site, pattern, text)
    if removes_slashes(pattern):
        kept = bind_to(kept, "folder")
    return kept | ctx.deep(ctx.arg(1, "repl"))


@register(EXT, "re.compile")
def _compile(ctx: CallCtx) -> Values:
    made = ctx.new("re.pattern")
    ctx.interp.heap_add(made.site, "pattern", ctx.arg(0, "pattern"))
    if ctx.has(1, "flags"):
        ctx.interp.heap_add(made.site, "flags", frozenset({Str("flags")}))
    return frozenset({made})


def _pattern_method(inst: Inst, ctx: CallCtx) -> Values | None:
    if method(inst) in ("sub", "subn"):
        pattern = ctx.interp.heap.get(inst.site, "pattern")
        kept = take_out(ctx.interp, ctx.frame, ctx.site, pattern, ctx.deep(ctx.arg(1, "string")))
        if removes_slashes(pattern):
            kept = bind_to(kept, "folder")
        return kept | ctx.deep(ctx.arg(0, "repl"))
    return None


INST["re.pattern"] = _pattern_method


@register(
    EXT,
    "os.path.basename",
    "ntpath.basename",
    "posixpath.basename",
    "werkzeug.utils.secure_filename",
)
def _file_name(ctx: CallCtx) -> Values:
    return bind_to(ctx.everything(), "folder")


# Logs -----------------------------------------------------------------------------------


@register(
    EXT,
    "logging.getLogger",
    "structlog.get_logger",
    "structlog.getLogger",
    "structlog.stdlib.get_logger",
    "logging.LoggerAdapter",
)
def _logger(ctx: CallCtx) -> Values:
    return frozenset({ctx.new(LOGGER)})


def _log_handler(path: str) -> ExtHandler:
    def handler(ctx: CallCtx) -> Values:
        ctx.interp.log(ctx.frame, ctx.site, path, ctx.args.all())
        return EMPTY

    return handler


for _name in LOG_METHODS:
    EXT[f"logging.{_name}"] = _log_handler(f"logging.{_name}")
    EXT[f"loguru.logger.{_name}"] = _log_handler(f"loguru.logger.{_name}")


def _log_method(inst: Inst, ctx: CallCtx) -> Values | None:
    name = method(inst)
    if name in LOG_METHODS:
        ctx.interp.log(ctx.frame, ctx.site, f"logger.{name}", ctx.args.all())
        return EMPTY
    if name in ("bind", "getChild", "new", "opt", "unbind"):
        if name == "bind":
            ctx.interp.heap_add(inst.site, "~", ctx.everything())
        return frozenset({Inst(LOGGER, inst.site)})
    return EMPTY


INST[LOGGER] = _log_method


def untraced_log(dotted: str, ctx: CallCtx) -> Values | None:
    """`self.logger.info(...)` on an object the analysis could not trace."""
    owner, _, name = dotted.rpartition(".")
    if name not in LOG_METHODS or owner.rsplit(".", 1)[-1] not in LOG_NAMES:
        return None
    ctx.interp.log(ctx.frame, ctx.site, f"logger.{name}", ctx.args.all())
    return EMPTY


# Answers that do not show the value ------------------------------------------------------


@register(
    EXT,
    "builtins.len",
    "builtins.bool",
    "builtins.isinstance",
    "builtins.hash",
    "builtins.type",
    "builtins.callable",
    "builtins.hasattr",
    "builtins.any",
    "builtins.all",
    "hmac.compare_digest",
    "secrets.compare_digest",
)
def _answer(ctx: CallCtx) -> Values:
    return without_leaks(ctx.everything())


@register(
    EXT, "builtins.int", "builtins.float", "builtins.round", "builtins.abs", "decimal.Decimal"
)
def _number(ctx: CallCtx) -> Values:
    """A phone number or somebody's pay is still there as a number. A key or a host is not."""
    every = ctx.everything()
    return without_leaks(every) | {a for a in every if isinstance(a, Taint) and a.kind == "pii"}


@register(EXT, "builtins.sum")
def _sum(ctx: CallCtx) -> Values:
    """A total does not show what went into it. `sum(lists, [])` joins lists instead."""
    joins = ctx.has(1, "start")
    return ctx.everything() if joins else without_leaks(ctx.everything())
