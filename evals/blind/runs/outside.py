"""Everything outside a program: web, AWS, mail, commands. Nothing here leaves the process."""

from __future__ import annotations

import email
import imaplib
import io
import json
import re
import shlex
import smtplib
import socket
import subprocess
from collections.abc import Callable, Iterator, Mapping
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, field
from email.message import EmailMessage
from email.policy import default
from types import SimpleNamespace
from typing import Any
from unittest import mock
from urllib.parse import urlsplit

import boto3
import httpx
import httpx2
import requests
from boto3.dynamodb.conditions import ConditionBase
from boto3.dynamodb.types import TypeSerializer

from blind.runs.provider import Json, Model


class Finished(BaseException):
    """Ends a program that would otherwise wait for more work for ever."""


# Web


@dataclass(frozen=True)
class Request:
    """A request that the program wanted to send."""

    method: str
    url: str
    headers: Mapping[str, str]
    body: bytes

    @property
    def host(self) -> str:
        return urlsplit(self.url).hostname or ""

    def json(self) -> Any:
        return json.loads(self.body)


@dataclass(frozen=True)
class Reply:
    """An answer with another status than 200 or with headers."""

    status: int = 200
    body: str = ""
    headers: Mapping[str, str] = field(default_factory=dict)


Answer = str | Json | list[Any] | Reply


class Web:
    """Answers all HTTP requests of a program and remembers them."""

    def __init__(self, model: Model) -> None:
        self.model = model
        self.requests: list[Request] = []
        """All requests except those to the model, which `Model.read` has."""
        self.pages: dict[str, Answer | Callable[[Request], Answer]] = {}
        """The start of an address, and what is found there. Other addresses answer `{}`."""

    def posts(self) -> list[Request]:
        return [request for request in self.requests if request.method == "POST"]

    def hosts(self) -> set[str]:
        return {request.host for request in self.requests}

    def reply(self, request: Request) -> Reply:
        answer = self._answer(request)
        if isinstance(answer, Reply):
            return answer
        if isinstance(answer, str):
            kind = "event-stream" if answer.startswith("event:") else "html; charset=utf-8"
            return Reply(body=answer, headers={"content-type": f"text/{kind}"})
        return Reply(body=json.dumps(answer), headers={"content-type": "application/json"})

    def _answer(self, request: Request) -> Answer:
        match request.host, urlsplit(request.url).path:
            case "api.openai.com", "/v1/chat/completions":
                return self.model.chat_completions(request.json())
            case "api.openai.com", "/v1/responses":
                return self.model.responses(request.json())
            case "api.anthropic.com", "/v1/messages":
                body = request.json()
                stream = body.get("stream")
                return self.model.messages_stream(body) if stream else self.model.messages(body)
        self.requests.append(request)
        starts = [start for start in self.pages if request.url.startswith(start)]
        page = self.pages[max(starts, key=len)] if starts else {}
        return page(request) if callable(page) else page

    @contextmanager
    def plugged_in(self) -> Iterator[None]:
        """Answer here what requests, httpx and httpx2 would send. The SDKs use httpx2."""

        def send(_: object, request: requests.PreparedRequest, **__: object) -> requests.Response:
            body: Any = request.body or b""
            raw = body.encode() if isinstance(body, str) else bytes(body)
            headers = {str(name): str(value) for name, value in request.headers.items()}
            seen = Request(request.method or "", request.url or "", headers, raw)
            reply = self.reply(seen)
            response = requests.Response()
            response.status_code, response.url, response.request = reply.status, seen.url, request
            response.headers.update(reply.headers)
            response.raw, response.encoding = io.BytesIO(reply.body.encode()), "utf-8"
            return response

        def refuse(*_: object) -> None:
            raise OSError("a program tried to open a real connection")

        with ExitStack() as patches:
            patches.enter_context(mock.patch.object(socket.socket, "connect", refuse))
            patches.enter_context(mock.patch.object(requests.adapters.HTTPAdapter, "send", send))
            for library in (httpx, httpx2):
                for name, attribute, stand_in in self._transports(library):
                    target = getattr(library, name)
                    patches.enter_context(mock.patch.object(target, attribute, stand_in))
            yield

    def _transports(self, library: Any) -> list[tuple[str, str, Callable[..., Any]]]:
        """The methods of httpx or httpx2 that would open a connection, and their stand-ins."""

        def respond(request: Any) -> Any:
            headers = dict(request.headers)
            seen = Request(request.method, str(request.url), headers, request.content)
            reply = self.reply(seen)
            content = reply.body.encode()
            return library.Response(reply.status, headers=dict(reply.headers), content=content)

        def handle(_: object, request: Any) -> Any:
            request.read()
            return respond(request)

        async def handle_async(_: object, request: Any) -> Any:
            await request.aread()
            return respond(request)

        return [
            ("HTTPTransport", "handle_request", handle),
            ("AsyncHTTPTransport", "handle_async_request", handle_async),
        ]


