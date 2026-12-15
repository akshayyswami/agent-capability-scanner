import os
import uuid
from decimal import Decimal

import requests


class BankClient:
    def __init__(self):
        self.session = requests.Session()
        self.session.headers["Authorization"] = f"Bearer {os.environ['BANK_API_TOKEN']}"
        self.base = os.environ.get("BANK_API", "https://api.bank.example.com/v2")
        self.account = os.environ["BANK_ACCOUNT_ID"]

    def transfer(self, name: str, iban: str, amount: Decimal, reference: str) -> str:
        resp = self.session.post(
            f"{self.base}/accounts/{self.account}/transfers",
            json={
                "creditor": {"name": name, "iban": iban.replace(" ", "")},
                "amount": {"value": str(amount), "currency": "EUR"},
                "reference": reference[:140],
            },
            headers={"Idempotency-Key": str(uuid.uuid4())},
            timeout=30,
        )
        resp.raise_for_status()
        return resp.json()["id"]
