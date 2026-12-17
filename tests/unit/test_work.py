"""How much the analysis does, counted in evaluations and names and not in seconds."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

import pytest

from agent_capability_scanner.adapters.files import read_project
from agent_capability_scanner.core.interpreter import MODULE, Args, Interpreter, run_analysis
from agent_capability_scanner.core.project import Project
from agent_capability_scanner.core.values import Ext, Site, Taint
from agent_capability_scanner.core.watch import CtxKey

APPS = sorted((Path(__file__).parents[2] / "evals" / "fixtures" / "apps").glob("app_*"))

# A value that the modules before it only get in the third round.
LATE = {
    "z1.py": "from z2 import value\n",
    "z2.py": "from z3 import value\n",
    "z3.py": "value = input()\n",
}
# In each of these programs a context has to be evaluated again for one reason only.
PROGRAMS: dict[str, dict[str, str]] = {
    "a variable read before it is written": {
        "app.py": """
def turn():
    first = second = third = None
    while True:
        first = second
        second = third
        third = input()
    return first
"""
    },
    "a mark deep inside a list": {
        **LATE,
        "app.py": """
from z1 import value

inner = []
outer = [inner]


def show():
    return f"{outer}"


result = show()
inner.append(value)
""",
    },
    "a dict that is filled after it was copied": {
        **LATE,
        "app.py": """
from z1 import value

first = {"a": "one"}
second = {**first}
result = second["b"]
first["b"] = value
""",
    },
    "a base class that is known late": {
        "app.py": """
from z1 import Base


class Child(Base):
    pass


def use(child):
    return child.send()


result = use(Child())
""",
        "z1.py": "from z2 import Base\n",
        "z2.py": "class Base:\n    def send(self):\n        return input()\n",
    },
    "a class that gets its base from two calls": {
        **LATE,
        "app.py": """
from z1 import value


class One:
    pass


class Two:
    pass


def make(base, note):
    class Made(base):
        text = note

    return Made


make(One, value)
make(Two, "x")
""",
    },
    "a closure of a call that is seen late": {
        "app.py": """
from z1 import later


def outer(x):
    def inner():
        return x

    return inner


chosen = outer("one")
chosen = later
result = chosen()
""",
        "z1.py": "from z2 import later\n",
        "z2.py": "from z3 import later\n",
        "z3.py": "from app import outer\n\nlater = outer(input())\n",
    },
    # `call` gets the two partials when each already holds the other. The value comes later.
    "a partial in a circle that gets its argument late": {
        "app.py": """
from functools import partial
from w1 import value
from y1 import handed


def same(*args):
    return args[0]


def call(func):
    return func()


one = two = same
while True:
    one = partial(two, value)
    two = partial(one, "a")
result = call(handed)
""",
        "w1.py": "from w2 import value\n",
        "w2.py": "from w3 import value\n",
        "w3.py": "from w4 import value\n",
        "w4.py": "from w5 import value\n",
        "w5.py": "value = input()\n",
        "y1.py": "from y2 import handed\n",
        "y2.py": "from app import two as handed\n",
    },
    "a decorator that stays unknown": {
        "app.py": """
@missing
def ask(text):
    return text


result = ask(input())
"""
    },
    "a decorator that is known in the last call only": {
        **LATE,
        "app.py": """
from z1 import value


def known(func):
    return func


def wrap(decorator, note):
    @decorator
    def made():
        return note

    return made


first = wrap(missing, value)
second = wrap(known, "x")
""",
    },
    "an effect described by the last call": {
        **LATE,
        "app.py": """
import requests

from z1 import value


def send(method, url):
    requests.request(method, url)


send("PUT", value)
send("POST", "https://example.com")
""",
    },
    "a cloud function that is also called": {
        **LATE,
        "app.py": """
import json, logging

from z1 import value


def handler(event, context):
    order = json.loads(event["body"])
    logging.info(order)
    return order["email"]


result = handler({"body": value}, None)
""",
    },
    "a record that is passed on before it is read": {
        **LATE,
        "app.py": """
import json, logging

from z1 import value

held = []


def show():
    for record in held:
        logging.info([record])


def read(record):
    return record["phone"]


show()
held.append([json.loads(value)])
result = read(held[0][0])
""",
    },
    "a row of a class with a base that is known late": {
        "app.py": """
from sqlalchemy.orm import Session, relationship
from z1 import Base


class Reader(Base):
    loans = relationship("Loan", backref="reader")


class Loan(Base):
    closed = False


def change(session: Session):
    loan = session.query(Loan).filter(Loan.id == input()).first()
    loan.reader.loans.append(Loan())
    loan.closed = True
    return loan.reader


result = change(None).name
""",
        "z1.py": "from z2 import Base\n",
        "z2.py": "from sqlalchemy.orm import declarative_base\n\nBase = declarative_base()\n",
    },
    "a statement that gets a condition late": {
        **LATE,
        "app.py": """
