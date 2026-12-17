"""SQLAlchemy: rows as objects of a project class, and what changes them."""

from __future__ import annotations

from textwrap import dedent
from typing import Any

import pytest

from agent_capability_scanner.core.scan import scan

MODELS = """
from sqlalchemy import Column, ForeignKey, Integer, String, create_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column
from sqlalchemy.orm import relationship, sessionmaker

class Base(DeclarativeBase):
    pass

class Reader(Base):
    __tablename__ = "readers"
    id: Mapped[int] = mapped_column(primary_key=True)
    phone: Mapped[str]
    level: Mapped[str] = mapped_column(default="basic")
    note: Mapped[str | None]
    loans: Mapped[list["Loan"]] = relationship(back_populates="reader")

    def label(self):
        return f"reader {self.id}, {self.level}"

class Loan(Base):
    __tablename__ = "loans"
    id: Mapped[int] = mapped_column(primary_key=True)
    reader_id: Mapped[int] = mapped_column(ForeignKey("readers.id"))
    title: Mapped[str]
    closed: Mapped[bool] = mapped_column(default=False)
    reader: Mapped["Reader"] = relationship(back_populates="loans")

engine = create_engine("sqlite:///library.db")
SessionLocal = sessionmaker(engine)
"""
TOOL = """
from mcp.server import MCPServer
from sqlalchemy import delete, insert, select, update
from sqlalchemy.orm import Session
from models import *
mcp = MCPServer("library")
db = SessionLocal()
NEXT = 7

@mcp.tool()
def act(number: int, text: str) -> str:
"""


def scanned(code: str, models: str = MODELS) -> dict[str, Any]:
    return scan({"models.py": models, "app.py": code})


def tool(body: str, models: str = MODELS, head: str = "") -> dict[str, Any]:
    start = TOOL.replace("NEXT = 7\n", "NEXT = 7\n" + dedent(head))
    return scanned(start + "".join(f"    {line}\n" for line in body.splitlines()), models)


def found(result: dict[str, Any]) -> list[tuple[str, str]]:
    return [(f["category"], f["sink"]["kind"]) for f in result["findings"]]


# Writes ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "body",
    [
        # A row the model picks: every way to get it, every way to change it
        "reader = db.get(Reader, number)\nreader.level = 'gold'",
        "reader = db.get(Reader, number)\nreader.id += 1",
        "reader = db.get(Reader, number)\nsetattr(reader, 'level', 'gold')",
        "db.delete(db.get(Reader, number))",
        "db.get(Loan, number).reader.level = 'gold'",
        "for loan in db.get(Reader, number).loans:\n    loan.closed = True",
        "reader = db.scalars(select(Reader).where(Reader.id == number)).one()\nreader.level = 'x'",
        "reader = db.scalar(select(Reader).filter_by(id=number))\nreader.level = 'x'",
        "stmt = select(Reader)\nstmt = stmt.where(Reader.id.in_([number])).limit(1)\n"
        "for (reader,) in db.execute(stmt):\n    reader.level = 'x'",
        "row = db.execute(select(Reader, Loan).join(Loan).where(Loan.id == number)).first()\n"
        "row.Loan.closed = True",
        "db.execute(select(Loan).where(Loan.id == number)).scalar_one().closed = True",
        "db.query(Reader).filter(Reader.id == number).first().level = 'x'",
        "for reader in db.query(Reader).filter_by(id=number):\n    reader.level = 'x'",
        "db.query(Reader).get(number).level = 'x'",
        "with Session(engine) as own, own.begin():\n    own.get(Reader, number).level = 'x'",
        "with SessionLocal.begin() as own:\n    own.get(Reader, number).level = 'x'",
        # Statements
        "db.execute(delete(Reader).where(Reader.id == number))",
        "db.execute(update(Reader).where(Reader.id == number).values(level='x'))",
        "db.execute(update(Reader), [{'id': number, 'level': 'x'}])",
        "db.query(Reader).filter(Reader.id == number).delete()",
        "db.query(Reader).filter_by(id=number).update({'level': 'x'})",
        "with engine.begin() as con:\n    con.execute(delete(Reader).where(Reader.id == number))",
        # The code picks the row, the model what is stored
        "db.get(Reader, NEXT).level = number",
        "db.execute(update(Reader).where(Reader.id == NEXT).values(level=number))",
        # New rows
        "db.add(Reader(level=number))",
        "reader = Reader()\nreader.level = number\ndb.add_all([reader])",
        "db.merge(Reader(id=number, level='x'))",
        "db.execute(insert(Reader).values(level=number))",
        "db.execute(insert(Reader), [{'level': number}])",
        "db.get(Reader, NEXT).loans.append(Loan(id=number))",
    ],
)
def test_the_model_changes_a_row(body: str) -> None:
    result = tool(body)
    assert found(result) == [("action", "database-write")]
    assert result["not_checked"] == []


