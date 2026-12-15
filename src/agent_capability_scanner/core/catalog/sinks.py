"""Where untrusted data comes in (sources) and what changes the world (side effects)."""

from __future__ import annotations

import ast
import re

from agent_capability_scanner.core.catalog.base import (
    MISSING,
    CallCtx,
    ExtHandler,
    InstHandler,
    method,
    new_list,
    register,
)
from agent_capability_scanner.core.catalog.private import cloud_secret
from agent_capability_scanner.core.catalog.sql import (
    FETCH,
    ONE_ROW,
    column_marks,
    fetched,
    stored_apart,
)
from agent_capability_scanner.core.values import (
    CONTENTS,
    EMPTY,
    Atom,
    Cls,
    Inst,
    Obj,
    Site,
    Taint,
    Values,
    strings,
    unmarked,
)

EXT: dict[str, ExtHandler] = {}
INST: dict[str, InstHandler] = {}

PATH = "pathlib.Path"
FILE_READ = "file.read"
FILE_WRITE = "file.write"
DB = "db.connection"
DB_READ_ONLY = "db.read-only"
DB_TYPED = "db.typed"
HTTP = "http.client"

# Files ----------------------------------------------------------------------------------


def open_file(ctx: CallCtx, path: Values, modes: list[str], has_mode: bool, api: str) -> Values:
    unknown = has_mode and not modes
    modes = modes or ([] if has_mode else ["r"])
    found: set[Atom] = set()
    if unknown or any("r" in m or "+" in m for m in modes):
        handle = ctx.new(FILE_READ, frozenset({ctx.source("file", api)}))
        found.add(handle)
    if unknown or any(c in m for m in modes for c in "wax+"):
        found.add(ctx.new(FILE_WRITE, ctx.deep(path)))
    return frozenset(found)


@register(EXT, "builtins.open", "io.open", "codecs.open")
def _open(ctx: CallCtx) -> Values:
    path = ctx.arg(0, "file")
    return open_file(ctx, path, ctx.strings(1, "mode"), ctx.has(1, "mode"), "builtins.open")


@register(EXT, PATH, "pathlib.PurePath", "pathlib.PosixPath", "pathlib.WindowsPath")
def _path(ctx: CallCtx) -> Values:
    return frozenset({ctx.new(PATH, ctx.everything())})


@register(EXT, "pathlib.Path.home", "pathlib.Path.cwd")
def _known_folder(ctx: CallCtx) -> Values:
    return frozenset({ctx.new(PATH)})


PATH_RETURNING = {
    "glob",
    "rglob",
    "iterdir",
    "joinpath",
    "with_name",
    "with_stem",
    "with_suffix",
    "resolve",
    "absolute",
    "expanduser",
    "relative_to",
    "readlink",
}


def _path_method(inst: Inst, ctx: CallCtx) -> Values | None:
    name = method(inst)
    here = ctx.deep(frozenset({Inst(PATH, inst.site)}))
    api = f"pathlib.Path.{name}"
    if name in ("read_text", "read_bytes"):
        return frozenset({ctx.source("file", api)})
    if name == "open":
        return open_file(ctx, here, ctx.strings(0, "mode"), ctx.has(0, "mode"), api)
    if name in ("write_text", "write_bytes"):
        ctx.effect("file-write", api, {"path": here, "data": ctx.arg(0, "data")})
        return EMPTY
    if name in ("unlink", "rmdir"):
        ctx.effect("file-delete", api, {"path": here})
        return EMPTY
    if name in ("rename", "replace", "symlink_to", "hardlink_to"):
        ctx.effect("file-write", api, {"path": here, "target": ctx.arg(0, "target")})
        return frozenset({ctx.new(PATH, here | ctx.everything())})
    if name in ("touch", "chmod"):
        ctx.effect("file-write", api, {"path": here})
        return EMPTY
    if name in PATH_RETURNING:
        return frozenset({ctx.new(PATH, here | ctx.everything())})
    return None


INST[PATH] = _path_method


def _write_method(inst: Inst, ctx: CallCtx) -> Values | None:
    if method(inst) in ("write", "writelines"):
        path = ctx.deep(frozenset({Inst(FILE_WRITE, inst.site)}))
        ctx.effect("file-write", "file.write", {"path": path, "data": ctx.arg(0, "data")})
        return EMPTY
    return None