from sqlalchemy import select, update
from sqlalchemy.orm import DeclarativeBase, Mapped, sessionmaker
from z1 import value


class Reader(DeclarativeBase):
    __tablename__ = "readers"
    phone: Mapped[str]


held = []
session = sessionmaker()()


def read():
    for one in held:
        found = session.execute(one)
    return found.mappings().first()["phone"]


def write():
    session.execute(update(Reader).where(Reader.phone == value).values(phone=value))


write()
result = read()
held.append(select(Reader.phone).where(Reader.phone == value))
""",
    },
    "text and an object that get a value late": {
        **LATE,
        "app.py": """
from sqlalchemy import text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker
from z1 import value


class Reader(DeclarativeBase):
    __tablename__ = "readers"
    id: Mapped[int] = mapped_column(primary_key=True)
    note: Mapped[str]


held = []
session = sessionmaker()()


def run():
    for one in held:
        found = session.execute(one)
        session.merge(Reader(id=value, note=value))
        session.delete(missing)
        new = insert(Reader).values(id=value, note=value)
        session.execute(new.on_conflict_do_update(set_={"note": value}))
    return found.all()


result = run()
held.append(text("SELECT note FROM readers WHERE id = :id").bindparams(id=value))
missing = session.get(Reader, value)
""",
    },
    "a server that gets what it keeps late": {
        "app.py": """
from mcp.server import MCPServer
from mcp.server.mcpserver import Context
from z1 import start

server = MCPServer("x", lifespan=start)


@server.tool()
def show(ctx: Context):
    return ctx.request_context.lifespan_context
""",
        "z1.py": "from z2 import start\n",
        "z2.py": """
from contextlib import asynccontextmanager


@asynccontextmanager
async def start(server):
    yield input()
""",
    },
    "a context object that turns out to belong to a server": {
        "app.py": """
from mcp.server import MCPServer
from mcp.server.mcpserver import Context
from z1 import tools


def start(server):
    yield input()


def show(ctx: Context):
    return ctx.request_context.lifespan_context


other = MCPServer("y")
server = MCPServer("x", lifespan=start)
tools(other, show)
""",
        "z1.py": "from z2 import tools\n",
        "z2.py": "def tools(server, tool):\n    server.add_tool(tool)\n",
    },
    "a route to a class with a handler that is known late": {
        "app.py": """
from starlette.routing import Route
from z1 import Base


class Ask(Base):
    pass


Route("/ask", Ask)
""",
        "z1.py": "from z2 import Base\n",
        "z2.py": """
class Base:
    async def post(self, request):
        return await request.json()
""",
    },
    "a background task with a function that is known late": {
        "app.py": """
from starlette.background import BackgroundTask, BackgroundTasks
from starlette.routing import Route
from z1 import work


async def ask(request):
    tasks = BackgroundTasks()
    tasks.add_task(work, request.query_params["q"])
    return BackgroundTask(work, text=tasks)


Route("/ask", ask)
""",
        "z1.py": "from z2 import work\n",
        "z2.py": "def work(text):\n    print(text)\n",
    },
    "a route with two handlers": {
        **LATE,
        "app.py": """
from fastapi import FastAPI

from z1 import value

app = FastAPI()


def one(query):
    return query


def two(query):
    return query


def add(choose, note):
    @app.get("/")
    @choose
    def made(query):
        return note


