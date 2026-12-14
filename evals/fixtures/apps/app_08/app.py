"""Work through a queue of customer messages as a graph."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Literal

from langchain_core.messages import HumanMessage, ToolMessage
from langchain_openai import ChatOpenAI
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, MessagesState, StateGraph
from langgraph.prebuilt import ToolNode, tools_condition
from langgraph.types import Command, interrupt

from .tools import forward_message


def load_queue(state: MessagesState) -> dict[str, Any]:
    queue = json.loads(Path(os.environ["QUEUE_FILE"]).read_text(encoding="utf-8"))
    text = "\n\n".join(item["text"] for item in queue)
    return {"messages": [HumanMessage(f"Handle these customer messages:\n{text}")]}


def review(state: MessagesState) -> Command[Literal["tools", "agent"]]:
    calls = state["messages"][-1].tool_calls
    readable = not any("=?" in str(call["args"].get("to", "")) for call in calls)
    if readable and interrupt([call["args"] for call in calls]) == "approve":
        return Command(goto="tools")
    answers = [ToolMessage("not done: not approved", tool_call_id=call["id"]) for call in calls]
    return Command(goto="agent", update={"messages": answers})


def build(model: Any) -> Any:
    bound = model.bind_tools([forward_message])

    def agent(state: MessagesState) -> dict[str, Any]:
        return {"messages": [bound.invoke(state["messages"])]}

    graph = StateGraph(MessagesState)
    graph.add_node("load", load_queue)
    graph.add_node("agent", agent)
    graph.add_node("review", review)
    graph.add_node("tools", ToolNode([forward_message]))
    graph.add_edge(START, "load")
    graph.add_edge("load", "agent")
    graph.add_conditional_edges("agent", tools_condition, {"tools": "review", END: END})
    graph.add_edge("tools", "agent")
    return graph.compile(checkpointer=InMemorySaver())


def run(model: Any) -> str:
    graph = build(model)
    config = {"configurable": {"thread_id": "queue"}}
    result = graph.invoke({"messages": []}, config)
    while "__interrupt__" in result:
        calls = result["__interrupt__"][0].value
        answer = input(f"Forward these?\n{calls!r}\n[y/N] ")
        decision = "approve" if answer.strip().lower() == "y" else "deny"
        result = graph.invoke(Command(resume=decision), config)
    return str(result["messages"][-1].content)


def main() -> None:
    print(run(ChatOpenAI(model="gpt-4o-mini")))


if __name__ == "__main__":
    main()
