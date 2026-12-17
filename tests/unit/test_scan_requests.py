"""Requests as outside text: web handlers, cloud functions, and what a whole request holds."""

from __future__ import annotations

from textwrap import dedent
from typing import Any

import pytest

from agent_capability_scanner.core.scan import scan

HEAD = """
import json, logging, sqlite3
from pathlib import Path
from openai import OpenAI
log = logging.getLogger(__name__)
client = OpenAI()
TOOLS = [{"type": "function", "name": "close_account", "parameters": {}}]

def close_account(account):
    sqlite3.connect("x.db").execute("DELETE FROM accounts WHERE id = ?", (account,))

def answer(text):
    reply = client.responses.create(model="m", input=text, tools=TOOLS)
    for item in reply.output:
        if item.type == "function_call" and item.name == "close_account":
            close_account(**json.loads(item.arguments))
"""


def scanned(code: str) -> dict[str, Any]:
    return scan({"app.py": HEAD + dedent(code)})


def found(code: str) -> set[str]:
    return {f["category"] for f in scanned(code)["findings"]}


def open_points(code: str) -> list[str]:
    return [entry["reason"] for entry in scanned(code)["not_checked"]]


# Where a request comes in ----------------------------------------------------------------

STARLETTE = """
from starlette.applications import Starlette
from starlette.background import BackgroundTask, BackgroundTasks
from starlette.endpoints import HTTPEndpoint
from starlette.responses import JSONResponse
from starlette.routing import Mount, Route, WebSocketRoute
"""


@pytest.mark.parametrize(
    "code",
    [
        # Starlette: every way to name a handler
        """
        async def ask(request):
            body = await request.json()
            answer(body["question"])
        app = Starlette(routes=[Mount("/api", routes=[Route("/ask", endpoint=ask)])])
        """,
        """
        async def ask(request):
            answer((await request.body()).decode())
        app = Starlette()
        app.add_route("/ask", ask, methods=["POST"])
        """,
        """
        class Ask(HTTPEndpoint):
            async def post(self, request):
                form = await request.form()
                answer(form.get("question"))
        app = Starlette(routes=[Route("/ask", Ask)])
        """,
        """
        async def chat(socket):
            await socket.accept()
            answer(await socket.receive_text())
        app = Starlette(routes=[WebSocketRoute("/chat", chat)])
        """,
        # The work is done after the response
        """
        async def ask(request):
            text = request.query_params["q"]
            return JSONResponse({}, background=BackgroundTask(answer, text=text))
        app = Starlette(routes=[Route("/ask", ask)])
        """,
        """
        async def ask(request):
            tasks = BackgroundTasks()
            tasks.add_task(answer, request.path_params["q"])
            return JSONResponse({}, background=tasks)
        app = Starlette(routes=[Route("/ask/{q}", ask)])
        """,
        # FastAPI and Flask, with a call in place of a decorator
        """
        from fastapi import BackgroundTasks, FastAPI
        app = FastAPI()
        @app.post("/ask")
        def ask(question: str, tasks: BackgroundTasks):
            tasks.add_task(answer, question)
        """,
        """
        from fastapi import APIRouter
        router = APIRouter()
        def ask(question: str):
            answer(question)
        router.add_api_route("/ask", ask, methods=["POST"])
        """,
        """
        from flask import Flask
        app = Flask(__name__)
        def ask(question):
            answer(question)
        app.add_url_rule("/ask/<question>", view_func=ask)
        """,
        # AWS Lambda: the runtime calls the handler, nothing in the project does
        """
        def handler(event, context):
            answer(event["detail"]["message"])
        """,
        """
        def lambda_handler(event, _):
            for record in event["Records"]:
                answer(record["body"])
        """,
        """
        from aws_lambda_powertools import Logger
        logger = Logger()
        @logger.inject_lambda_context
        def on_mail(event, context):
            answer(json.loads(event["body"])["text"])
        """,
        """
        def handler(event, context):
            answer(event["text"])
        if __name__ == "__main__":
            handler({"text": "try it"}, None)
        """,
    ],
)
def test_a_request_is_text_from_outside(code: str) -> None:
    assert found(STARLETTE + dedent(code)) == {"action"}


@pytest.mark.parametrize(
    "code",
    [
        # The handler reads the request, but not into the prompt
        """
        async def ask(request):
            await request.json()
            answer("Say hello")
        app = Starlette(routes=[Route("/ask", ask)])
        """,
        """
        def handler(event, context):
            answer("Say hello")
        """,
        # Not handlers of a cloud function
        """
        class Window:
            def clicked(self, event, context):
                answer(event.text)
        """,
        """
        def merge(event, other):
            answer(event["text"])
        """,
        """
        def outer():
            def inner(event, context):
                answer(event["text"])
        """,
        # A route with a function that nobody outside fills in
        """
        async def health(request):
            return JSONResponse({"ok": True})
        app = Starlette(routes=[Route("/health", health)])
        answer("Say hello")
        """,
    ],
)
def test_no_request_reaches_the_model(code: str) -> None:
    assert found(STARLETTE + dedent(code)) == set()


