"""Shapes found by having programs written for the scanner by someone who had not seen it.

Each rule is tested from both sides: the shape it was added for, and the nearest shape that
must not be taken for it.
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from agent_capability_scanner.core.scan import scan

TOOL = '[{{"name": "{name}", "description": "Do it.", "input_schema": {{}}}}]'
HEAD = """
import json, logging, os, sqlite3, subprocess
from pathlib import Path
from anthropic import Anthropic
log = logging.getLogger("app")
client = Anthropic()


def say(text):
    client.messages.create(
        model="m", max_tokens=9, messages=[{"role": "user", "content": text}]
    )
"""
LOOP = f"""{HEAD}

def blocks(text, tools):
    reply = client.messages.create(
        model="m", max_tokens=9, tools=tools, messages=[{{"role": "user", "content": text}}]
    )
    return [block for block in reply.content if block.type == "tool_use"]
"""
STRUCTURED = """
import smtplib
from pathlib import Path
from langchain_openai import ChatOpenAI
from pydantic import BaseModel

class Job(BaseModel):
    reason: str
    command: str

job = ChatOpenAI(model="m").with_structured_output(Job).invoke(Path("in.txt").read_text())
"""


def run(code: str, **files: str) -> dict[str, Any]:
    others = {f"{name}.py": text for name, text in files.items()}
    return scan({"app.py": code, **others})


def judged(result: dict[str, Any]) -> str:
    if result["findings"]:
        assert {f["category"] for f in result["findings"]} == {"action"}
        return ",".join(sorted({f["guard"] for f in result["findings"]}))
    if result["guarded"] and not result["not_checked"]:
        return ",".join(sorted({n["kind"] for g in result["guarded"] for n in g["limits"]}))
    return "unclear" if result["not_checked"] else "nothing"


def one_tool(body: str, head: str = "") -> str:
    """A model that reads a file and has one tool, `act(target, note)`."""
    lines = "\n".join(f"    {line}" for line in body.splitlines())
    tools = TOOL.format(name="act")
    return judged(
        run(
            f"{LOOP}{head}\n\ndef act(target, note=''):\n{lines}\n\n\n"
            f"for block in blocks(Path('in.txt').read_text(), {tools}):\n"
            "    if block.name == 'act':\n        act(**block.input)\n"
        )
    )


RUN = "subprocess.run(['ping', target])"


# Checks ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("expected", "body"),
    [
        # What is left over after a filter
        (
            "allowlist",
            f"odd = [t for t in [target] if t not in ('a', 'b')]\nif odd:\n    return\n{RUN}",
        ),
        (
            "unguarded",
            f"odd = [t for t in [target] if t in ('a', 'b')]\nif odd:\n    return\n{RUN}",
        ),
        (
            "unguarded",
            f"odd = [t for t in [target] if t not in ('a', 'b')]\nif not odd:\n    return\n{RUN}",
        ),
        ("allowlist", f"if {{target}} - {{'a', 'b'}}:\n    raise ValueError\n{RUN}"),
        ("unguarded", f"if not {{target}} - {{'a', 'b'}}:\n    raise ValueError\n{RUN}"),
        ("unguarded", f"if {{'a', 'b'}} - {{target}}:\n    raise ValueError\n{RUN}"),
        # One folder
        (
            "folder",
            "path = (Path('/srv/x') / target).resolve()\n"
            "if path.parent != Path('/srv/x'):\n    raise ValueError\npath.unlink()",
        ),
        (
            "folder",
            "path = Path.home() / target\nif path.parent == Path.home():\n    path.unlink()",
        ),
        (
            "unguarded",
            "path = Path.home() / target\nif path.parent != Path.cwd():\n    path.unlink()",
        ),
        ("unguarded", "(Path.home() / target).unlink()"),
    ],
)
def test_checks_on_the_target(expected: str, body: str) -> None:
    assert one_tool(body) == expected


@pytest.mark.parametrize(
    ("expected", "body"),
    [
        ("unguarded", "httpx.patch(target, json=note)"),
        (
            "pattern",
            "if not target.startswith('https://api.example.com/'):\n    return\n"
            "httpx.patch(target, json=json.loads(note))",
        ),
        ("unguarded", "httpx.patch('https://api.example.com/x', json={'order': target})"),
    ],
)
def test_the_address_is_the_target_when_the_model_picks_it(expected: str, body: str) -> None:
    assert one_tool(body, "import httpx") == expected


POLICY = """
import httpx

