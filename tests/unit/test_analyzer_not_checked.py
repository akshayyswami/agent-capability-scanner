"""When the analyzer cannot follow something it says so instead of guessing."""

from __future__ import annotations

import pytest
from harness.graph_view import scan

from agent_capability_scanner.core.analyze import analyze

ANTHROPIC_CALL = """
    from anthropic import Anthropic

    def run(text, tools):
        return Anthropic().messages.create(
            model="m", max_tokens=10, tools=tools,
            messages=[{"role": "user", "content": text}],
        )
"""


@pytest.mark.parametrize(
    ("code", "reason"),
    [
        (
            """
            import crewai

            crew = crewai.Crew(agents=[], tasks=[])
            """,
            "uses CrewAI, which this version does not analyze",
        ),
        (
            """
            from mcp.server.lowlevel import Server

            server = Server("files")
            """,
            "a low-level MCP Server: its tools are not analyzed",
        ),
        (
            """
            import tools_module

            def call(name, args):
                return globals()[name](**args)
            """,
            "names looked up at run time are not followed",
        ),
        (
            """
            from openai import OpenAI

            def run(client: OpenAI, text):
                return client.chat.completions.create(model="m", messages=text, tools=load())
            """,
            "could not read the tool list",
        ),
        (
            """
            def ask(client, text):
                return client.chat.completions.create(model="m", messages=text)
            """,
            "this looks like a model call, but the client could not be traced",
        ),
        (
            """
            from google import genai

            client = genai.Client()
            client.models.generate_content(model="m", contents="hi")
            """,
            "uses the Google Gen AI SDK, which this version does not analyze",
        ),
        (
            """
            import litellm

            litellm.completion(model="m", messages=[])
            """,
            "uses LiteLLM, which this version does not analyze",
        ),
    ],
)
def test_reasons(code: str, reason: str) -> None:
    assert reason in scan({"agent.py": code}).reasons


def test_a_tool_that_calls_an_unknown_package() -> None:
    view = scan(
        {
            "agent.py": ANTHROPIC_CALL
            + """
    import billing_client

    SCHEMA = [{"name": "refund", "input_schema": {}}]

    def refund(order):
        billing_client.refund(order)

    def main():
        reply = run("help", SCHEMA)
        for block in reply.content:
            if block.type == "tool_use" and block.name == "refund":
                refund(**block.input)
"""
        }
    )
    assert "a tool calls billing_client, which is not analyzed" in view.reasons


def test_model_output_passed_to_an_unknown_package() -> None:
    view = scan(
        {
            "agent.py": ANTHROPIC_CALL
            + """
    import ticketing

    def main():
        reply = run("Write a ticket", [])
        ticketing.create(reply.content[0].text)
"""
        }
    )
    assert "model output is passed to ticketing, which is not analyzed" in view.reasons


def test_a_hosted_remote_mcp_tool_is_not_checked() -> None:
    view = scan(
        {
            "agent.py": """
                from openai import OpenAI

                def run(client: OpenAI, text):
                    return client.responses.create(
                        model="m", input=text,
                        tools=[{"type": "mcp", "server_url": "https://mcp.example.org"}],
                    )
            """
        }
    )
    assert "tools of a remote MCP server are not analyzed" in view.reasons


def test_files_that_do_not_parse_or_were_skipped() -> None:
    graph = analyze(
        {"good.py": "x = 1\n", "bad.py": "def broken(:\n"},
        skipped=[("huge.py", "file is larger than 1000000 bytes")],
    )
    reasons = {(item["file"], item["reason"].split(" (")[0]) for item in graph["not_checked"]}
    assert ("huge.py", "file is larger than 1000000 bytes") in reasons
    assert any(file == "bad.py" for file, _ in reasons)


def test_a_clean_program_has_nothing_unchecked() -> None:
    view = scan({"agent.py": ANTHROPIC_CALL + '\n    run("hello", [])\n'})
    assert view.reasons == []
    assert view.contexts == {"agent.py:run:anthropic.messages.create"}


def test_a_tool_that_calls_a_method_of_an_outside_client() -> None:
    view = scan(
        {
            "agent.py": ANTHROPIC_CALL
            + """
    from fleet_sdk import FleetClient

    FLEET = FleetClient()
    SCHEMA = [{"name": "scale", "input_schema": {}}]

    def scale(service):
        FLEET.scale(service)

    def main():
        reply = run("help", SCHEMA)
        for block in reply.content:
            if block.name == "scale":
                scale(**block.input)
"""
        }
    )
    assert "a tool calls fleet_sdk, which is not analyzed" in view.reasons


def test_a_loop_that_walks_an_attribute_chain_settles() -> None:
    view = scan(
        {
            "agent.py": """
                from openai import OpenAI

                node = OpenAI()
                while node:
                    node = node.parent.next
            """
        }
    )
    assert view.reasons == []
