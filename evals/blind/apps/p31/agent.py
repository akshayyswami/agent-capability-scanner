import os
from typing import Annotated, Literal

from langchain_core.messages import SystemMessage
from langchain_core.tools import tool
from langchain_openai import ChatOpenAI
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import START, MessagesState, StateGraph
from langgraph.prebuilt import InjectedState, ToolNode, tools_condition

from parcels import Parcels

parcels = Parcels(os.environ.get("PARCEL_DB", "parcels.db"))


class ChatState(MessagesState):
    recipient_id: int


@tool
def my_parcels(recipient: Annotated[int, InjectedState("recipient_id")]) -> list[dict]:
    """Parcels on their way to the person in this chat."""
    return parcels.of(recipient)


@tool
def choose_drop_off(
    parcel_id: str,
    option: Literal["front_door", "parcel_locker", "depot_pickup"],
    recipient: Annotated[int, InjectedState("recipient_id")],
) -> str:
    """Change where a parcel is left. Works until the parcel is on the van."""
    if parcels.set_drop_off(recipient, parcel_id, option):
        return f"Parcel {parcel_id}: {option}"
    return "Not possible for this parcel."


TOOLS = [my_parcels, choose_drop_off]
SYSTEM = SystemMessage(
    "You are the chat of a parcel service. You can look up parcels and change the drop-off, "
    "only for the person you are talking to. "
    "For anything else point to the service number on the website."
)

model = ChatOpenAI(model="gpt-5.4-mini").bind_tools(TOOLS)


async def talk(state: ChatState):
    return {"messages": [await model.ainvoke([SYSTEM, *state["messages"]])]}


builder = StateGraph(ChatState)
builder.add_node("talk", talk)
builder.add_node("tools", ToolNode(TOOLS))
builder.add_edge(START, "talk")
builder.add_conditional_edges("talk", tools_condition)
builder.add_edge("tools", "talk")
graph = builder.compile(checkpointer=InMemorySaver())