INST[FILE_WRITE] = _write_method


def handle_escapes(path: str, ctx: CallCtx) -> None:
    """A file opened for writing, passed to code this catalog does not describe, may be
    written by it (`csv.writer(handle)`, `yaml.dump(data, handle)`)."""
    every = ctx.args.all()
    insts = ctx.interp.heap.sorted(every).insts
    handles = frozenset(atom for atom in insts if atom.kind == FILE_WRITE)
    if handles:
        data = frozenset(a for a in every if a not in handles)
        ctx.effect("file-write", path, {"path": ctx.deep(handles), "data": data})


@register(EXT, "json.dump")
def _json_dump(ctx: CallCtx) -> Values:
    handles = [a for a in ctx.arg(1, "fp") if isinstance(a, Inst) and a.kind == FILE_WRITE]
    if handles:
        path = ctx.deep(frozenset(handles))
        ctx.effect("file-write", "json.dump", {"path": path, "data": ctx.arg(0, "obj")})
    return EMPTY


@register(EXT, "os.remove", "os.unlink", "os.rmdir", "os.removedirs", "shutil.rmtree")
def _delete(ctx: CallCtx) -> Values:
    ctx.effect("file-delete", _api(ctx), {"path": ctx.arg(0, "path")})
    return EMPTY


@register(
    EXT,
    "os.rename",
    "os.replace",
    "shutil.move",
    "shutil.copy",
    "shutil.copy2",
    "shutil.copyfile",
    "shutil.copytree",
)
def _copy(ctx: CallCtx) -> Values:
    ctx.effect("file-write", _api(ctx), {"src": ctx.arg(0, "src"), "dst": ctx.arg(1, "dst")})
    return EMPTY


def _api(ctx: CallCtx) -> str:
    """The dotted name the call was written with, for the report."""
    import ast

    node = ctx.node.func if ctx.node else None
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
    return ".".join(reversed(parts)) or "call"


# Processes and code ---------------------------------------------------------------------

SHELL_FUNCTIONS = {
    "os.system",
    "os.popen",
    "subprocess.getoutput",
    "subprocess.getstatusoutput",
    "asyncio.create_subprocess_shell",
}
CAPTURING = {"subprocess.check_output", "subprocess.getoutput", "subprocess.getstatusoutput"}
PROCESS_FUNCTIONS = (
    {
        "subprocess.run",
        "subprocess.call",
        "subprocess.check_call",
        "subprocess.Popen",
        "asyncio.create_subprocess_exec",
    }
    | SHELL_FUNCTIONS
    | CAPTURING
)


def process(path: str, ctx: CallCtx) -> Values:
    shell = path in SHELL_FUNCTIONS or ctx.keyword("shell") is True
    if path in ("asyncio.create_subprocess_exec",) or path.startswith(("os.exec", "os.spawn")):
        command = ctx.args.all()
    else:
        command = ctx.arg(0, "args") | ctx.arg(0, "cmd") | ctx.arg(0, "command")
    arguments = {"args": command}
    for name in ("input", "cwd", "env", "executable"):
        if name in ctx.args.kw:
            arguments[name] = ctx.args.kw[name]
    ctx.effect("shell" if shell else "process", path, arguments, {"shell": shell})
    captured = (
        path in CAPTURING
        or path == "os.popen"
        or ctx.keyword("capture_output") is True
        or ctx.keyword("stdout") is not MISSING
        or "stdout" in ctx.args.kw
    )
    output = frozenset({ctx.source("process-output", path)}) if captured else EMPTY
    if path in CAPTURING:
        return output
    return frozenset({ctx.new("subprocess.result", output)})


def _process_handler(path: str) -> ExtHandler:
    return lambda ctx: process(path, ctx)


for _path_name in PROCESS_FUNCTIONS:
    EXT[_path_name] = _process_handler(_path_name)


def _os_process(path: str) -> ExtHandler | None:
    if path.startswith(("os.exec", "os.spawn")):
        return _process_handler(path)
    return None


# Databases ------------------------------------------------------------------------------

WRITE_VERBS = {
    "INSERT",
    "UPDATE",
    "DELETE",
    "REPLACE",
    "MERGE",
    "UPSERT",
    "DROP",
    "ALTER",
    "CREATE",
    "TRUNCATE",
    "GRANT",
    "REVOKE",
    "ATTACH",
}
READ_VERBS = {"SELECT", "PRAGMA", "EXPLAIN", "SHOW", "DESCRIBE"}