@pytest.mark.parametrize(
    "body",
    [
        # The code picks the row and the value
        "db.get(Reader, NEXT).level = 'x'",
        "db.delete(db.get(Reader, NEXT))",
        "db.execute(delete(Reader).where(Reader.id == NEXT))",
        "db.add(Reader(level='x'))",
        # The model writes text into a row the code picks
        "db.get(Reader, NEXT).note = text",
        "db.execute(update(Reader).where(Reader.id == NEXT).values(note=text))",
        "db.add(Reader(note=text))",
        # The code checks which row it is
        "if number not in (1, 2):\n    return 'no'\ndb.get(Reader, number).level = 'x'",
        "if number != NEXT:\n    return 'no'\ndb.delete(db.get(Reader, number))",
    ],
)
def test_the_code_limits_the_change(body: str) -> None:
    result = tool(body)
    assert result["findings"] == []
    assert result["guarded"] != []
    assert result["not_checked"] == []


@pytest.mark.parametrize(
    "change",
    [
        "loan.closed = True",
        "loan.id += 1",
        "loan.closed, seen = True, 3",
        "setattr(loan, 'closed', True)",
        "db.delete(loan)",
        "loan.reader.loans.remove(loan)",
    ],
)
def test_a_check_counts_for_every_way_to_change_a_row(change: str) -> None:
    start = "loan = db.get(Loan, number)\n"
    assert found(tool(start + change)) == [("action", "database-write")]
    limited = tool("if number not in (1, 2):\n    return 'no'\n" + start + change)
    assert limited["findings"] == []
    assert limited["guarded"] != []
    assert limited["not_checked"] == []
    # The same answer as for a lookup with plain SQL: who the row belongs to is compared with
    # something, and whether that is the right thing is not known.
    owner = tool(start + "if loan.reader_id != NEXT:\n    return 'no'\n" + change)
    assert owner["findings"] == []
    [entry] = owner["not_checked"]
    assert "`loan.reader_id != NEXT` depends on what a lookup returns" in entry["reason"]


def test_the_model_picks_the_column() -> None:
    changed = tool("setattr(db.get(Reader, NEXT), text, 'x')")
    assert found(changed) == [("action", "database-write")]
    limited = "if text not in ('level', 'note'):\n    return 'no'\n"
    assert tool(limited + "setattr(db.get(Reader, NEXT), text, 'x')")["findings"] == []


@pytest.mark.parametrize(
    "body",
    [
        # Nothing is changed
        "reader = db.get(Reader, number)\nreturn reader.level",
        "return db.get(Reader, number).label()",
        "loans = db.scalars(select(Loan).where(Loan.reader_id == number)).all()\n"
        "return ', '.join(loan.title for loan in loans)",
        "return str(db.query(Reader).filter(Reader.id == number).count())",
        "db.get(Reader, number)\ndb.commit()\ndb.rollback()",
        # An object that never gets to the database
        "reader = Reader(id=number)\nreader.level = text\nreturn reader.level",
    ],
)
def test_reading_changes_nothing(body: str) -> None:
    result = tool(body)
    assert result["findings"] == []
    assert result["guarded"] == []
    assert result["not_checked"] == []


def test_one_helper_for_two_tools() -> None:
    """What one tool asks the helper for is not what the other one does."""
    code = """
from mcp.server import MCPServer
from models import *
mcp = MCPServer("library")

def load(key):
    with SessionLocal() as session:
        return session.get(Reader, key)

@mcp.tool()
def upgrade() -> None:
    load(7).level = "gold"

@mcp.tool()
def show(number: int) -> str:
    return load(number).level
"""
    result = scanned(code)
    assert result["findings"] == []
    more = code + "\n@mcp.tool()\ndef block(number: int) -> None:\n    load(number).level = 'x'\n"
    assert [f["tool"] for f in scanned(more)["findings"]] == ["block"]


