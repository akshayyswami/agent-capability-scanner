"""Data from sources into model contexts, and model output into side effects."""

from __future__ import annotations

from harness.graph_view import scan


def test_untrusted_data_crosses_three_modules_and_a_dataclass() -> None:
    view = scan(
        {
            "app/__init__.py": "from app.agent import answer\n",
            "app/fetch.py": """
                import httpx

                def page(url):
                    return httpx.get(url).text
            """,
            "app/shape.py": """
                from dataclasses import dataclass
                from .fetch import page

                @dataclass
                class Note:
                    title: str
                    body: str

                def note_for(url):
                    return Note(title="page", body=page(url))
            """,
            "app/agent.py": """
                from anthropic import Anthropic as Claude
                from app import shape

                def prompt_for(note):
                    return f"Summarize {note.title}: {note.body}"

                def answer(url):
                    client = Claude()
                    text = prompt_for(shape.note_for(url))
                    return client.messages.create(
                        model="m", max_tokens=10, messages=[{"role": "user", "content": text}]
                    )
            """,
            "main.py": """
                from app import answer

                answer("https://example.org/news")
            """,
        }
    )
    assert view.contexts == {"app/agent.py:answer:anthropic.messages.create"}
    assert view.edges("flows-into") == {
        ("app/fetch.py:page:web", "app/agent.py:answer:anthropic.messages.create")
    }
    assert view.reasons == []


def test_one_helper_with_two_callers_keeps_their_data_apart() -> None:
    view = scan(
        {
            "agent.py": """
                import openai

                def ask(client, text):
                    return client.chat.completions.create(
                        model="m", messages=[{"role": "user", "content": text}]
                    )

                def safe(client):
                    return ask(client, "What day is it?")

                def risky(client):
                    return ask(client, open("inbox.txt").read())

                def main():
                    client = openai.OpenAI()
                    safe(client)
                    risky(client)
            """
        }
    )
    assert view.edges("flows-into") == {
        ("agent.py:risky:file", "agent.py:ask:openai.chat.completions.create")
    }


def test_async_clients_and_the_responses_api() -> None:
    view = scan(
        {
            "agent.py": """
                import asyncio
                import sys
                import openai as oa

                async def main():
                    client = oa.AsyncOpenAI()
                    result = await client.responses.create(model="m", input=sys.argv[1])
                    print(result.output_text)

                asyncio.run(main())
            """
        }
    )
    assert view.contexts == {"agent.py:main:openai.responses.create"}
    assert view.edges("flows-into") == {
        ("agent.py:main:user-input", "agent.py:main:openai.responses.create")
    }


def test_fastmcp_tools_are_offered_by_the_server() -> None:
    view = scan(
        {
            "server.py": """
                from pathlib import Path
                from mcp.server.fastmcp import FastMCP

                mcp = FastMCP("notes")

                @mcp.tool()
                def save_note(name: str, text: str) -> str:
                    Path("notes", name).write_text(text)
                    return "saved"

                @mcp.resource("notes://{name}")
                def read_note(name: str) -> str:
                    return Path("notes", name).read_text()

                if __name__ == "__main__":
                    mcp.run()
            """
        }
    )
    assert view.contexts == {"server.py:<module>:mcp.server"}
    assert view.tools == {"save_note"}
    edge = view.edge("does", "save_note", "server.py:save_note:file-write")
    assert edge["model_controlled"] == ["data", "path"]


def test_model_output_straight_into_a_shell_is_a_drives_edge() -> None:
    view = scan(
        {
            "agent.py": """
                import subprocess
                from anthropic import Anthropic

                def fix(error):
                    reply = Anthropic().messages.create(
                        model="m", max_tokens=200,
                        messages=[{"role": "user", "content": f"Command to fix: {error}"}],
                    )
                    command = reply.content[0].text
                    subprocess.run(command, shell=True)
            """
        }
    )
    edge = view.edge("drives", "agent.py:fix:anthropic.messages.create", "agent.py:fix:shell")
    assert edge["model_controlled"] == ["args"]
    # The command always runs: the model sets what it is, not whether it happens.
    assert edge["model_decides"] is False