def allowed(target):
    answer = httpx.post("http://localhost:8181/allow", json={"target": target})
    return answer.json().get("result", False) is True
"""


@pytest.mark.parametrize(
    ("expected", "body"),
    [
        ("unclear", f"if not allowed(target):\n    return\n{RUN}"),
        # The answer is not used, so the request is one the model can make at will.
        ("unguarded", f"allowed(target)\n{RUN}"),
        # A status says that the service is there, not that it agrees.
        (
            "unguarded",
            "if httpx.get('http://localhost/up', params={'t': target}).status_code != 200:\n"
            f"    return\n{RUN}",
        ),
        # The model picks who answers.
        ("unguarded", f"if not httpx.get(target).json()['ok']:\n    return\n{RUN}"),
    ],
)
def test_a_service_that_is_asked_for_permission_is_not_checked(expected: str, body: str) -> None:
    assert one_tool(body, POLICY) == expected


def test_a_payment_whose_answer_is_read_is_still_a_finding() -> None:
    """Only a request that looks like a question for permission is taken for one."""
    body = """
paid = httpx.post("https://pay.example.com/charges", json={"customer": target}).json()
if paid["state"] == "done":
    sqlite3.connect("x.db").execute("UPDATE c SET paid = 1 WHERE id = ?", (target,))
"""
    assert one_tool(body.strip(), "import httpx") == "unguarded"


TABLE = """
CHOICES = {"letter": {"weekly", "off"}, "language": {"en", "de"}}

def save(name, value):
    sqlite3.connect("x.db").execute(f"UPDATE prefs SET {name} = ?", (value,))
"""


@pytest.mark.parametrize(
    ("expected", "check"),
    [
        ("allowlist", "note not in CHOICES.get(target, ())"),
        ("allowlist", "note not in CHOICES.get(target, set())"),
        ("allowlist", "note not in CHOICES[target]"),
        # For a name that is not in the table, any of these values will do.
        ("unguarded", "note not in CHOICES.get(target, ('on', 'off'))"),
        ("unguarded", "note in CHOICES.get(target, ())"),
        ("unguarded", "note not in CHOICES['letter']"),
        ("unguarded", "note not in {target: ('on',)}.get(target, ())"),
    ],
)
def test_a_value_looked_up_by_a_name_limits_both(expected: str, check: str) -> None:
    assert one_tool(f"if {check}:\n    return\nsave(target, note)", TABLE) == expected


CHANGE = """
from functools import partial

def change(customer, plan):
    if plan not in ("basic", "plus"):
        return
    sqlite3.connect("x.db").execute("UPDATE c SET plan = ? WHERE id = ?", (plan, customer))
"""
RULES = """
import tomllib
from functools import partial
RULES = tomllib.loads(Path("rules.toml").read_text())

class Config:
    def __init__(self, pattern):
        self.pattern = pattern

def ping(config, target):
    if not config.pattern.fullmatch(target):
        return "no"
    subprocess.run(["ping", target])
