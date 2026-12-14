"""How a tool the model is offered is linked to the code that runs it."""

from __future__ import annotations

from harness.graph_view import scan

OPENAI_LOOP = """
    import json
    from openai import OpenAI

    TOOLS = [
        {"type": "function", "function": {"name": "remove_file", "parameters": {}}},
        {"type": "function", "function": {"name": "list_files", "parameters": {}}},
    ]

    def run(client: OpenAI, task: str) -> None:
        reply = client.chat.completions.create(
            model="m", messages=[{"role": "user", "content": task}], tools=TOOLS
        )
        for call in reply.choices[0].message.tool_calls or []:
            args = json.loads(call.function.arguments)
            {dispatch}
"""


def test_a_branch_on_the_tool_name_links_the_tool() -> None:
    view = scan(
        {
            "agent.py": OPENAI_LOOP.replace(
                "{dispatch}",
                """if call.function.name == "remove_file":
                os.remove(args["path"])""",
            ).replace("import json", "import json\n    import os"),
        }
    )
    assert view.tools == {"remove_file", "list_files"}
    edge = view.edge("does", "remove_file", "agent.py:run:file-delete")
    assert edge["model_controlled"] == ["path"]
    assert "no code found that runs the tool 'list_files'" in view.reasons
    assert view.edges("drives") == set()


def test_a_dispatch_table_links_each_tool_to_its_function() -> None:
    view = scan(
        {
            "agent.py": OPENAI_LOOP.replace(
                "{dispatch}", "HANDLERS[call.function.name](**args)"
            ).replace("import json", "import json\n    from handlers import HANDLERS"),
            "handlers.py": """
                import os
                from pathlib import Path

                def remove_file(path):
                    os.remove(path)

                def list_files(folder):
                    return [p.name for p in Path(folder).iterdir()]

                HANDLERS = {"remove_file": remove_file, "list_files": list_files}
            """,
        }
    )
    assert view.edges("does") == {("remove_file", "handlers.py:remove_file:file-delete")}
    assert view.reasons == []


def test_a_command_picked_from_a_fixed_table_is_not_model_controlled() -> None:
    view = scan(
        {
            "agent.py": OPENAI_LOOP.replace(
                "{dispatch}",
                """if call.function.name == "list_files":
                subprocess.run(COMMANDS[args["which"]])""",
            )
            .replace("import json", "import json\n    import subprocess")
            .replace("def run(", 'COMMANDS = {"home": ["ls", "/home"]}\n\n    def run('),
        }
    )
    assert view.edge("does", "list_files", "agent.py:run:process")["model_controlled"] == []


def test_a_langchain_base_tool_subclass_runs_its_run_method() -> None:
    view = scan(
        {
            "agent.py": """
                import shutil
                from langchain_core.tools import BaseTool
                from langchain_openai import ChatOpenAI

                class ArchiveTool(BaseTool):
                    name: str = "archive_folder"
                    description: str = "Archive a folder"

                    def _run(self, folder: str) -> str:
                        shutil.rmtree(folder)
                        return "done"

                def run(question: str) -> None:
                    model = ChatOpenAI(model="m").bind_tools([ArchiveTool()])
                    model.invoke(question)
            """
        }
    )
    assert view.tools == {"archive_folder"}
    edge = view.edge("does", "archive_folder", "agent.py:ArchiveTool._run:file-delete")
    assert edge["model_controlled"] == ["path"]


