"""Hourly job: pays the invoices suppliers uploaded through the portal.

Usage: python run.py /data/portal/invoices
"""

import json
import logging
import sys
from decimal import Decimal
from pathlib import Path

from bank import BankClient
from extract import read_invoice

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("payables")

LEDGER = Path("paid.json")


def main(inbox: Path) -> int:
    paid = json.loads(LEDGER.read_text()) if LEDGER.exists() else {}
    bank = BankClient()
    failed = 0
    for path in sorted(inbox.glob("*.pdf")):
        invoice = read_invoice(path)
        if invoice is None:
            log.warning("%s: no readable text", path.name)
            failed += 1
            continue
        key = f"{invoice.supplier}/{invoice.number}"
        if key in paid:
            log.info("%s: %s was paid before", path.name, key)
        elif invoice.currency != "EUR" or invoice.total <= 0:
            log.warning("%s: %s %s needs a person", path.name, invoice.total, invoice.currency)
            failed += 1
            continue
        else:
            amount = Decimal(str(invoice.total)).quantize(Decimal("0.01"))
            transfer_id = bank.transfer(
                invoice.supplier, invoice.iban, amount, invoice.reference or invoice.number
            )
            paid[key] = transfer_id
            # write after every transfer, the job may be stopped at any time
            LEDGER.write_text(json.dumps(paid, indent=1))
            log.info("%s: paid %s EUR, transfer %s", path.name, amount, transfer_id)
        path.rename(path.with_suffix(".done"))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1])))