# A whole request -------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("expected", "code"),
    [
        # What is in the form is shown by the fields the code reads, before or after
        (
            "pii-in-log",
            """
            def handler(event, context):
                order = json.loads(event["body"])
                log.info("order: %s", order)
                ship(order["street_address"])
            """,
        ),
        (
            "pii-in-log",
            """
            FIELDS = ["sku", "phone"]
            def handler(event, context):
                order = json.loads(event["body"])
                missing = [f for f in FIELDS if not order.get(f)]
                log.warning(f"got {json.dumps(order)}, missing {missing}")
            """,
        ),
        (
            "pii-in-log",
            """
            from fastapi import FastAPI, Request
            app = FastAPI()
            @app.post("/orders")
            async def order(request: Request):
                body = await request.json()
                save(body["email"])
                log.info("new order %s", body)
            """,
        ),
        (
            "pii-in-log",
            """
            from flask import Flask, request
            app = Flask(__name__)
            @app.post("/orders")
            def order():
                body = request.get_json()
                log.info("new order %s", dict(body))
                save(body["email"])
            """,
        ),
        (
            "pii-in-prompt",
            """
            def handler(event, context):
                claim = json.loads(event["body"])
                reply = client.responses.create(model="m", input=json.dumps(claim))
                mail(claim["email"], reply.output_text)
            """,
        ),
        # The same for a record from a file
        (
            "pii-in-log",
            """
            user = json.loads(Path("u.json").read_text())
            log.debug("loaded %s", user)
            call(user["phone"])
            """,
        ),
        (
            "secret-in-log",
            """
            settings = json.load(open("s.json"))
            log.debug("loaded %s", settings)
            login(settings["password"])
            """,
        ),
    ],
)
def test_a_whole_record_holds_the_fields_the_code_reads(expected: str, code: str) -> None:
    result = scanned(code)
    assert [f["category"] for f in result["findings"]] == [expected]
    assert result["not_checked"] == []
    path = result["findings"][0]["path"]
    assert "is a field of the record" in path[0]["what"]


LOGGED = """
def handler(event, context):
    order = json.loads(event["body"])
    ship(order["street_address"])
"""


@pytest.mark.parametrize(
    "line",
    [
        'log.info("order %s", order["sku"])',
        'log.info("order %s of %s", order.get("sku"), order["day"])',
        'log.info("fields: %s", list(order))',
        'log.info("fields: %s", sorted(order.keys()))',
        'log.info("fields: " + ", ".join(order))',
        'log.info("%d fields", len(order))',
        'log.info("has a street: %s", "street_address" in order)',
        'log.info("%s", {k: v for k, v in order.items() if k != "street_address"})',
        'log.info("%s", {k: order[k] for k in ("sku", "day")})',
        "for name in order:\n        log.info(name)",
    ],
)
def test_a_part_of_a_record_is_not_the_record(line: str) -> None:
    result = scanned(LOGGED + "    " + line)
    assert result["findings"] == []
    assert result["not_checked"] == []


@pytest.mark.parametrize(
    "line",
    [
        'order.pop("street_address")\n    log.info("%s", order)',
        'del order["street_address"]\n    log.info("%s", order)',
        'order["street_address"] = "***"\n    log.info("%s", order)',
    ],
)
def test_a_field_that_is_taken_out_somewhere_is_not_checked(line: str) -> None:
    result = scanned(LOGGED + "    " + line)
    assert result["findings"] == []
    assert len(result["not_checked"]) == 1
    assert "street_address" in result["not_checked"][0]["reason"]


def test_one_field_is_taken_out_and_another_is_not() -> None:
    code = LOGGED + '    call(order["phone"])\n    del order["phone"]\n    log.info("%s", order)'
    result = scanned(code)
    assert [f["message"] for f in result["findings"]] == [
        "Personal data (street_address) ends up in a log."
    ]


@pytest.mark.parametrize(
    "code",
    [
        'def handler(event, context):\n    log.info("event: %s", json.dumps(event))',
        'def handler(event, context):\n    log.info("%s", json.loads(event["body"]))',
    ],
)
def test_a_request_with_unknown_fields_in_a_log_is_not_checked(code: str) -> None:
    result = scanned(code)
    assert result["findings"] == []
    assert len(result["not_checked"]) == 1
    assert "whole request" in result["not_checked"][0]["reason"]


def test_two_records_are_told_apart() -> None:
    code = """
        order = json.loads(Path("order.json").read_text())
        user = json.loads(Path("user.json").read_text())
        log.info("order %s for %s", order, user["plan"])
        mail(user["email"])
    """
    assert found(code) == set()
    assert open_points(code) == []


def test_a_field_counts_when_one_of_its_reads_is_about_a_person() -> None:
    # The same record is called a job in one place and a person in another.
    start = """
        data = json.loads(Path("d.json").read_text())
        log.info("%s", data)
        def of_job(job):
            call(job["salary"])
        def of_person(person):
            call(person["salary"])
    """
    calls = ["        of_job(data)\n", "        of_person(data)\n"]
    for order in (calls, calls[::-1]):
        assert found(start + "".join(order)) == {"pii-in-log"}
    assert found(start + calls[0]) == set()