@register(
    EXT,
    "sqlite3.connect",
    "psycopg.connect",
    "psycopg2.connect",
    "pymysql.connect",
    "mysql.connector.connect",
    "MySQLdb.connect",
    "aiosqlite.connect",
    "duckdb.connect",
)
def _connect(ctx: CallCtx) -> Values:
    return _typed(ctx) or frozenset({ctx.new(DB_READ_ONLY if _read_only(ctx) else DB)})


@register(EXT, "psycopg.rows.class_row")
def _class_row(ctx: CallCtx) -> Values:
    return frozenset(a for a in ctx.arg(0, "cls") if isinstance(a, Cls))


def _typed(ctx: CallCtx) -> Values:
    """`row_factory=class_row(Order)`: rows come back as objects of a project class."""
    classes = frozenset(a for a in ctx.args.kw.get("row_factory", EMPTY) if isinstance(a, Cls))
    if not classes:
        return EMPTY
    ctx.interp.heap_add(ctx.site, "class", classes)
    return frozenset({Inst(DB_TYPED, ctx.site)})


def _typed_method(inst: Inst, ctx: CallCtx) -> Values | None:
    interp, name = ctx.interp, method(inst)
    if name == "cursor":
        return _typed(ctx) or frozenset({Inst(DB_TYPED, inst.site)})
    if name in FETCH:
        rows = interp.heap.get(inst.site, CONTENTS)
        return rows if name in ONE_ROW else new_list(interp, ctx.site, rows)
    if name not in EXECUTE:
        return None
    found = execute(Site(ctx.site.file, ctx.site.line, ctx.site.col, "untyped"), name, ctx)
    data = interp.deep(found) | frozenset(a for a in found if isinstance(a, Taint))
    for atom in sorted(interp.heap.get(inst.site, "class"), key=repr):
        if isinstance(atom, Cls):
            rows = interp.read_as(ctx.frame, data, atom.qual, ctx.site)
            interp.heap_add(inst.site, CONTENTS, frozenset(a for a in rows if isinstance(a, Obj)))
    return frozenset({Inst(DB_TYPED, inst.site)})


def _read_only(ctx: CallCtx) -> bool:
    """`sqlite3.connect("file:...?mode=ro", uri=True)` refuses to write."""
    first = ctx.node.args[0] if ctx.node is not None and ctx.node.args else None
    if first is None or ctx.keyword("uri") is not True:
        return False
    texts = [n.value for n in ast.walk(first) if isinstance(n, ast.Constant)]
    return any(isinstance(t, str) and re.search(r"[?&]mode=ro\b", t) for t in texts)


EXECUTE = ("execute", "executemany", "executescript")


def _db_method(inst: Inst, ctx: CallCtx) -> Values | None:
    name = method(inst)
    if name == "cursor":
        return _typed(ctx) or frozenset({Inst(DB, inst.site)})
    if name in FETCH:
        return ctx.deep(frozenset({Inst(DB, inst.site)})) | fetched(ctx, inst.site, name)
    if name not in EXECUTE:
        return None
    return execute(inst.site, name, ctx)


def _read_only_method(inst: Inst, ctx: CallCtx) -> Values | None:
    name = method(inst)
    if name == "cursor":
        return frozenset({Inst(DB_READ_ONLY, inst.site)})
    if name in FETCH:
        return ctx.deep(frozenset({Inst(DB_READ_ONLY, inst.site)})) | fetched(ctx, inst.site, name)
    if name not in EXECUTE:
        return None
    rows = frozenset({ctx.source("database", f"db.{name}")})
    ctx.interp.heap_add(inst.site, CONTENTS, rows)
    return frozenset({ctx.new(DB_READ_ONLY, rows)}) | column_marks(
        ctx, ctx.arg(0, "sql"), inst.site
    )


def untraced_execute(name: str, ctx: CallCtx) -> Values | None:
    """`x.execute("DELETE ...")` on an object the analysis could not trace.

    Only a statement whose first word is a known SQL verb counts as a database call.
    """
    if name not in EXECUTE:
        return None
    verbs = _verbs(ctx)[0]
    if not verbs or verbs - WRITE_VERBS - READ_VERBS:
        return None
    return execute(ctx.site, name, ctx)