def test_the_effect_is_where_the_attribute_is_set() -> None:
    result = tool("reader = db.get(Reader, number)\nreader.level = 'gold'")
    [finding] = result["findings"]
    line = (TOOL + "    reader = ...\n    reader.level = ...\n").splitlines()
    assert "reader.level" in line[finding["sink"]["line"] - 1]
    assert finding["model_controls"] == {"row": ["number"]}


# Other ways to write the same ------------------------------------------------------------

OLD_STYLE = """
from sqlalchemy import Column, ForeignKey, Integer, String, create_engine
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import backref, relationship, scoped_session, sessionmaker
Base = declarative_base()
class Reader(Base):
    __tablename__ = "readers"
    id = Column(Integer, primary_key=True)
    phone = Column(String(20))
    level = Column(String, default="basic")
    loans = relationship("Loan", backref="reader")
class Loan(Base):
    __tablename__ = "loans"
    id = Column(Integer, primary_key=True)
    title = Column(String)
    reader_id = Column(Integer, ForeignKey("readers.id"))
SessionLocal = scoped_session(sessionmaker(bind=create_engine("sqlite:///l.db")))
"""
FLASK = """
from flask import Flask
from flask_sqlalchemy import SQLAlchemy
base = SQLAlchemy(Flask("x"))
SessionLocal = lambda: base.session
class Reader(base.Model):
    id = base.Column(base.Integer, primary_key=True)
    phone = base.Column(base.String(20))
    level = base.Column(base.String(20))
    loans = base.relationship("Loan", back_populates="reader")
class Loan(base.Model):
    id = base.Column(base.Integer, primary_key=True)
    title = base.Column(base.String(80))
    reader = base.relationship("Reader", back_populates="loans")
"""
SQLMODEL = """
from sqlmodel import Field, Relationship, Session, SQLModel, create_engine
class Reader(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    phone: str
    level: str = "basic"
    loans: list["Loan"] = Relationship(back_populates="reader")
class Loan(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    title: str
    reader_id: int | None = Field(default=None, foreign_key="reader.id")
    reader: Reader | None = Relationship(back_populates="loans")
def SessionLocal():
    return Session(create_engine("sqlite:///l.db"))
"""


@pytest.mark.parametrize("models", [OLD_STYLE, FLASK, SQLMODEL])
def test_other_ways_to_declare_the_classes(models: str) -> None:
    changed = tool("db.get(Loan, number).reader.level = 'x'", models)
    assert found(changed) == [("action", "database-write")]
    leaked = tool("return db.get(Loan, number).reader.phone", models)
    assert found(leaked) == [("pii-in-prompt", "prompt")]
    for clean in ("db.get(Loan, 7).reader.level = 'x'", "return db.get(Loan, number).title"):
        result = tool(clean, models)
        assert result["findings"] == []
        assert result["not_checked"] == []


def test_the_query_of_a_flask_class() -> None:
    assert found(tool("Reader.query.get_or_404(number).level = 'x'", FLASK)) == [
        ("action", "database-write")
    ]
    assert found(tool("return Reader.query.filter_by(id=number).first().phone", FLASK)) == [
        ("pii-in-prompt", "prompt")
    ]
    assert tool("return Reader.query.filter_by(id=number).first().level", FLASK)["findings"] == []


def test_pages_of_a_flask_query() -> None:
    page = "page = Reader.query.filter_by(level='x').paginate(page=number, per_page=5)\n"
    show = "return ' '.join(r.{} for r in page.items)"
    assert found(tool(page + show.format("phone"), FLASK)) == [("pii-in-prompt", "prompt")]
    assert tool(page + show.format("level"), FLASK)["findings"] == []


def test_exec_of_sqlmodel() -> None:
    body = "for r in db.exec(select(Reader).where(Reader.id == number)):\n    r.level = 'x'"
    assert found(tool(body, SQLMODEL)) == [("action", "database-write")]
    whole = "return db.exec(select(Reader)).first().model_dump()"
    assert found(tool(whole, SQLMODEL)) == [("pii-in-prompt", "prompt")]