"""


@pytest.mark.parametrize(
    "start",
    [
        "partial(ping, Config(re.compile(RULES['p'])))(**block.input)",
        "ping(Config(re.compile(RULES['p'])), **block.input)",
        "ping(config=Config(re.compile(RULES['p'])), **block.input)",
    ],
)
def test_a_pattern_read_at_run_time_is_not_checked(start: str) -> None:
    """`**block.input` cannot replace an argument that the code gives."""
    tools = TOOL.format(name="ping")
    code = f"{LOOP}{RULES}\nimport re\nfor block in blocks(Path('in.txt').read_text(), {tools}):\n"
    assert judged(run(f"{code}    {start}\n")) == "unclear"


@pytest.mark.parametrize(
    ("expected", "call"),
    [
        ("allowlist", "change(customer=7, **block.input)"),
        ("allowlist", "partial(change, 7)(**block.input)"),
        # A keyword given to `partial` is only a default.
        ("unguarded", "partial(change, customer=7)(**block.input)"),
        ("unguarded", "change(**block.input)"),
    ],
)
def test_an_argument_the_code_gives_is_not_the_models(expected: str, call: str) -> None:
    tools = TOOL.format(name="change")
    loop = f"for block in blocks(Path('in.txt').read_text(), {tools}):\n    {call}\n"
    assert judged(run(f"{LOOP}{CHANGE}\n{loop}")) == expected


# People ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("expected", "rest"),
    [
        (
            "confirmation",
            "print(job.command)\nif input('Run this? ') == 'y':\n    exec(job.command)",
        ),
        (
            "confirmation",
            "def agreed():\n    return input('Go on? ') == 'y'\n\n"
            "print(f'> {job.command}')\nif agreed():\n    exec(job.command)",
        ),
        # Nobody is told what they agree to.
        ("unguarded", "if input('Start? ') == 'y':\n    exec(job.command)"),
        (
            "unguarded",
            "if input('Start? ') == 'y':\n    exec(job.command)\nprint(job.command)",
        ),
        ("unguarded", "print(job.command)\ninput('Press enter ')\nexec(job.command)"),
    ],
)
def test_a_question_after_the_command_was_printed(expected: str, rest: str) -> None:
    assert judged(run(f"{STRUCTURED}\n{rest}\n")) == expected


DECORATOR = """
import functools, json, typer

def ask_first(label):
    def decorate(fn):
        @functools.wraps(fn)
        def wrapper(**kwargs):
            typer.secho(label + json.dumps(kwargs))
            if not typer.confirm("Go ahead?"):
                return "no"
            return fn(**kwargs)
        return wrapper
    return decorate

def noted(label):
    def decorate(fn):
        @functools.wraps(fn)
        def wrapper(**kwargs):
            typer.secho(label + json.dumps(kwargs))
            return fn(**kwargs)
        return wrapper
    return decorate

def register(fn):
    return None
"""


@pytest.mark.parametrize(
    ("expected", "decorators"),
    [
        ("confirmation", '@ask_first("git")'),
        ("confirmation", '@noted("git")\n@ask_first("git")'),
        ("unguarded", '@noted("git")'),
        ("unguarded", "@register"),
    ],
)
def test_a_decorator_of_another_module_that_asks(expected: str, decorators: str) -> None:
    """Its wrapper replaces the function: there is no second way to the bare one."""
    code = f"""{LOOP}
from asking import ask_first, noted, register

{decorators}
def git(args):
    subprocess.run(["git", *args])

HANDLERS = {{"git": git}}
for block in blocks(Path("in.txt").read_text(), {TOOL.format(name="git")}):
    HANDLERS[block.name](**block.input)
"""
    assert judged(run(code, asking=DECORATOR)) == expected


GRAPH = """
import smtplib
from pathlib import Path
from typing import TypedDict
from langchain_openai import ChatOpenAI
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt
from pydantic import BaseModel

class Draft(BaseModel):
    to: str
    body: str

class State(TypedDict):
    letter: str
    draft: Draft

def write(state):
    model = ChatOpenAI(model="m").with_structured_output(Draft)
    return {{"draft": model.invoke(state["letter"])}}

def desk(state):
{desk}

def deliver(state):
    draft = state["draft"]
    smtplib.SMTP("h").sendmail("me@example.com", draft.to, draft.body)