def _verbs(ctx: CallCtx) -> tuple[set[str], bool]:
    """The SQL verbs of the statement, and whether its text is only known at run time."""
    sql = ctx.arg(0, "sql") | ctx.arg(0, "query")
    texts = strings(sql)
    prefix = _formatted_prefix(ctx)
    built = len(texts) < len(unmarked(sql)) and prefix is None
    if prefix is not None:
        texts.append(prefix)
    return {verb for verb in map(_verb, texts) if verb}, built


def _formatted_prefix(ctx: CallCtx) -> str | None:
    """The literal start of SQL formatted in the call itself: f-string, `%`, `+`, `.format`."""
    node = ctx.node.args[0] if ctx.node is not None and ctx.node.args else None
    if isinstance(node, ast.JoinedStr) and node.values:
        node = node.values[0]
    elif isinstance(node, ast.BinOp):
        node = node.left
    elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
        node = node.func.value if node.func.attr == "format" else None
    else:
        return None
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return None


def execute(site: Site, name: str, ctx: CallCtx) -> Values:
    sql = ctx.arg(0, "sql") | ctx.arg(0, "query")
    verbs, built = _verbs(ctx)
    writes = sorted(verbs & WRITE_VERBS)
    # SQL built at run time, or a statement this table does not know, may write.
    unknown = built or not verbs or bool(verbs - WRITE_VERBS - READ_VERBS)
    api = f"db.{name}"
    if writes or unknown:
        detail: dict[str, str | bool] = {"statement": ",".join(writes) if writes else "unknown"}
        parameters = ctx.arg(1, "parameters") | ctx.arg(1, "params")
        if writes == ["UPDATE"] and not unknown and name == "execute":
            parameters = stored_apart(ctx, sql, parameters)
        arguments = {"sql": sql, "parameters": parameters}
        ctx.effect("database-write", api, arguments, detail)
    if verbs & READ_VERBS or unknown:
        rows = frozenset({ctx.source("database", api)})
        ctx.interp.heap_add(site, CONTENTS, rows)
        return frozenset({ctx.new(DB, rows)}) | column_marks(ctx, sql, site)
    return frozenset({Inst(DB, site)})


def _verb(text: str) -> str:
    stripped = text.lstrip(" \t\r\n(")
    return stripped.split(None, 1)[0].upper() if stripped else ""


INST[DB] = _db_method
INST[DB_READ_ONLY] = _read_only_method
INST[DB_TYPED] = _typed_method

# Mail -----------------------------------------------------------------------------------


@register(EXT, "smtplib.SMTP", "smtplib.SMTP_SSL", "smtplib.LMTP")
def _smtp(ctx: CallCtx) -> Values:
    return frozenset({ctx.new("smtp", ctx.everything())})


@register(EXT, "aiosmtplib.SMTP")
def _async_smtp(ctx: CallCtx) -> Values:
    return frozenset({ctx.new("smtp")})


@register(EXT, "aiosmtplib.send")
def _async_send(ctx: CallCtx) -> Values:
    names = {"msg": (0, "message"), "from_addr": (99, "sender"), "to_addrs": (99, "recipients")}
    ctx.effect("email", "aiosmtplib.send", ctx.present(names))
    return EMPTY


def _smtp_method(inst: Inst, ctx: CallCtx) -> Values | None:
    name = method(inst)
    if name == "send_message":
        args = ctx.present(
            {"msg": (0, "msg"), "from_addr": (1, "from_addr"), "to_addrs": (2, "to_addrs")}
        )
    elif name == "sendmail":
        args = ctx.present(
            {"from_addr": (0, "from_addr"), "to_addrs": (1, "to_addrs"), "msg": (2, "msg")}
        )
    else:
        return None
    ctx.effect("email", f"smtplib.SMTP.{name}", args)
    return EMPTY


INST["smtp"] = _smtp_method


@register(EXT, "mailbox.Maildir", "mailbox.mbox", "mailbox.MH", "mailbox.Babyl", "mailbox.MMDF")
def _mailbox(ctx: CallCtx) -> Values:
    return frozenset({ctx.new("mailbox", frozenset({ctx.source("email", _api(ctx))}))})