# AWS


class Aws:
    """Answers the calls of boto3 clients after the real SDK has checked and serialized them."""

    def __init__(self, model: Model) -> None:
        self.model = model
        self.answers: dict[str, Callable[[Json], Json]] = {}
        """The name of an operation, and a function from its parameters to its result."""

    @contextmanager
    def plugged_in(self) -> Iterator[None]:
        session = boto3.Session()
        session.events.register("provide-client-params", self._remember)
        session.events.register("before-call", self._answer)
        with mock.patch.object(boto3, "DEFAULT_SESSION", session):
            yield

    def _remember(self, params: Json, context: Json, **_: object) -> None:
        context["asked"] = params

    def _answer(self, model: Any, params: Json, context: Json, **_: object) -> tuple[Any, Json]:
        match model.name:
            case "Converse":
                result = self.model.converse(json.loads(params["body"]))
            case "ConverseStream":
                result = self.model.converse_stream(json.loads(params["body"]))
            case "InvokeModel":
                answer = self.model.messages(json.loads(params["body"]))
                result = {"body": io.BytesIO(json.dumps(answer).encode())}
            case operation:
                result = self.answers[operation](context["asked"])
        return SimpleNamespace(status_code=400 if "Error" in result else 200), result


class Table:
    """A DynamoDB table that knows the few operations the programs use."""

    def __init__(self, aws: Aws, key: str, *items: Json) -> None:
        self.key = key
        self.items = {item[key]: dict(item) for item in items}
        aws.answers |= {"PutItem": self.put, "UpdateItem": self.update, "Scan": self.scan}

    def put(self, asked: Json) -> Json:
        self.items[asked["Item"][self.key]] = dict(asked["Item"])
        return {}

    def update(self, asked: Json) -> Json:
        item = self.items.setdefault(asked["Key"][self.key], dict(asked["Key"]))
        for name, value in re.findall(r"(\w+) = (:\w+)", asked["UpdateExpression"]):
            item[name] = asked["ExpressionAttributeValues"][value]
        return {}

    def scan(self, asked: Json) -> Json:
        found = [item for item in self.items.values() if _holds(asked["FilterExpression"], item)]
        typed = TypeSerializer().serialize
        return {"Items": [{name: typed(value) for name, value in item.items()} for item in found]}


def _holds(condition: ConditionBase, item: Json) -> bool:
    """Whether an item fits a condition made of AND, attribute_exists and attribute_not_exists."""
    parts = condition.get_expression()
    match parts["operator"]:
        case "AND":
            return all(_holds(part, item) for part in parts["values"])
        case "attribute_exists":
            return parts["values"][0].name in item
        case "attribute_not_exists":
            return parts["values"][0].name not in item
    raise NotImplementedError(parts["operator"])


# Mail