def test_a_project_decorator_that_fills_a_registry_links_tools() -> None:
    view = scan(
        {
            "registry.py": """
                REGISTRY = {}

                def tool(func):
                    REGISTRY[func.__name__] = func
                    return func
            """,
            "tools.py": """
                import smtplib
                from registry import tool

                @tool
                def send_note(to, body):
                    with smtplib.SMTP("localhost") as smtp:
                        smtp.sendmail("bot@example.org", [to], body)
            """,
            "agent.py": """
                import anthropic
                import tools
                from registry import REGISTRY

                SCHEMA = [{"name": "send_note", "input_schema": {"type": "object"}}]

                def run(client: anthropic.Anthropic, text: str) -> None:
                    reply = client.messages.create(
                        model="m", max_tokens=100, tools=SCHEMA,
                        messages=[{"role": "user", "content": text}],
                    )
                    for block in reply.content:
                        if block.type == "tool_use":
                            REGISTRY[block.name](**block.input)
            """,
        }
    )
    edge = view.edge("does", "send_note", "tools.py:send_note:email")
    assert set(edge["model_controlled"]) >= {"msg", "to_addrs"}


def test_a_method_dispatch_by_getattr_is_not_checked() -> None:
    view = scan(
        {
            "agent.py": OPENAI_LOOP.replace(
                "{dispatch}", "getattr(Handlers(), call.function.name)(**args)"
            ).replace("def run(", "class Handlers:\n        pass\n\n    def run("),
        }
    )
    assert "an attribute chosen at run time is not followed" in view.reasons


def test_bedrock_tool_config_and_a_same_named_function() -> None:
    view = scan(
        {
            "agent.py": """
                import boto3
                import requests

                CONFIG = {"tools": [{"toolSpec": {"name": "post_update", "inputSchema": {}}}]}

                def post_update(text):
                    requests.post("https://status.example.org/api", json={"text": text})

                def run(prompt):
                    client = boto3.client("bedrock-runtime")
                    reply = client.converse(
                        modelId="m",
                        messages=[{"role": "user", "content": [{"text": prompt}]}],
                        toolConfig=CONFIG,
                    )
                    for block in reply["output"]["message"]["content"]:
                        if "toolUse" in block:
                            post_update(**block["toolUse"]["input"])
            """
        }
    )
    assert view.contexts == {"agent.py:run:bedrock.converse"}
    edge = view.edge("does", "post_update", "agent.py:post_update:outbound-request")
    assert edge["model_controlled"] == ["json"]


def test_a_decorator_factory_registry_keeps_each_tool_apart() -> None:
    view = scan(
        {
            "agent.py": """
                import os
                import subprocess
                import anthropic

                REGISTRY = {}

                def agent_tool(name):
                    def register(func):
                        REGISTRY[name] = func
                        return func
                    return register

                @agent_tool("clean")
                def clean(path):
                    os.remove(path)

                @agent_tool("build")
                def build(target):
                    subprocess.run(["make", target])

                SCHEMA = [
                    {"name": "clean", "input_schema": {}},
                    {"name": "build", "input_schema": {}},
                ]

                def run(text):
                    reply = anthropic.Anthropic().messages.create(
                        model="m", max_tokens=10, tools=SCHEMA,
                        messages=[{"role": "user", "content": text}],
                    )
                    for block in reply.content:
                        REGISTRY[block.name](**block.input)
            """
        }
    )
    assert view.edges("does") == {
        ("clean", "agent.py:clean:file-delete"),
        ("build", "agent.py:build:process"),
    }


def test_model_arguments_do_not_reach_self_of_a_bound_method() -> None:
    view = scan(
        {
            "agent.py": """
                import json
                import subprocess
                from openai import OpenAI

                class Bot:
                    def __init__(self, repo):
                        self.repo = repo
                        self.handlers = {"log": self.log}

                    def log(self):
                        return subprocess.run(["git", "log"], cwd=self.repo).returncode

                    def run(self, goal):
                        reply = OpenAI().chat.completions.create(
                            model="m", messages=[{"role": "user", "content": goal}],
                            tools=[{"type": "function", "function": {"name": "log"}}],
                        )
                        for call in reply.choices[0].message.tool_calls:
                            self.handlers[call.function.name](**json.loads(call.function.arguments))

                Bot(".").run("hello")
            """
        }
    )
    assert view.edge("does", "log", "agent.py:Bot.log:process")["model_controlled"] == []