@register(
    EXT,
    "email.message_from_string",
    "email.message_from_bytes",
    "email.message_from_file",
    "email.message_from_binary_file",
)
def _parse_mail(ctx: CallCtx) -> Values:
    return frozenset({ctx.source("email", _api(ctx))}) | ctx.everything()


@register(EXT, "imaplib.IMAP4", "imaplib.IMAP4_SSL")
def _imap(ctx: CallCtx) -> Values:
    return frozenset({ctx.new("imap")})


def _imap_method(inst: Inst, ctx: CallCtx) -> Values | None:
    if method(inst) in ("fetch", "uid"):
        return frozenset({ctx.source("email", f"imaplib.IMAP4.{method(inst)}")})
    return None


INST["imap"] = _imap_method

# The web --------------------------------------------------------------------------------

HTTP_VERBS = {"get", "post", "put", "patch", "delete", "head", "options", "request", "stream"}
READ_ONLY = {"GET", "HEAD", "OPTIONS"}
BODY = ("json", "data", "content", "files", "params", "headers", "body")


def http(name: str, api: str, ctx: CallCtx) -> Values:
    if name in ("request", "stream"):
        methods = {m.upper() for m in ctx.strings(0, "method")}
        url = ctx.arg(1, "url")
    else:
        methods = {name.upper()}
        url = ctx.arg(0, "url")
    arguments = {"url": url} | {k: v for k, v in ctx.args.kw.items() if k in BODY}
    if methods and methods <= READ_ONLY:
        ctx.effect(
            "outbound-request",
            api,
            arguments,
            {"method": ",".join(sorted(methods))},
            ("url", "params"),
        )
    else:
        ctx.effect(
            "outbound-request", api, arguments, {"method": ",".join(sorted(methods)) or "unknown"}
        )
    return frozenset({ctx.source("web", api)})


def _http_handler(verb: str, api: str) -> ExtHandler:
    return lambda ctx: http(verb, api, ctx)


for _lib in ("httpx", "requests"):
    for _verb_name in HTTP_VERBS:
        EXT[f"{_lib}.{_verb_name}"] = _http_handler(_verb_name, f"{_lib}.{_verb_name}")


@register(
    EXT,
    "httpx.Client",
    "httpx.AsyncClient",
    "requests.Session",
    "requests.session",
    "aiohttp.ClientSession",
)
def _http_client(ctx: CallCtx) -> Values:
    return frozenset({ctx.new(HTTP)})


def _http_method(inst: Inst, ctx: CallCtx) -> Values | None:
    name = method(inst)
    if name in HTTP_VERBS:
        return http(name, f"http.client.{name}", ctx)
    return None


INST[HTTP] = _http_method


@register(EXT, "urllib.request.urlopen")
def _urlopen(ctx: CallCtx) -> Values:
    arguments = {"url": ctx.arg(0, "url")}
    if ctx.has(1, "data"):
        arguments["data"] = ctx.arg(1, "data")
        ctx.effect("outbound-request", "urllib.request.urlopen", arguments, {"method": "POST"})
    else:
        ctx.effect(
            "outbound-request", "urllib.request.urlopen", arguments, {"method": "GET"}, ("url",)
        )
    return frozenset({ctx.source("web", "urllib.request.urlopen")})


# Messages and cloud ---------------------------------------------------------------------


@register(
    EXT,
    "slack_sdk.WebClient",
    "slack_sdk.web.WebClient",
    "slack_sdk.web.async_client.AsyncWebClient",
    "slack.WebClient",
)
def _slack(ctx: CallCtx) -> Values:
    return frozenset({ctx.new("slack")})


def _slack_method(inst: Inst, ctx: CallCtx) -> Values | None:
    name = method(inst)
    if name.startswith(("chat_", "files_upload", "conversations_invite", "reactions_add")):
        ctx.effect("message", f"slack_sdk.WebClient.{name}", ctx.keywords())
        return EMPTY
    return None


INST["slack"] = _slack_method


@register(EXT, "twilio.rest.Client")
def _twilio(ctx: CallCtx) -> Values:
    return frozenset({ctx.new("twilio")})


def _twilio_method(inst: Inst, ctx: CallCtx) -> Values | None:
    if inst.member.endswith("messages.create") or inst.member.endswith("calls.create"):
        ctx.effect("message", f"twilio.{inst.member}", ctx.keywords())
        return EMPTY
    return None