graph = StateGraph(State)
graph.add_node("write", write)
graph.add_node("desk", desk)
graph.add_node("deliver", deliver)
graph.add_edge(START, "write")
graph.add_edge("write", "desk")
{edges}
app = graph.compile()
app.invoke({{"letter": Path("in.txt").read_text()}})
"""


@pytest.mark.parametrize(
    ("expected", "desk", "edges"),
    [
        (
            "interrupt",
            '    answer = interrupt(state["draft"])\n'
            '    return Command(goto="deliver" if answer == "send" else END)',
            "",
        ),
        (
            "interrupt",
            '    goto = END\n    if interrupt(state["draft"]) == "send":\n'
            '        goto = "deliver"\n    return Command(goto=goto)',
            "",
        ),
        (
            "unguarded",
            '    answer = interrupt(state["draft"])\n'
            '    return Command(goto="deliver" if answer == "send" else END)',
            'graph.add_edge("write", "deliver")',
        ),
        ("unguarded", "    return {}", 'graph.add_edge("desk", "deliver")'),
        (
            "unguarded",
            '    interrupt(state["draft"])\n    return Command(goto="deliver")',
            "",
        ),
    ],
)
def test_a_graph_node_that_acts_without_a_tool(expected: str, desk: str, edges: str) -> None:
    assert judged(run(GRAPH.format(desk=desk, edges=edges))) == expected


# Tools -----------------------------------------------------------------------------------


def test_a_match_on_the_name_and_the_arguments() -> None:
    tools = "[" + ", ".join(TOOL.format(name=n)[1:-1] for n in ("run_sql", "finish")) + "]"
    result = run(
        f"""{LOOP}
for block in blocks(Path("in.txt").read_text(), {tools}):
    match block.name, block.input:
        case "run_sql", {{"sql": statement}}:
            sqlite3.connect("x.db").execute(statement)
        case "finish", {{"summary": summary}}:
            print(summary)
"""
    )
    assert [(f["tool"], f["guard"]) for f in result["findings"]] == [("run_sql", "unguarded")]
    # `finish` has no side effect, but the code that runs it is there.
    assert result["not_checked"] == []


def test_bedrock_says_why_it_stopped() -> None:
    """`stopReason` tells whether there is a tool call. It does not limit the command."""
    result = run(
        """
import boto3, subprocess
from pathlib import Path
TOOLS = {"tools": [{"toolSpec": {"name": "bash", "inputSchema": {"json": {}}}}]}
REFUSED = ("rm -rf", "mkfs")

def bash(command):
    if any(part in command for part in REFUSED):
        return "no"
    subprocess.run(command, shell=True)

reply = boto3.client("bedrock-runtime").converse(
    modelId="m",
    messages=[{"role": "user", "content": [{"text": Path("in.txt").read_text()}]}],
    toolConfig=TOOLS,
)
if reply["stopReason"] == "tool_use":
    for part in reply["output"]["message"]["content"]:
        if "toolUse" in part:
            bash(part["toolUse"]["input"]["command"])
