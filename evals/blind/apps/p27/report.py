"""Weekly capacity note for the storage team."""

import logging
from datetime import date
from logging.handlers import RotatingFileHandler
from pathlib import Path

import requests
from langchain_core.output_parsers import StrOutputParser
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.runnables import RunnableLambda
from langchain_openai import ChatOpenAI

from usage import load_nodes, read_usage, with_history

log = logging.getLogger("capacity")

prompt = ChatPromptTemplate.from_messages(
    [
        ("system", "You write a short weekly note about storage. Say which volume will be full first and roughly when."),
        ("human", "Percent used per volume, oldest first:\n{table}"),
    ]
)


def as_table(series):
    lines = [f"{label}: " + ", ".join(f"{d} {p}%" for d, p in points) for label, points in series.items()]
    return {"table": "\n".join(lines)}


chain = RunnableLambda(as_table) | prompt | ChatOpenAI(model="gpt-5.4-mini") | StrOutputParser()


def main():
    usage = {}
    for node in load_nodes():
        try:
            usage[node.label] = read_usage(node)
        except (requests.RequestException, KeyError) as err:
            log.warning("%s left out: %s", node.label, type(err).__name__)
    today = date.today().isoformat()
    note = chain.invoke(with_history(usage, today))
    Path(f"capacity-{today}.txt").write_text(note, encoding="utf-8")
    log.info("note written, %d volumes", len(usage))


if __name__ == "__main__":
    handler = RotatingFileHandler("capacity.log", maxBytes=500_000, backupCount=4)
    handler.setFormatter(logging.Formatter("%(asctime)s %(name)s %(levelname)s %(message)s"))
    log.addHandler(handler)
    log.setLevel(logging.INFO)
    main()