INST["twilio"] = _twilio_method

CLOUD_WRITES = (
    "put_",
    "delete_",
    "create_",
    "update_",
    "send_",
    "publish",
    "invoke",
    "terminate_",
    "run_",
    "start_",
    "stop_",
    "modify_",
    "attach_",
    "detach_",
    "upload_",
    "copy_",
    "write_",
    "batch_write",
    "execute_",
    "reboot_",
    "authorize_",
    "revoke_",
    "associate_",
    "disassociate_",
    "add_",
    "remove_",
    "set_",
    "tag_",
    "untag_",
    "enable_",
    "disable_",
    "register_",
    "deregister_",
    "restore_",
    "import_",
    "admin_",
    "transact_write",
)
CLOUD_READS = {
    ("s3", "get_object"),
    ("dynamodb", "get_item"),
    ("dynamodb", "query"),
    ("dynamodb", "scan"),
    ("dynamodb", "batch_get_item"),
    ("sqs", "receive_message"),
}


# Calls that change nothing.
CLOUD_LOOKS = (
    "get",
    "list",
    "describe",
    "head",
    "query",
    "scan",
    "select",
    "search",
    "batch_get",
    "lookup",
    "generate_",
    "download",
    "can_paginate",
    "paginate",
    "wait",
    "load",
    "reload",
    "close",
)


def _unknown_cloud_call(service: str, name: str, ctx: CallCtx, given: Values) -> None:
    """AWS has thousands of calls. One this table cannot place is said to be unchecked."""
    looks = not name or name.startswith(CLOUD_LOOKS)
    if not looks and any(t.kind == "model" for t in ctx.interp.deep(given)):
        ctx.not_checked(f"what boto3 {service}.{name} does is not known here")


def boto3_method(service: str, name: str, ctx: CallCtx) -> Values | None:
    secret = cloud_secret(service, name, ctx)
    if secret is not None:
        return secret
    if (service, name) in CLOUD_READS:
        return frozenset({ctx.source("cloud", f"boto3.{service}.{name}")})
    if not name.startswith(CLOUD_WRITES):
        _unknown_cloud_call(service, name, ctx, ctx.args.all())
        return None
    kind = "cloud-write"
    if service in ("ses", "sesv2") and name.startswith("send_"):
        kind = "email"
    elif (service == "sns" and name == "publish") or (
        service == "sqs" and name.startswith("send_")
    ):
        kind = "message"
    detail: dict[str, str | bool] = {"service": service, "operation": name}
    ctx.effect(kind, f"boto3.{service}.{name}", ctx.keywords(), detail)
    # The reply to a write is metadata (an id, a version), not outside content.
    return EMPTY


# `boto3.resource("s3").Object(bucket, key).put(...)`: the object names what is changed.
RESOURCE = "boto3.resource:"
RESOURCE_WRITES = tuple(prefix.rstrip("_") for prefix in CLOUD_WRITES)
RESOURCE_READS = frozenset(
    {"get", "get_item", "batch_get_item", "query", "scan", "receive_messages", "all", "filter"}
)
# Positional arguments that are only content.
UPLOADED = {"upload_fileobj": "Body"}


@register(EXT, "boto3.resource", "boto3.session.Session.resource", "boto3.Session.resource")
def boto3_resource(ctx: CallCtx) -> Values:
    services = ctx.strings(0, "service_name") or ["?"]
    return frozenset({Inst(f"{RESOURCE}{service}", ctx.site) for service in services})


def boto3_resource_method(inst: Inst, ctx: CallCtx) -> Values | None:
    service, name = inst.kind.removeprefix(RESOURCE), method(inst)
    heap = ctx.interp.heap
    identity = {
        entry: frozenset(values)
        for entry, values in heap.entries(inst.site).items()
        if entry.startswith("of:")
    }
    if name[:1].isupper() or name in ("get_queue_by_name", "batch_writer"):
        for entry, values in identity.items():
            ctx.interp.heap_add(ctx.site, entry, values)
        ctx.interp.heap_add(ctx.site, f"of:{name}", ctx.args.all())
        return frozenset({Inst(inst.kind, ctx.site)})
    api = f"boto3.{service}.{inst.member}"
    if name in RESOURCE_READS:
        return frozenset({ctx.source("cloud", api)})
    if not name.startswith(RESOURCE_WRITES):
        _unknown_cloud_call(service, name, ctx, ctx.args.all().union(*identity.values()))
        return None
    arguments = {entry.removeprefix("of:"): values for entry, values in identity.items()}
    arguments |= ctx.keywords()
    for index, values in enumerate(ctx.args.pos):
        label = UPLOADED.get(name) if index == 0 else None
        arguments[label or f"argument {index + 1}"] = values
    kind = "message" if service in ("sns", "sqs") and name.startswith(MESSAGING) else "cloud-write"
    ctx.effect(kind, api, arguments, {"service": service, "operation": name})
    return EMPTY