"""
    )
    assert judged(result) == "unguarded"
    assert any("part in command" in check["what"] for check in result["findings"][0]["checks_seen"])


@pytest.mark.parametrize(
    ("expected", "send"),
    [
        ("unguarded", "await aiosmtplib.send(message, recipients=[target], hostname='h')"),
        ("fixed-target", "await aiosmtplib.send(message, recipients=['ops@example.com'])"),
    ],
)
def test_mail_sent_with_aiosmtplib(expected: str, send: str) -> None:
    body = f"message = EmailMessage()\nmessage.set_content(note)\n{send}"
    head = "import aiosmtplib\nfrom email.message import EmailMessage"
    assert one_tool(body, head) == expected


@pytest.mark.parametrize(
    ("expected", "line"),
    [
        ("unguarded", "frame.to_csv(target)"),
        ("unguarded", "frame.query(target)"),
        ("unguarded", "frame.to_sql(target, 'sqlite:///x.db')"),
        ("fixed-arguments", "frame.to_csv('out.csv')"),
        ("nothing", "return frame[frame['name'] == target].to_csv()"),
    ],
)
def test_pandas(expected: str, line: str) -> None:
    body = f"frame = pd.read_csv('data.csv')\n{line}"
    assert one_tool(body, "import pandas as pd") == expected


@pytest.mark.parametrize(
    ("expected", "line"),
    [
        ("unguarded", "s3.Object(target, 'x.txt').put(Body=note)"),
        ("unguarded", "s3.Bucket('mine').Object(target).delete()"),
        ("unguarded", "s3.Bucket('mine').upload_file(target, 'x.txt')"),
        ("fixed-target", "s3.Object('mine', 'x.txt').put(Body=note)"),
        ("fixed-target", "s3.Bucket('mine').upload_fileobj(note, 'x.txt')"),
        ("unguarded", "boto3.resource('dynamodb').Table('t').delete_item(Key={'id': target})"),
        ("unguarded", "boto3.resource('sqs').Queue(target).send_message(MessageBody=note)"),
        ("fixed-target", "boto3.resource('sqs').Queue('q').send_message(MessageBody=note)"),
        ("nothing", "return s3.Object('mine', target).get()['Body'].read()"),
        # AWS calls that the table of known calls cannot place
        ("unclear", "boto3.client('kms').schedule_key_deletion(KeyId=target)"),
        ("unclear", "boto3.resource('ec2').Instance(target).monitor()"),
        ("nothing", "boto3.client('kms').schedule_key_deletion(KeyId='k-1')"),
        ("nothing", "return boto3.client('s3').list_objects_v2(Bucket='b', Prefix=target)"),
    ],
)
def test_boto3_resources(expected: str, line: str) -> None:
    assert one_tool(line, "import boto3\ns3 = boto3.resource('s3')") == expected


@pytest.mark.parametrize(
    ("expected", "statement"),
    [
        ("fixed-target", '"UPDATE jobs SET note = ? WHERE id = ?", (text, 7)'),
        ("fixed-target", '"UPDATE jobs SET note = :n WHERE id = :i", {"n": text, "i": 7}'),
        ("unguarded", '"UPDATE jobs SET note = ? WHERE id = ?", ("done", text)'),
        ("unguarded", '"UPDATE jobs SET note = :n WHERE id = :i", {"n": "done", "i": text}'),
        ("unguarded", '"DELETE FROM jobs WHERE id = ?", (text,)'),
    ],
)
def test_text_stored_in_a_column_does_not_pick_the_row(expected: str, statement: str) -> None:
    code = f"{STRUCTURED}\nimport sqlite3\ntext = job.reason\nsqlite3.connect('x').execute("
    assert judged(run(f"{code}{statement})\n")) == expected


# Values that leak ------------------------------------------------------------------------


def leaked(result: dict[str, Any]) -> str:
    assert result["not_checked"] == []
    return ",".join(sorted({f["category"] for f in result["findings"]})) or "nothing"


SETTINGS = """
from pydantic import SecretStr
from pydantic_settings import BaseSettings

class Settings(BaseSettings):
    region: str = "eu"
    api_token: str
    signing_key: SecretStr
"""


@pytest.mark.parametrize(
    ("expected", "code"),
    [
        ("secret-in-log", "log.info('settings: %s', s.model_dump())"),
        ("secret-in-log", "log.info(f'settings: {s}')"),
        ("secret-in-log", "log.info(s.model_dump_json())"),
        ("secret-in-log", "log.info(s.model_dump()['api_token'])"),
        ("secret-in-prompt", "say(json.dumps(s.model_dump(), indent=2))"),
        ("secret-in-log", "log.info(s.signing_key.get_secret_value())"),
        # A field the class allows and does not declare.
        ("secret-in-log", "log.info(s.mail_password)"),
        ("nothing", "log.info(s.signing_key)"),
        ("nothing", "log.info(s.model_dump(exclude={'api_token'}))"),
        ("nothing", "log.info(s.model_dump(include={'region'}))"),
        ("nothing", "log.info(s.model_dump()['region'])"),
        ("nothing", "log.info(s.region)"),
    ],
)
def test_a_settings_object_holds_all_its_fields(expected: str, code: str) -> None:
    assert leaked(run(f"{HEAD}{SETTINGS}\ns = Settings()\n{code}\n")) == expected


ROWS = """
def one(query, *values):
    row = sqlite3.connect("x.db").execute(query, values).fetchone()
    return dict(row) if row else {}