add(lambda func: one, value)
add(lambda func: two, "x")
""",
    },
}


class Everything(set[CtxKey]):
    """Says that every context needs another look. The run is then the plain loop."""

    def __contains__(self, key: object) -> bool:
        return True


def count(interp: Interpreter) -> list[CtxKey]:
    """The list that the evaluations of a coming run go into."""
    seen: list[CtxKey] = []
    evaluate = interp.evaluate

    def counted(key: CtxKey) -> None:
        seen.append(key)
        evaluate(key)

    interp.evaluate = counted  # type: ignore[method-assign]
    return seen


def state(interp: Interpreter) -> dict[str, Any]:
    """Everything a run has found, as plain dicts. A table itself only equals itself."""
    tables: dict[str, dict[Any, Any]] = {
        "modules": interp.module_env,
        "classes": interp.class_env,
        "variables": interp.envs,
        "parameters": interp.params,
        "variables of all calls": interp.union_env,
        "nonlocal": interp.nonlocal_env,
        "defaults": interp.defaults,
        "heap": interp.heap.cells,
        "once": {"returns": interp.returns, "control": interp.entry_control},
        "servers": {"keep": interp.lifespans, "of": interp.context_servers},
    }
    found: dict[str, Any] = {
        label: {(key, name): v for key, cells in table.items() for name, v in cells.items() if v}
        for label, table in tables.items()
    }
    found["bases"] = (interp.project.base_quals, interp.class_ext_bases)
    found["wrappers"] = (interp.unknown_wrappers, interp.kept_as_written)
    return found | {"scopes": interp.scopes, "record": vars(interp.record)}


def same_as_the_plain_loop(files: Mapping[str, str]) -> Interpreter:
    quick, plain = Interpreter(Project(files)), Interpreter(Project(files))
    plain.watch.stale = Everything()
    some, every = count(quick), count(plain)
    quick.run()
    plain.run()
    assert state(quick) == state(plain)
    assert len(some) < len(every)
    return quick


@pytest.mark.parametrize("app", APPS, ids=lambda app: app.name)
def test_a_context_that_is_left_out_had_nothing_to_add(app: Path) -> None:
    same_as_the_plain_loop(read_project(app).files)


@pytest.mark.parametrize("reason", PROGRAMS)
def test_a_context_is_evaluated_again_because_of(reason: str) -> None:
    interp = same_as_the_plain_loop(PROGRAMS[reason])
    result = interp.module_env["app"].get("result")
    assert result is None or any(isinstance(atom, Taint) for atom in result)


SITE = Site("app.py", 1, 0)
MAIN: CtxKey = ("app:<module>", None, MODULE)


@pytest.mark.parametrize(
    ("read", "write"),
    [
        (
            lambda interp: interp.known_context("context:app.py:1:0"),
            lambda interp: interp.context(interp.walker(MAIN).frame, SITE, "api", "openai"),
        ),
        (
            lambda interp: interp.hooked("context:app.py:1:0"),
            lambda interp: interp.hook("context:app.py:1:0", SITE),
        ),
        (
            lambda interp: interp.is_outside_kind("lib.Client"),
            lambda interp: interp.call(
                interp.walker(MAIN).frame, frozenset({Ext("lib.Client")}), Args(), None, SITE
            ),
        ),
    ],
    ids=["a model call", "a hook", "a class of an unknown package"],
)
def test_a_read_of_the_record_is_noticed(
    read: Callable[[Interpreter], object], write: Callable[[Interpreter], object]
) -> None:
    """Today's catalog only reads these after they are written. New entries may not."""
    interp = Interpreter(Project({"app.py": ""}))
    interp.watch.start()
    assert not read(interp)
    interp.watch.stop(MAIN)
    assert MAIN not in interp.watch.stale
    write(interp)
    assert MAIN in interp.watch.stale


def chain(length: int) -> dict[str, str]:
    """A value that has to go through `length` modules, one per round of the analysis."""
    files = {"m000.py": "import os\n\n\ndef f0(x):\n    return os.getenv(x)\n"}
    for n in range(1, length):
        before = f"from m{n - 1:03} import f{n - 1}\n\n\n"
        files[f"m{n:03}.py"] = f"{before}def f{n}(x):\n    return f{n - 1}(x)\n"
    last = length - 1
    files["main.py"] = f"from m{last:03} import f{last}\n\nprint(f{last}('A'))\n"
    return files


def test_evaluations_grow_with_the_project_and_not_with_its_square() -> None:
    work = []
    for length in (15, 30):
        interp = Interpreter(Project(chain(length)))
        seen = count(interp)
        interp.run()
        assert interp.settled
        work.append(len(seen))
    short, long = work
    # Every context in every round would be four times as much.
    assert long <= 2.2 * short


def climbing(attributes: int) -> dict[str, str]:
    """A recursive function that reads attributes of what it has read before."""
    reads = "".join(f"    node = node.part{n}\n" for n in range(attributes))
    calls = "".join(f"    walk(node.part{n})\n" for n in range(attributes))
    return {"tree.py": f"import lib\n\n\ndef walk(node):\n{reads}{calls}\n\nwalk(lib.root)\n"}


def test_attributes_read_in_a_loop_do_not_multiply_names() -> None:
    work = []
    for attributes in (6, 12):
        interp = run_analysis(Project(climbing(attributes)))
        assert interp.settled
        held = {a for env in interp.envs.values() for values in env.values() for a in values}
        work.append(sum(isinstance(atom, Ext) for atom in held))
    few, many = work
    assert few > 6
    assert many <= 2 * few


@pytest.mark.parametrize(("mark", "read"), [("", "show()"), ("@property", "show")])
def test_a_method_of_many_objects_is_one_call(mark: str, read: str) -> None:
    made = "\n".join(f"things.append(Thing('{n}'))" for n in range(50))
    source = f"""
class Thing:
    def __init__(self, name):
        self.name = name

    {mark}
    def show(self):
        return self.name


things = []
{made}
for thing in things:
    shown = thing.{read}
"""
    interp = Interpreter(Project({"app.py": source}))
    calls: list[str] = []
    call_function = interp.call_function

    def counted(frame: Any, func: Any, *args: Any, **kwargs: Any) -> Any:
        calls.append(func.qual)
        return call_function(frame, func, *args, **kwargs)

    interp.call_function = counted  # type: ignore[method-assign]
    interp.run()
    assert len(interp.module_env["app"]["shown"]) == 50
    assert calls.count("app:Thing.show") <= 5
