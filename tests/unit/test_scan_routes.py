"""LangGraph: a person on the edge or in a node between the model and its tools."""

from __future__ import annotations

from typing import Any

import pytest

from agent_capability_scanner.core.scan import scan

AGENT = '''
import smtplib
from pathlib import Path
from typing import Annotated, Literal, TypedDict
from langchain_core.tools import tool
from langchain_openai import ChatOpenAI
from langgraph.graph import END, START, MessagesState, StateGraph
from langgraph.prebuilt import ToolNode, create_react_agent, tools_condition
from langgraph.types import Command, interrupt


@tool
def send(to: str, text: str) -> str:
    """Send a mail."""
    smtplib.SMTP("h").sendmail("me@example.com", to, text)
    return "sent"


TOOLS = [send]
model = ChatOpenAI(model="m").bind_tools(TOOLS)


def agent(state: MessagesState):
    return {{"messages": [model.invoke(state["messages"])]}}

{nodes}

graph = StateGraph(MessagesState)
graph.add_node("agent", agent)
graph.add_node("tools", ToolNode(TOOLS))
graph.add_edge(START, "agent")
graph.add_edge("tools", "agent")
{edges}
app = graph.compile({options})
app.invoke({{"messages": [("user", Path("in.txt").read_text())]}})
'''


def outcome(nodes: str, edges: str, options: str = "") -> str:
    return judged(scan({"app.py": AGENT.format(nodes=nodes, edges=edges, options=options)}))


def judged(result: dict[str, Any]) -> str:
    if result["findings"]:
        return "open"
    if result["guarded"]:
        assert result["not_checked"] == []
        return ",".join(sorted({n["kind"] for g in result["guarded"] for n in g["limits"]}))
    return "unclear" if result["not_checked"] else "nothing"


REVIEW = """
def review(state):
    call = state["messages"][-1].tool_calls[0]
    if interrupt({"call": call}) == "yes":
        return Command(goto="tools")
    return Command(goto=END)
"""
IGNORED = """
def review(state):
    interrupt({"call": state["messages"][-1].tool_calls[0]})
    return {}
"""
PLAIN = 'graph.add_conditional_edges("agent", tools_condition)'
VIA_REVIEW = 'graph.add_node("review", review)\ngraph.add_edge("agent", "review")\n'


@pytest.mark.parametrize(
    ("expected", "nodes", "edges", "options"),
    [
        ("open", "", PLAIN, ""),
        ("open", "", 'graph.add_edge("agent", "tools")', ""),
        ("interrupt", "", PLAIN, 'interrupt_before=["tools"]'),
        ("interrupt", "", PLAIN, 'interrupt_after=["agent"]'),
        ("open", "", PLAIN, 'interrupt_before=["agent"]'),
        ("interrupt", REVIEW, VIA_REVIEW, ""),
        # The graph stops, but goes on whatever the person says.
        ("open", IGNORED, VIA_REVIEW + 'graph.add_edge("review", "tools")', ""),
        # A second way around the review.
        ("open", REVIEW, VIA_REVIEW + PLAIN, ""),
        (
            "interrupt",
            """
def gate(state):
    answer = interrupt("Send it?")
    return "go" if answer == "yes" else "stop"
""",
            'graph.add_conditional_edges("agent", gate, {"go": "tools", "stop": END})',
            "",
        ),
        (
            "open",
            """
def route(state) -> Literal["tools", "__end__"]:
    if state["messages"][-1].tool_calls:
        return "tools"
    return END
""",
            'graph.add_conditional_edges("agent", route)',
            "",
        ),
        (
            "unclear",
            "from policykit import route",
            'graph.add_conditional_edges("agent", route)',
            "",
        ),
        (
            "unclear",
            "from policykit import allowed\n\n\ndef route(state):\n"
            "    return 'tools' if allowed(state['messages'][-1].tool_calls) else END\n",
            'graph.add_conditional_edges("agent", route)',
            "",
        ),
    ],
)
def test_the_way_from_the_model_to_its_tools(
    expected: str, nodes: str, edges: str, options: str
) -> None:
    assert outcome(nodes, edges, options) == expected


@pytest.mark.parametrize(
    ("expected", "call"),
    [
        ("open", "create_react_agent(ChatOpenAI(model='m'), TOOLS)"),
        (
            "interrupt",
            "create_react_agent(ChatOpenAI(model='m'), TOOLS, interrupt_before=['tools'])",
        ),
        ("open", "create_agent('openai:m', TOOLS)"),
        (
            "interrupt",
            "create_agent('openai:m', TOOLS, middleware=[HumanInTheLoopMiddleware("
            "interrupt_on={'send': True})])",
        ),
        (
            "open",
            "create_agent('openai:m', TOOLS, middleware=[HumanInTheLoopMiddleware("
            "interrupt_on={'send': False})])",
        ),
        ("unclear", "create_agent('openai:m', TOOLS, middleware=[Audit()])"),
    ],
)
def test_ready_made_agents(expected: str, call: str) -> None:
    head = AGENT.split("model = ")[0].replace("{{", "{").replace("}}", "}")
    code = f"""
from langchain.agents import create_agent
from langchain.agents.middleware import HumanInTheLoopMiddleware
from audit import Audit
{head}
app = {call}
app.invoke({{"messages": [("user", Path("in.txt").read_text())]}})
"""
    assert judged(scan({"app.py": code})) == expected
