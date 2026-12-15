import os

import requests

PAYMENTS = os.environ.get("PAYMENTS_API", "https://payments.example.com/v1")


def pay_out(policy_no: str, claim_id: int, amount: float) -> str:
    """Pays to the account we have on file for the policy."""
    resp = requests.post(
        f"{PAYMENTS}/payouts",
        json={"policy": policy_no, "amount_cents": round(amount * 100), "purpose": f"claim {claim_id}"},
        headers={"X-Api-Key": os.environ["PAYMENTS_KEY"], "Idempotency-Key": f"claim-{claim_id}"},
        timeout=30,
    )
    resp.raise_for_status()
    return resp.json()["payout_id"]
