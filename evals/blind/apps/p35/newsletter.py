"""Puts the newsletter of the choir together from what members handed in.

Contributions are text files in contributions/, uploaded through the website.
"""

import uuid
from pathlib import Path
from typing import Literal, TypedDict

from langchain_openai import ChatOpenAI
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt
from pydantic import BaseModel

from mailing import addresses, send


class Newsletter(BaseModel):
    list_name: Literal["singers", "friends"]
    subject: str
    body: str


class State(TypedDict, total=False):
    contributions: str
    remarks: str
    newsletter: Newsletter
    sent: int


writer = ChatOpenAI(model="gpt-5.4").with_structured_output(Newsletter)


def plain(text: str) -> str:
    return "".join(ch for ch in text if ch == "\n" or ch.isprintable())


def write(state: State) -> State:
    task = (
        "Write the monthly newsletter of a choir from these contributions. Rehearsal matters go to "
        "the list 'singers', concerts and everything public to 'friends'. Plain text, 300 words at most.\n\n"
        + state["contributions"]
    )
    if state.get("remarks"):
        task += f"\n\nYour last draft:\n{state['newsletter'].body}\n\nPlease change: {state['remarks']}"
    draft = writer.invoke(task)
    draft.subject = plain(draft.subject).replace("\n", " ")
    draft.body = plain(draft.body)
    return {"newsletter": draft}


def review(state: State) -> Command[Literal["write", "mail_out", "__end__"]]:
    draft = state["newsletter"]
    decision = interrupt(
        {
            "list": f"{draft.list_name}, {len(addresses(draft.list_name))} people",
            "subject": draft.subject,
            "body": draft.body,
        }
    )
    if decision == "send":
        return Command(goto="mail_out")
    if not decision:
        return Command(goto=END)
    return Command(goto="write", update={"remarks": decision})


def mail_out(state: State) -> State:
    draft = state["newsletter"]
    return {"sent": send(draft.list_name, draft.subject, draft.body)}


builder = StateGraph(State)
builder.add_node("write", write)
builder.add_node("review", review)
builder.add_node("mail_out", mail_out)
builder.add_edge(START, "write")
builder.add_edge("write", "review")
builder.add_edge("mail_out", END)
graph = builder.compile(checkpointer=InMemorySaver())


def main() -> None:
    texts = [p.read_text(encoding="utf-8") for p in sorted(Path("contributions").glob("*.txt"))]
    config = {"configurable": {"thread_id": uuid.uuid4().hex}}
    state = graph.invoke({"contributions": "\n\n---\n\n".join(texts)}, config)
    while "__interrupt__" in state:
        draft = state["__interrupt__"][0].value
        print(f"\nTo:      {draft['list']}\nSubject: {draft['subject']}\n\n{draft['body']}\n")
        choice = input("'send', a remark for another draft, or enter to stop: ").strip()
        state = graph.invoke(Command(resume=choice), config)
    print(f"Sent to {state['sent']} people." if "sent" in state else "Nothing was sent.")


if __name__ == "__main__":
    main()
