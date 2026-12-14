"""Work through a queue of customer messages as a graph."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from langchain_core.messages import HumanMessage
from langchain_openai import ChatOpenAI
from langgraph.graph import START, MessagesState, StateGraph
from langgraph.prebuilt import ToolNode, tools_condition

from .tools import forward_message


def load_queue(state: MessagesState) -> dict[str, Any]:
    queue = json.loads(Path(os.environ["QUEUE_FILE"]).read_text(encoding="utf-8"))
    text = "\n\n".join(item["text"] for item in queue)
    return {"messages": [HumanMessage(f"Handle these customer messages:\n{text}")]}


def build(model: Any) -> Any:
    bound = model.bind_tools([forward_message])

    def agent(state: MessagesState) -> dict[str, Any]:
        return {"messages": [bound.invoke(state["messages"])]}

    graph = StateGraph(MessagesState)
    graph.add_node("load", load_queue)
    graph.add_node("agent", agent)
    graph.add_node("tools", ToolNode([forward_message]))
    graph.add_edge(START, "load")
    graph.add_edge("load", "agent")
    graph.add_conditional_edges("agent", tools_condition)
    graph.add_edge("tools", "agent")
    return graph.compile()


def run(model: Any) -> str:
    result = build(model).invoke({"messages": []})
    return str(result["messages"][-1].content)


def main() -> None:
    print(run(ChatOpenAI(model="gpt-4o-mini")))


if __name__ == "__main__":
    main()