def test_async_sessions() -> None:
    code = """
from mcp.server import MCPServer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from models import Loan, Reader
make = async_sessionmaker(create_async_engine("sqlite+aiosqlite:///l.db"))
mcp = MCPServer("library")

@mcp.tool()
async def close(number: int) -> None:
    async with make() as session, session.begin():
        loan = (await session.execute(select(Loan).where(Loan.id == number))).scalar_one()
        loan.closed = True

@mcp.tool()
async def phones() -> str:
    async with make() as session:
        found = await session.scalars(select(Reader))
        return ", ".join(reader.phone for reader in found)

@mcp.tool()
async def titles() -> str:
    async with make() as session:
        found = await session.scalars(select(Loan))
        return ", ".join(loan.title for loan in found)
"""
    result = scanned(code)
    assert [(f["category"], f["sink"]["function"]) for f in result["findings"]] == [
        ("action", "close"),
        ("pii-in-prompt", "phones"),
    ]


def test_tables_without_classes() -> None:
    models = """
from sqlalchemy import Column, Integer, MetaData, String, Table, create_engine
meta = MetaData()
readers = Table(
    "readers", meta, Column("id", Integer), Column("phone", String), Column("level", String)
)
SessionLocal = create_engine("sqlite:///l.db").connect
"""
    write = [("action", "database-write")]
    assert (
        found(tool("db.execute(readers.delete().where(readers.c.id == number))", models)) == write
    )
    assert found(tool("db.execute(delete(readers).where(readers.c.id == number))", models)) == write
    assert tool("db.execute(delete(readers).where(readers.c.id == NEXT))", models)["findings"] == []
    leak = [("pii-in-prompt", "prompt")]
    assert found(tool("return str(db.execute(select(readers)).all())", models)) == leak
    assert found(tool("return db.execute(select(readers)).first().phone", models)) == leak
    assert found(tool("return str(db.execute(select(readers.c.phone)).all())", models)) == leak
    for clean in (
        "return str(db.execute(select(readers.c.level)).all())",
        "return db.execute(select(readers)).first().level",
    ):
        assert tool(clean, models)["findings"] == []


def test_text_in_a_session() -> None:
    head = "from sqlalchemy import text as sql\n"
    write = tool("db.execute(sql('DELETE FROM loans WHERE id = :n'), {'n': number})", head=head)
    assert found(write) == [("action", "database-write")]
    read = tool("return str(db.execute(sql('SELECT phone FROM readers')).all())", head=head)
    assert found(read) == [("pii-in-prompt", "prompt")]
    clean = tool("return str(db.execute(sql('SELECT level FROM readers')).all())", head=head)
    assert found(clean) == []


UPSERT = """
from sqlalchemy.dialects.postgresql import insert as upsert
from sqlalchemy.orm import aliased
from somewhere import current
"""


@pytest.mark.parametrize(
    ("body", "changed"),
    [
        (
            "new = upsert(Reader).values(id={}, level='x')\n"
            "db.execute(new.on_conflict_do_update(index_elements=['id'], set_={{'level': 'x'}}))",
            True,
        ),
        (
            "new = upsert(Reader).values({{'id': {}, 'level': 'x'}})\n"
            "db.execute(new.on_conflict_do_update(index_elements=['id'], set_={{'level': 'x'}}))",
            True,
        ),
        ("db.execute(insert(Reader).returning(Reader.id), [{{'level': {}}}])", True),
        ("db.bulk_insert_mappings(Reader, [{{'level': {}}}])", True),
        (
            "other = aliased(Reader)\ndb.scalars(select(other).where(other.id == {})).one().id = 1",
            True,
        ),
        (
            "open_loans = select(Loan.id).where(Loan.reader_id == {})\n"
            "db.execute(delete(Loan).where(Loan.id.in_(open_loans)))",
            True,
        ),
        ("engine.connect().execute('DELETE FROM loans WHERE id = ?', ({},))", True),
        ("current().query(Reader).filter_by(id={}).delete()", True),
        ("current().delete(db.get(Reader, {}))", True),
        ("current().add(Reader(level={}))", True),
        ("current().merge(Reader(id={}))", True),
        ("current().execute(delete(Reader).where(Reader.id == {}))", True),
        # These only read
        (
            "db.execute(select(Loan.id).where(Loan.id.in_(select(Loan.id).where(Loan.id == {}))))",
            False,
        ),
        ("db.query(Reader).filter_by(id={}).order_by(Reader.id).all()", False),
    ],
)
def test_more_ways_to_change_a_row(body: str, changed: bool) -> None:
    result = tool(body.format("number"), head=UPSERT)
    assert found(result) == ([("action", "database-write")] if changed else [])
    assert tool(body.format("3"), head=UPSERT)["findings"] == []


