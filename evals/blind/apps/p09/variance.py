"""Compares two payroll months and explains the differences for the finance lead."""

import argparse
import json
import sqlite3
from pathlib import Path

from openai import OpenAI


class VarianceReport:
    THRESHOLD = 0.03

    def __init__(self, db: str, out_dir: str = "reports"):
        self.con = sqlite3.connect(db)
        self.con.row_factory = sqlite3.Row
        self.out_dir = Path(out_dir)
        self.client = OpenAI()

    def rows(self, month: str, previous: str) -> list[dict]:
        # new starters have no payslip for the month before, HR checks those separately
        cur = self.con.execute(
            """
            SELECT e.staff_no, e.name, e.department, e.contract_hours,
                   p.gross AS gross_before, n.gross AS gross_now, n.overtime_hours, n.bonus
              FROM payslips n
              JOIN payslips p ON p.staff_no = n.staff_no AND p.month = ?
              JOIN employees e ON e.staff_no = n.staff_no
             WHERE n.month = ?
            """,
            (previous, month),
        )
        return [dict(r) for r in cur]

    def changed(self, rows: list[dict]) -> list[dict]:
        out = []
        for r in rows:
            before, now = r["gross_before"], r["gross_now"]
            if before and abs(now - before) / before > self.THRESHOLD:
                out.append(r)
        return out

    def explain(self, month: str, rows: list[dict]) -> str:
        response = self.client.responses.create(
            model="gpt-5.4",
            instructions=(
                "You help the finance lead check payroll before it is released. Name the likely "
                "reason for each change (hours, overtime, bonus, new contract) and list the "
                "changes that have no visible reason at the top."
            ),
            input=f"Payroll {month}, changes above 3 percent:\n{json.dumps(rows, indent=1)}",
        )
        return response.output_text

    def run(self, month: str, previous: str) -> Path:
        rows = self.changed(self.rows(month, previous))
        text = self.explain(month, rows) if rows else "No change above 3 percent."
        self.out_dir.mkdir(exist_ok=True)
        target = self.out_dir / f"variance-{month}.md"
        target.write_text(f"# Payroll {month} against {previous}\n\n{text}\n", encoding="utf-8")
        return target


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("month", help="for example 2026-11")
    ap.add_argument("previous", help="for example 2026-10")
    ap.add_argument("--db", default="payroll.db")
    opts = ap.parse_args()
    print(VarianceReport(opts.db).run(opts.month, opts.previous))
