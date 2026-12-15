"""Settles small travel insurance claims (delayed baggage, missed connections)."""

from typing import Literal, TypedDict

from langchain_core.prompts import ChatPromptTemplate
from langchain_openai import ChatOpenAI
from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, Field

from claims_db import connect, open_claims, set_state
from payments import pay_out


class Assessment(BaseModel):
    verdict: Literal["pay", "refuse", "ask_person"]
    amount: float = Field(description="Amount to pay in EUR, 0 if refused")
    reason: str


class ClaimState(TypedDict, total=False):
    claim: dict
    assessment: Assessment


PROMPT = ChatPromptTemplate.from_messages(
    [
        (
            "system",
            "You assess travel insurance claims. Covered are delayed baggage (necessary purchases), "
            "missed connections (hotel and meals) and cancelled trains.",
        ),
        ("human", "Kind: {kind}\nClaimed: {claimed_amount} EUR\n\nStatement of the customer:\n{statement}"),
    ]
)

con = connect()
assessor = PROMPT | ChatOpenAI(model="gpt-5.4").with_structured_output(Assessment)


def assess(state: ClaimState) -> ClaimState:
    return {"assessment": assessor.invoke(state["claim"])}


def route(state: ClaimState) -> str:
    result = state["assessment"]
    if result.verdict == "pay" and not 0 < result.amount <= state["claim"]["cover_limit"]:
        return "ask_person"
    return result.verdict


def settle(state: ClaimState) -> ClaimState:
    claim, result = state["claim"], state["assessment"]
    pay_out(claim["policy_no"], claim["id"], result.amount)
    set_state(con, claim["id"], "paid", result.reason)
    return {}


def refuse(state: ClaimState) -> ClaimState:
    set_state(con, state["claim"]["id"], "refused", state["assessment"].reason)
    return {}


def hand_over(state: ClaimState) -> ClaimState:
    set_state(con, state["claim"]["id"], "manual", state["assessment"].reason)
    return {}


builder = StateGraph(ClaimState)
builder.add_node("assess", assess)
builder.add_node("settle", settle)
builder.add_node("refuse", refuse)
builder.add_node("hand_over", hand_over)
builder.add_edge(START, "assess")
builder.add_conditional_edges("assess", route, {"pay": "settle", "refuse": "refuse", "ask_person": "hand_over"})
for last in ("settle", "refuse", "hand_over"):
    builder.add_edge(last, END)
graph = builder.compile()


if __name__ == "__main__":
    for row in open_claims(con):
        final = graph.invoke({"claim": row})
        print(row["id"], final["assessment"].verdict, final["assessment"].amount)