def test_a_branch_on_the_reply_decides_a_fixed_delete() -> None:
    view = scan(
        {
            "agent.py": """
                import os
                from openai import OpenAI

                def tidy(client: OpenAI) -> None:
                    reply = client.chat.completions.create(
                        model="m", messages=[{"role": "user", "content": "Delete the cache?"}]
                    )
                    if reply.choices[0].message.content.strip() == "yes":
                        os.remove("/tmp/cache.db")
            """
        }
    )
    edge = view.edge(
        "drives", "agent.py:tidy:openai.chat.completions.create", "agent.py:tidy:file-delete"
    )
    assert edge["model_controlled"] == []
    assert edge["model_decides"] is True


def test_an_agent_with_no_side_effects_has_none() -> None:
    view = scan(
        {
            "agent.py": """
                from langchain_anthropic import ChatAnthropic

                def summarize(text):
                    return ChatAnthropic(model="m").invoke(f"Summarize: {text}").content

                if __name__ == "__main__":
                    print(summarize(input("Text: ")))
            """
        }
    )
    assert view.contexts == {"agent.py:summarize:langchain.chat_model.invoke"}
    assert view.effects == set()
    assert view.edges("flows-into") == {
        ("agent.py:<module>:user-input", "agent.py:summarize:langchain.chat_model.invoke")
    }


def test_a_langgraph_react_agent_with_tool_functions() -> None:
    view = scan(
        {
            "agent.py": """
                import sqlite3
                from langchain_core.tools import tool
                from langchain_openai import ChatOpenAI
                from langgraph.prebuilt import create_react_agent

                DB = sqlite3.connect("shop.db")

                @tool
                def cancel_order(order_id: str) -> str:
                    \"\"\"Cancel an order.\"\"\"
                    DB.execute("UPDATE orders SET state = 'cancelled' WHERE id = ?", (order_id,))
                    return "ok"

                @tool
                def find_order(order_id: str) -> str:
                    \"\"\"Look up an order.\"\"\"
                    rows = DB.execute("SELECT * FROM orders WHERE id = ?", (order_id,))
                    return str(rows.fetchone())

                agent = create_react_agent(ChatOpenAI(model="m"), [cancel_order, find_order])
                agent.invoke({"messages": [("user", open("ticket.txt").read())]})
            """
        }
    )
    context = "agent.py:<module>:langgraph.create_react_agent"
    assert view.contexts == {context}
    assert view.tools == {"cancel_order", "find_order"}
    edge = view.edge("does", "cancel_order", "agent.py:cancel_order:database-write")
    assert edge["model_controlled"] == ["parameters"]
    assert ("agent.py:find_order:database", "find_order") in view.edges("read-by")
    assert ("agent.py:<module>:file", context) in view.edges("flows-into")


def test_rows_unpacked_into_a_dataclass_keep_their_origin() -> None:
    view = scan(
        {
            "agent.py": """
                import sqlite3
                from dataclasses import dataclass
                from anthropic import Anthropic

                @dataclass
                class Base:
                    id: int

                @dataclass
                class Ticket(Base):
                    body: str

                def tickets():
                    rows = sqlite3.connect("t.db").execute("SELECT id, body FROM t").fetchall()
                    return [Ticket(*row) for row in rows]

                def summarize(ticket):
                    return Anthropic().messages.create(
                        model="m", max_tokens=10,
                        messages=[{"role": "user", "content": ticket.body}],
                    )

                for ticket in tickets():
                    summarize(ticket)
            """
        }
    )
    assert view.edges("flows-into") == {
        ("agent.py:tickets:database", "agent.py:summarize:anthropic.messages.create")
    }


def test_a_value_written_with_nonlocal_is_seen_by_the_outer_function() -> None:
    view = scan(
        {
            "agent.py": """
                from anthropic import Anthropic

                def run():
                    text = ""

                    def load():
                        nonlocal text
                        text = open("inbox.txt").read()

                    load()
                    return Anthropic().messages.create(
                        model="m", max_tokens=10, messages=[{"role": "user", "content": text}]
                    )
            """
        }
    )
    assert view.edges("flows-into") == {
        ("agent.py:run.load:file", "agent.py:run:anthropic.messages.create")
    }


def test_a_web_route_without_parameters_is_not_a_source() -> None:
    view = scan(
        {
            "app.py": """
                from flask import Flask, request

                app = Flask(__name__)

                @app.post("/ask")
                def ask():
                    return request.get_json()

                @app.get("/items/<item_id>")
                def item(item_id):
                    return item_id
            """
        }
    )
    assert view.sources == {"app.py:ask:http-request", "app.py:item:http-request"}
