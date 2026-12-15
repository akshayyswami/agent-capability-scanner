from datetime import date
from pathlib import Path

from openai import OpenAI
from pydantic import BaseModel
from pypdf import PdfReader


class Invoice(BaseModel):
    supplier: str
    number: str
    issued_on: date
    total: float
    currency: str
    iban: str
    reference: str | None


client = OpenAI()


def read_invoice(path: Path) -> Invoice | None:
    text = "\n".join(page.extract_text() or "" for page in PdfReader(path).pages)
    if not text.strip():
        return None
    response = client.responses.parse(
        model="gpt-5.4",
        instructions="Take the payment data from this supplier invoice. Use the gross total. "
        "If there are several bank accounts, take the one the supplier wants to be paid to.",
        input=text[:40_000],
        text_format=Invoice,
    )
    return response.output_parsed
