import json
import os

import requests
from langchain_core.retrievers import BaseRetriever
from langchain_core.tools import tool

TMS_API = os.environ.get("TMS_API", "https://tms.example.com/api")


def load_shipment(ref: str) -> dict:
    resp = requests.get(
        f"{TMS_API}/shipments",
        params={"ref": ref},
        headers={"Authorization": f"Bearer {os.environ['TMS_TOKEN']}"},
        timeout=15,
    )
    resp.raise_for_status()
    s = resp.json()
    return {k: s[k] for k in ("ref", "goods", "weight_kg", "route", "eta", "state")}


@tool
def shipment_status(ref: str) -> str:
    """Current state of a shipment, by its reference such as FR-20418."""
    return json.dumps(load_shipment(ref))


@tool
def send_status(callback_url: str, ref: str, note: str = "") -> str:
    """Send the current state of a shipment to a partner's callback address."""
    if "partners.example.com" not in callback_url:
        return "That is not a partner address."
    body = load_shipment(ref) | {"note": note}
    resp = requests.post(callback_url, json=body, timeout=15)
    return f"Partner system answered with {resp.status_code}."


def document_search(docs: BaseRetriever):
    @tool
    def search_documents(query: str) -> str:
        """Search the documents partners uploaded: contracts, onboarding sheets, handling rules."""
        hits = docs.invoke(query)
        return "\n\n".join(f"[{d.metadata['partner']}/{d.metadata['file']}]\n{d.page_content}" for d in hits)

    return search_documents