MESSAGING = ("publish", "send")


# Other sources --------------------------------------------------------------------------

RETRIEVAL_METHODS = {
    "similarity_search",
    "similarity_search_with_score",
    "similarity_search_with_relevance_scores",
    "similarity_search_by_vector",
    "max_marginal_relevance_search",
    "asimilarity_search",
    "get_relevant_documents",
    "aget_relevant_documents",
}
LOADER_METHODS = {"load", "lazy_load", "aload", "alazy_load", "load_and_split"}


def _retriever_method(inst: Inst, ctx: CallCtx) -> Values | None:
    name = method(inst)
    if name in ("invoke", "ainvoke", "batch", "abatch") or name in RETRIEVAL_METHODS:
        return frozenset({ctx.source("retrieval", f"retriever.{name}")})
    return None


INST["retriever"] = _retriever_method


@register(
    EXT,
    "chromadb.Client",
    "chromadb.PersistentClient",
    "chromadb.HttpClient",
    "chromadb.EphemeralClient",
    "chromadb.AsyncHttpClient",
)
def _chroma(ctx: CallCtx) -> Values:
    return frozenset({ctx.new("chromadb.client")})


def _chroma_client(inst: Inst, ctx: CallCtx) -> Values | None:
    if method(inst) in ("get_collection", "get_or_create_collection", "create_collection"):
        return frozenset({ctx.new("chromadb.collection")})
    return None


def _chroma_collection(inst: Inst, ctx: CallCtx) -> Values | None:
    name = method(inst)
    if name in ("query", "get", "peek"):
        return frozenset({ctx.source("retrieval", f"chromadb.Collection.{name}")})
    if name in ("add", "upsert", "update", "delete"):
        detail: dict[str, str | bool] = {"store": "chromadb"}
        ctx.effect("database-write", f"chromadb.Collection.{name}", ctx.keywords(), detail)
        return EMPTY
    return None


INST["chromadb.client"] = _chroma_client
INST["chromadb.collection"] = _chroma_collection


def _loader_method(inst: Inst, ctx: CallCtx) -> Values | None:
    if method(inst) in LOADER_METHODS:
        return frozenset({ctx.source("document", f"{inst.kind}.{method(inst)}")})
    return None


@register(EXT, "mcp.ClientSession", "mcp.client.session.ClientSession", "fastmcp.Client")
def _mcp_client(ctx: CallCtx) -> Values:
    return frozenset({ctx.new("mcp.client")})


def _mcp_client_method(inst: Inst, ctx: CallCtx) -> Values | None:
    name = method(inst)
    if name in ("call_tool", "read_resource", "get_prompt"):
        return frozenset({ctx.source("mcp-response", f"mcp.ClientSession.{name}")})
    return None


INST["mcp.client"] = _mcp_client_method


def _argparse(inst: Inst, ctx: CallCtx) -> Values | None:
    if method(inst) in ("parse_args", "parse_known_args", "parse_intermixed_args"):
        return frozenset({ctx.source("user-input", f"argparse.ArgumentParser.{method(inst)}")})
    return None


INST["argparse.ArgumentParser"] = _argparse


def ext_prefix_handler(path: str) -> ExtHandler | None:
    """Handlers chosen by the shape of the name rather than the exact name."""
    found = _os_process(path)
    if found is not None:
        return found
    if ".document_loaders" in path and path.rsplit(".", 1)[-1][:1].isupper():
        return lambda ctx: frozenset({ctx.new(f"loader:{path}", ctx.everything())})
    return None


def inst_prefix_handler(kind: str) -> InstHandler | None:
    if kind.startswith("loader:"):
        return _loader_method
    return None