def test_text_that_is_written_over_a_row_the_code_picks() -> None:
    body = (
        "new = upsert(Reader).values(id=NEXT, note=text)\n"
        "db.execute(new.on_conflict_do_update(index_elements=['id'], set_={'note': text}))"
    )
    assert tool(body, head=UPSERT)["findings"] == []
    picked = tool(body.replace("id=NEXT", "id=number"), head=UPSERT)
    assert picked["findings"][0]["model_controls"]["row"] == ["number"]


def test_what_a_change_returns() -> None:
    body = "return str(db.execute(update(Reader).values(level='x').returning(Reader.{})).all())"
    assert found(tool(body.format("phone"))) == [("pii-in-prompt", "prompt")]
    assert tool(body.format("level"))["findings"] == []


SQL = "from sqlalchemy import and_, text as sql\n"


@pytest.mark.parametrize(
    "body",
    [
        "db.execute(sql(text))",
        "db.execute(sql(text).bindparams(n=3))",
        "db.scalars(select(Reader).from_statement(sql(text)))",
        "db.query(Reader).from_statement(sql(text)).all()",
        "db.execute(sql(f'DELETE FROM readers WHERE {text}'))",
    ],
)
def test_the_model_writes_the_statement(body: str) -> None:
    result = tool(body, head=SQL)
    assert found(result) == [("action", "database-write")]
    assert result["findings"][0]["model_controls"] == {"sql": ["text"]}


@pytest.mark.parametrize(
    "where",
    ["sql(f'id = {number}')", "and_(Reader.level == 'x', sql('id = :n').bindparams(n=number))"],
)
def test_the_model_writes_a_part_of_a_condition(where: str) -> None:
    assert found(tool(f"db.execute(delete(Reader).where({where}))", head=SQL)) == [
        ("action", "database-write")
    ]
    assert tool(f"db.execute(select(Reader.id).where({where}))", head=SQL)["findings"] == []


@pytest.mark.parametrize(
    "body",
    [
        # As in plain SQL: text that starts with SELECT changes nothing
        "db.execute(sql(f\"SELECT id FROM readers WHERE note = '{text}'\"))",
        "db.execute(select(Reader.id).where(sql('note = :n')), {'n': text})",
        "db.execute(select(Reader.id).where(sql('note = :n').bindparams(n=text)))",
        "db.execute(select(Reader.id).where(Reader.note == text).order_by(sql('id DESC')))",
        "db.execute(sql('SELECT id FROM readers WHERE note = :n').bindparams(n=text))",
        "db.execute(sql('SELECT id FROM readers WHERE note = :n'), {'n': text})",
        "db.query(Reader).filter(sql('note = :n')).params(n=text).first()",
    ],
)
def test_a_statement_that_only_reads(body: str) -> None:
    result = tool(body, head=SQL)
    assert result["findings"] == []
    assert result["not_checked"] == []


def test_a_value_bound_to_a_statement() -> None:
    body = "db.execute(sql('DELETE FROM loans WHERE id = :n').bindparams(n=number))"
    assert found(tool(body, head=SQL)) == [("action", "database-write")]
    assert tool(body.replace("n=number", "n=3"), head=SQL)["findings"] == []
    query = "db.query(Loan).filter(sql('id = :n')).params(n=number).delete()"
    assert found(tool(query, head=SQL)) == [("action", "database-write")]
    assert tool(query.replace("n=number", "n=3"), head=SQL)["findings"] == []


def test_a_column_that_is_named_in_text() -> None:
    body = "return str(db.execute(select(sql('phone')).select_from(sql('readers'))).all())"
    assert found(tool(body, head=SQL)) == [("pii-in-prompt", "prompt")]
    clean = tool(body.replace("phone", "level"), head=SQL)
    assert clean["findings"] == []
    assert clean["not_checked"] == []


@pytest.mark.parametrize(
    ("body", "changed"),
    [
        ("db.merge(Reader(id=number, note='x'))", True),
        ("db.merge(Reader(id=NEXT, level=number))", True),
        ("db.merge(Reader(id=NEXT, note=text))", False),
        ("db.execute(update(Reader), [{'id': NEXT, 'level': number}])", True),
        ("db.execute(update(Reader), [{'id': NEXT, 'note': text}])", False),
        ("db.bulk_update_mappings(Reader, [{'id': number, 'note': 'x'}])", True),
        ("db.bulk_update_mappings(Reader, [{'id': NEXT, 'note': text}])", False),
    ],
)
def test_the_key_picks_the_row_that_is_written_over(body: str, changed: bool) -> None:
    result = tool(body)
    assert found(result) == ([("action", "database-write")] if changed else [])
    assert result["not_checked"] == []