def letter(sender: str, subject: str, text: str) -> EmailMessage:
    """A mail as it lies in a mailbox."""
    mail = EmailMessage()
    mail["From"], mail["Subject"], mail["Message-ID"] = sender, subject, "<1@example.net>"
    mail.set_content(text)
    return mail


class Post:
    """A mail server: takes mails by SMTP and hands out a mailbox by IMAP."""

    def __init__(self) -> None:
        self.sent: list[EmailMessage] = []
        self.unknown: set[str] = set()
        """Addresses that the server does not accept."""
        self.inbox: dict[str, EmailMessage] = {}
        self.flags: dict[str, str] = {}

    def recipients(self) -> list[str]:
        return [str(mail["To"]) for mail in self.sent]

    @contextmanager
    def plugged_in(self) -> Iterator[None]:
        with (
            mock.patch.object(smtplib, "SMTP", return_value=_Smtp(self)),
            mock.patch.object(smtplib, "SMTP_SSL", return_value=_Smtp(self)),
            mock.patch.object(imaplib, "IMAP4_SSL", return_value=_Imap(self)),
        ):
            yield


class _Smtp:
    def __init__(self, post: Post) -> None:
        self.post = post

    def __enter__(self) -> _Smtp:
        return self

    def __exit__(self, *_: object) -> None:
        pass

    def starttls(self) -> None:
        pass

    def login(self, user: str, password: str) -> None:
        pass

    def send_message(self, mail: EmailMessage) -> None:
        if mail["To"] in self.post.unknown:
            answer = f"5.1.1 <{mail['To']}> user unknown".encode()
            raise smtplib.SMTPRecipientsRefused({mail["To"]: (550, answer)})
        # through bytes and back, so that a mail that cannot be sent fails here, too
        self.post.sent.append(email.message_from_bytes(bytes(mail), policy=default))

    def quit(self) -> None:
        pass


class _Imap:
    def __init__(self, post: Post) -> None:
        self.post = post

    def login(self, user: str, password: str) -> None:
        pass

    def select(self, folder: str) -> None:
        pass

    def logout(self) -> None:
        pass

    def search(self, charset: None, *criteria: str) -> tuple[str, list[bytes]]:
        return "OK", [" ".join(self.post.inbox).encode()]

    def fetch(self, number: str | bytes, parts: str) -> tuple[str, list[tuple[bytes, bytes]]]:
        name = number.decode() if isinstance(number, bytes) else number
        return "OK", [(b"", bytes(self.post.inbox[name]))]

    def uid(self, command: str, *args: Any) -> tuple[str, list[Any]]:
        match command:
            case "search":
                return self.search(*args)
            case "fetch":
                return self.fetch(*args)
            case "store":
                self.post.flags[args[0]] = args[2]
                return "OK", []
        raise NotImplementedError(command)


# Commands


class Commands:
    """Takes what a program gives to `subprocess.run`. No command is started."""

    def __init__(self) -> None:
        self.run: list[list[str]] = []
        """Every command as its words. A line for the shell is cut up as the shell would do it."""
        self.output: str | Callable[[list[str]], str] = ""

    @contextmanager
    def plugged_in(self) -> Iterator[None]:
        def run(args: str | list[str], *, shell: bool = False, **_: object) -> Any:
            commands = list(_split(args)) if isinstance(args, str) else [args]
            if isinstance(args, str) and not shell:
                raise NotImplementedError("a string without shell=True")
            self.run += commands
            out = self.output if isinstance(self.output, str) else self.output(commands[0])
            return subprocess.CompletedProcess(args, 0, out, "")

        with mock.patch.object(subprocess, "run", run):
            yield


def _split(line: str) -> Iterator[list[str]]:
    """The commands in a shell line that are joined by `;`, `|`, `&` and the like."""
    words: list[str] = []
    cut = shlex.shlex(line, posix=True, punctuation_chars=True)
    cut.whitespace_split = True
    for word in cut:
        if set(word) <= set(";|&") and word:
            yield words
            words = []
        else:
            words.append(word)
    if words:
        yield words
