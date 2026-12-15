"""Chat for the dispatch desk about partners and shipments."""

import sys
from pathlib import Path

from langchain_openai import ChatOpenAI
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.prebuilt import create_react_agent

from index import PartnerDocs
from tools import document_search, send_status, shipment_status

SYSTEM = (
    "You work at the dispatch desk of a freight company. Look up partner documents and "
    "shipments to answer. When the dispatcher wants a partner to be informed, look up the "
    "callback address in the partner's onboarding sheet and send the status there."
)


def main():
    docs = PartnerDocs.from_folder(Path(sys.argv[1] if len(sys.argv) > 1 else "uploads"))
    agent = create_react_agent(
        ChatOpenAI(model="gpt-5.4-mini"),
        [document_search(docs), shipment_status, send_status],
        prompt=SYSTEM,
        checkpointer=InMemorySaver(),
    )
    config = {"configurable": {"thread_id": "desk"}}
    while True:
        try:
            line = input("desk> ").strip()
        except EOFError:
            break
        if not line:
            continue
        for step in agent.stream({"messages": [("user", line)]}, config, stream_mode="values"):
            last = step["messages"][-1]
        print(last.text)


if __name__ == "__main__":
    main()