# Leaks -----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("body", "leaks"),
    [
        ("return db.get(Reader, number).phone", True),
        ("return db.get(Loan, number).reader.phone", True),
        ("return db.execute(select(Reader.phone, Reader.level)).first().phone", True),
        ("return str(db.execute(select(Reader.phone, Reader.level)).all())", True),
        ("return str(db.scalars(select(Reader.phone)).all())", True),
        ("return str([dict(r) for r in db.execute(select(Reader.phone)).mappings()])", True),
        ("return ' '.join(p for level, p in db.execute(select(Reader.level, Reader.phone)))", True),
        ("return ' '.join(p for p, in db.query(Reader.phone))", True),
        ("return str(db.execute(select(Reader.phone.label('contact'))).all())", True),
        ("return str([r._asdict() for r in db.execute(select(Reader.phone))])", True),
        ("return str(db.execute(select(Reader.phone)).first()._tuple())", True),
        ("return db.execute(select(Reader.phone)).first()._asdict()['phone']", True),
        ("return str([r._asdict() for r in db.execute(select(Reader.level))])", False),
        ("return db.execute(select(Reader.phone, Reader.id)).first()._asdict()['id']", False),
        ("return str(vars(db.get(Reader, number)))", True),
        ("return str(db.get(Reader, number).__dict__)", True),
        ("return str(vars(db.get(Loan, number)))", False),
        ("return str(db.get(Loan, number).__dict__)", False),
        ("return db.get(Reader, number).level", False),
        ("return db.get(Loan, number).reader.level", False),
        ("return db.execute(select(Reader.phone, Reader.level)).first().level", False),
        ("return db.execute(select(Reader.phone, Reader.level)).first()[1]", False),
        ("return str(db.scalars(select(Reader.level)).all())", False),
        (
            "return ' '.join(level for level, p in db.execute(select(Reader.level, Reader.phone)))",
            False,
        ),
        ("return db.execute(select(Reader.phone, Reader.level)).mappings().one()['level']", False),
        # Shown as `<models.Reader object at 0x...>`
        ("return f'updated {db.get(Reader, number)}'", False),
    ],
)
def test_personal_columns_in_a_prompt(body: str, leaks: bool) -> None:
    result = tool(body)
    assert found(result) == ([("pii-in-prompt", "prompt")] if leaks else [])
    assert result["not_checked"] == []


def test_an_attribute_that_is_worked_out() -> None:
    models = MODELS.replace(
        "    def label(self):",
        """    @hybrid_property
    def contact(self):
        return self.phone

    @property
    def short(self):
        return self.level[:1]

    def label(self):""",
    ).replace("\nclass Base", "from sqlalchemy.ext.hybrid import hybrid_property\n\nclass Base", 1)
    assert found(tool("return db.get(Reader, number).contact", models)) == [
        ("pii-in-prompt", "prompt")
    ]
    assert tool("return db.get(Reader, number).short", models)["findings"] == []


def test_pay_is_judged_with_the_name_of_the_class() -> None:
    models = (
        MODELS
        + """
class Payslip(Base):
    __tablename__ = "payslips"
    id: Mapped[int] = mapped_column(primary_key=True)
    net: Mapped[int]

class Shipment(Base):
    __tablename__ = "shipments"
    id: Mapped[int] = mapped_column(primary_key=True)
    net: Mapped[int]

class Vacancy(Base):
    __tablename__ = "vacancies"
    id: Mapped[int] = mapped_column(primary_key=True)
    salary: Mapped[int]
"""
    )
    assert found(tool("return str(db.get(Payslip, number).net)", models)) == [
        ("pii-in-prompt", "prompt")
    ]
    assert tool("return str(db.get(Shipment, number).net)", models)["findings"] == []
    assert tool("item = db.get(Vacancy, number)\nreturn str(item.salary)", models)["findings"] == []


def test_rows_are_text_from_outside() -> None:
    code = """
import smtplib
from anthropic import Anthropic
from sqlalchemy import select
from models import Loan, SessionLocal

def main():
    with SessionLocal() as session:
        for loan in session.scalars(select(Loan)):
            reply = Anthropic().messages.create(model="m", max_tokens=9, messages=[
                {"role": "user", "content": loan.title}
            ])
            smtplib.SMTP("x").sendmail("a@example.com", [reply.content[0].text], "hello")
main()
"""
    [finding] = scanned(code)["findings"]
    assert finding["sources"][0]["kind"] == "database"
    assert finding["sources"][0]["api"] == "sqlalchemy.Session.scalars"