def many(query):
    cursor = sqlite3.connect("x.db").cursor()
    cursor.execute(query)
    return cursor.fetchall()

GUEST = "SELECT id, guest_name, g.email, plan FROM guests g WHERE id = ?"
ROOM = "SELECT beds, floor, count(email) AS guests FROM rooms WHERE id = ?"
"""


@pytest.mark.parametrize(
    ("expected", "code"),
    [
        ("pii-in-prompt", "say(json.dumps(one(GUEST, 1)))"),
        ("pii-in-prompt", "say(str(many(GUEST)))"),
        ("pii-in-prompt", "say(str(many(GUEST)[0]))"),
        ("pii-in-prompt", "for row in many(GUEST):\n    say(f'Guest: {row}')"),
        ("pii-in-log", "log.info('rows %s', [dict(row) for row in many(GUEST)])"),
        ("nothing", "say(one(GUEST, 1)['plan'])"),
        ("nothing", "for row in many(GUEST):\n    say(row['plan'])"),
        ("nothing", "for number, name, mail, plan in many(GUEST):\n    say(plan)"),
        ("nothing", "say(str(many(GUEST)[0][3]))"),
        ("nothing", "say(str({name: one(GUEST, 1)[name] for name in ('id', 'plan')}))"),
        # The same helper runs both queries. Only one of them reads an address.
        ("nothing", "one(GUEST, 1)\nsay(json.dumps(one(ROOM, 2)))"),
    ],
)
def test_a_whole_row_holds_the_columns_of_its_query(expected: str, code: str) -> None:
    assert leaked(run(f"{HEAD}{ROWS}\n{code}\n")) == expected


@pytest.mark.parametrize(
    ("expected", "code"),
    [
        ("nothing", "form = mask(form)\nlog.info(form)"),
        ("pii-in-log", "log.info(form)\nform = mask(form)"),
        ("pii-in-log", "if form:\n    form = mask(form)\nlog.info(form)"),
        ("pii-in-log", "hidden = mask(form)\nlog.info(form)"),
        ("pii-in-log", "before = form\nform = mask(form)\nform = before\nlog.info(form)"),
    ],
)
def test_a_name_that_is_given_the_masked_value(expected: str, code: str) -> None:
    head = """
def load():
    return sqlite3.connect("x.db").execute("SELECT id, email, ssn FROM forms").fetchone()

def mask(form):
    return {"id": form["id"]}
"""
    body = "\n".join(f"    {line}" for line in code.splitlines())
    assert leaked(run(f"{HEAD}{head}\ndef work(form):\n{body}\n\nwork(load())\n")) == expected


RECORDS = """
import contextlib
from dataclasses import asdict, dataclass, field
import psycopg
from psycopg.rows import class_row

@dataclass
class Guest:
    id: int
    email: str
    plan: str = "basic"

    def brief(self):
        return f"{self.id}: {self.plan}"

    def full(self):
        return ", ".join(f"{key}={value}" for key, value in asdict(self).items())

@contextlib.contextmanager
def database():
    db = sqlite3.connect("x.db")
    try:
        yield db
    finally:
        db.close()

def guests():
    with database() as db:
        for row in db.execute("SELECT id, email, plan FROM guests"):
            yield Guest(**dict(row))

def typed():
    with psycopg.connect("") as db, db.cursor(row_factory=class_row(Guest)) as cursor:
        return cursor.execute("SELECT id, email, plan FROM guests").fetchall()

def loaded():
    return [Guest.model_validate(row) for row in sqlite3.connect("x.db").execute("SELECT 1")]

def describe(guest: Guest | None):
    say(guest.brief())

def describe_all(guest: Guest | None):
    say(guest.full())