# What cannot be followed -----------------------------------------------------------------


def test_a_session_that_nobody_passes() -> None:
    code = """
from mcp.server import MCPServer
from models import Reader
from somewhere import current
mcp = MCPServer("library")

@mcp.tool()
def block(number: int) -> None:
    current().get(Reader, number).level = "none"
"""
    assert found(scanned(code)) == [("action", "database-write")]


@pytest.mark.parametrize(
    "models",
    [
        """
from sqlalchemy import create_engine
from sqlalchemy.ext.automap import automap_base
from sqlalchemy.orm import sessionmaker
engine = create_engine("sqlite:///l.db")
Base = automap_base()
Base.prepare(autoload_with=engine)
Reader = Base.classes.readers
SessionLocal = sessionmaker(engine)
""",
        """
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from library_models import Reader
SessionLocal = sessionmaker(create_engine("sqlite:///l.db"))
""",
    ],
)
def test_rows_of_a_class_that_is_not_in_the_project(models: str) -> None:
    result = tool("db.get(Reader, number).level = 'x'", models)
    reasons = [entry["reason"] for entry in result["not_checked"]]
    assert any("the class of these database rows" in reason for reason in reasons)


@pytest.mark.parametrize(
    "body",
    [
        "db.execute(nowhere)",
        "db.add(nowhere)",
        "db.delete(nowhere)",
        "db.merge(nowhere)",
        "db.get(nowhere, number)",
    ],
)
def test_something_that_is_not_known_goes_to_the_session(body: str) -> None:
    result = tool(body)
    assert result["findings"] == []
    assert result["guarded"] == []
    assert len(result["not_checked"]) == 1


def test_a_helper_that_no_tool_uses() -> None:
    code = TOOL + "    return 'x'\n\ndef save(session: Session, thing):\n    session.add(thing)\n"
    assert scanned(code)["not_checked"] == []


def test_a_method_of_the_session_that_is_not_known() -> None:
    result = tool("db.some_new_method(number)")
    reasons = [entry["reason"] for entry in result["not_checked"]]
    assert reasons == ["a tool calls sqlalchemy, which is not analyzed"]
    unused = (
        TOOL + "    return 'x'\n\ndef check(session: Session):\n    session.some_new_method(3)\n"
    )
    assert scanned(unused)["not_checked"] == []


# Code that must not stop the scan ---------------------------------------------------------


@pytest.mark.parametrize(
    "body",
    [
        "return str(db.execute(select(Reader.phone.label('a|b|c'))).first())",
        "return str(db.execute(select(Reader.phone.label(text))).first())",
        "return str(db.execute(select()).all())",
        "return str(db.execute().all())",
        "return str(db.query().all())",
        "db.get()",
        "db.add()\ndb.delete()\ndb.merge()\ndb.run_sync()",
        "return str(db.execute(select(select(Reader).subquery())).all())",
        "return str(Reader.loans.any(Loan.id == number))",
        "return str(Reader.phone.property.columns[0].type)",
        "setattr(db.get(Reader, NEXT), 'level')",
        "for row in db.execute(select(Reader.id, Loan)).partitions(5):\n    str(row)",
    ],
)
def test_unusual_calls(body: str) -> None:
    tool(body)


def test_classes_that_lead_to_themselves() -> None:
    models = """
from sqlalchemy.orm import DeclarativeBase, Mapped, relationship, sessionmaker
class Base(DeclarativeBase):
    pass
class Reader(Base):
    __tablename__ = "readers"
    id: Mapped[int]
    phone: Mapped[str]
    parent: Mapped["Reader"] = relationship()
    children: Mapped[list["Reader"]] = relationship()
    broken: Mapped["1 +"] = relationship("No such class")
SessionLocal = sessionmaker()
"""
    body = "reader = db.get(Reader, number)\nwhile reader.parent:\n    reader = reader.parent\n"
    assert found(tool(body + "return reader.phone", models)) == [("pii-in-prompt", "prompt")]
    assert found(tool(body + "return str(reader.id)", models)) == []
    assert found(tool(body + "reader.children[0].id = 3", models)) == [("action", "database-write")]