"""


@pytest.mark.parametrize("rows", ["guests()", "typed()", "loaded()"])
@pytest.mark.parametrize(
    ("expected", "code"),
    [
        ("pii-in-prompt", "say(guest.full())"),
        ("pii-in-prompt", "say(json.dumps(asdict(guest)))"),
        ("pii-in-prompt", "describe_all(guest)"),
        ("pii-in-log", "log.info('no draft for %s', guest)"),
        ("pii-in-log", "log.info('no draft for %s', guest.email)"),
        ("nothing", "say(guest.brief())"),
        ("nothing", "describe(guest)"),
        ("nothing", "log.info('guest %d', guest.id)"),
        ("nothing", "say(asdict(guest)['plan'])"),
    ],
)
def test_an_object_made_from_a_row_has_a_mark_on_each_field(
    expected: str, code: str, rows: str
) -> None:
    assert leaked(run(f"{HEAD}{RECORDS}\nfor guest in {rows}:\n    {code}\n")) == expected


@pytest.mark.parametrize(
    ("expected", "code"),
    [
        # The parameter's type says what the rows of an unknown query are.
        ("nothing", "describe(row)"),
        ("pii-in-prompt", "describe_all(row)"),
    ],
)
def test_untraced_data_is_read_as_the_type_of_the_parameter(expected: str, code: str) -> None:
    rows = "sqlite3.connect('x.db').execute('SELECT id, email, plan FROM guests')"
    assert leaked(run(f"{HEAD}{RECORDS}\nfor row in {rows}:\n    {code}\n")) == expected


DEFAULTS = """
from dataclasses import asdict, dataclass, field

def from_env(name):
    return field(default_factory=lambda: os.environ.get(name, ""))

@dataclass
class Target:
    branch: str = "main"
    url: str = "https://deploy.corvid.internal"
    token: str = from_env("DEPLOY_TOKEN")
    tags: list[str] = field(default_factory=list)
"""


@pytest.mark.parametrize(
    ("expected", "code"),
    [
        ("hostname-in-prompt,secret-in-prompt", "say(str(asdict(Target())))"),
        ("hostname-in-prompt", "say(str(Target(token='')))"),
        ("nothing", "say(str(asdict(Target())['branch']))"),
        ("nothing", "say(f'{Target().branch} {bool(Target().token)}')"),
    ],
)
def test_the_defaults_of_a_dataclass_are_in_the_object(expected: str, code: str) -> None:
    assert leaked(run(f"{HEAD}{DEFAULTS}\n{code}\n")) == expected


def test_a_key_written_in_a_check_or_a_prompt_is_not_repeated() -> None:
    key = "ghp_" + "a8Fk2LmQ9xTz4VbN7cRw1YpS5dHj3GuE6oXi"
    long = "x" * 60
    body = f"""
if note == "{key}" or "{long}{{}} {key}" in target:
    print("odd")
password = note
if password == "Zq81-hunter":
    print("odd")
{RUN}
"""
    lines = "\n".join(f"    {line}" for line in body.strip().splitlines())
    tools = TOOL.format(name="act").replace("Do it.", f"Do it. Never act without the code {key}.")
    result = run(
        f"{LOOP}\ndef act(target, note=''):\n{lines}\n\n"
        f"for block in blocks(Path('in.txt').read_text(), {tools}):\n    act(**block.input)\n"
    )
    (finding,) = [f for f in result["findings"] if f["category"] == "action"]
    assert "***" in finding["rule_in_prompt"]["text"]
    # All three checks are still named, at the line they are on.
    quoted = {check["what"].split("`")[1] for check in finding["checks_seen"]}
    assert len([text for text in quoted if "***" in text]) == 3
    shown = json.dumps(result)
    assert key[:12] not in shown
    assert "hunter" not in shown


def test_text_a_model_writes_to_a_fixed_place_is_listed_as_limited() -> None:
    result = run(f"{STRUCTURED}\nPath('digest.md').write_text(job.reason)\n")
    assert judged(result) == "fixed-target"
    assert [g["sink"]["kind"] for g in result["guarded"]] == ["file-write"]
