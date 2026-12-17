"""Pay as personal data, and the names that fields for internal machines have."""

from __future__ import annotations

from textwrap import dedent

import pytest

from agent_capability_scanner.core.scan import scan
from agent_capability_scanner.core.sensitive import field_kind

HEAD = """
import json, logging, sqlite3, statistics
from pathlib import Path
from anthropic import Anthropic
log = logging.getLogger(__name__)
db = sqlite3.connect("x.db")

def say(text):
    return Anthropic().messages.create(
        model="m", max_tokens=9, messages=[{"role": "user", "content": text}]
    )
"""


def leaks(code: str) -> set[str]:
    return {f["category"] for f in scan({"app.py": HEAD + dedent(code)})["findings"]}


@pytest.mark.parametrize(
    ("kind", "names"),
    [
        (
            "pii",
            "salary base_salary annualSalary hourly_wage wages gross_pay netPay takeHomePay",
        ),
        ("hostname", "fqdn node_fqdn serverFqdn private_dns_name PrivateDnsName hostname"),
        # Not one person's pay: a job advert, a budget, an average.
        (
            None,
            "salary_range min_salary max_salary avg_salary average_salary median_wage job_salary"
            " salary_band offered_salary minimum_wage salary_budget pay gross net bonus",
        ),
        # Public on purpose, or not a name at all.
        (None, "public_fqdn external_fqdn fqdn_count public_dns_name dns_name host"),
    ],
)
def test_field_names(kind: str | None, names: str) -> None:
    assert {name: field_kind(name) for name in names.split()} == dict.fromkeys(names.split(), kind)


@pytest.mark.parametrize(
    "code",
    [
        # A field of a record
        'person = json.loads(Path("p.json").read_text())\nsay(f"Earns {person[\'salary\']}")',
        # A number is still the number after it is rounded or converted
        'p = json.loads(Path("p.json").read_text())\nsay(f"{round(float(p[\'wage\']), 2)}")',
        # A column under its own name
        'rows = db.execute("SELECT id, salary FROM staff").fetchall()\nsay(str(rows))',
        # A column that only its table makes pay, also under another name
        'rows = db.execute("SELECT person_id, net FROM payslips").fetchall()\nsay(str(rows))',
        'rows = db.execute("SELECT s.net AS n1 FROM payroll_runs AS s").fetchall()\nsay(str(rows))',
        'q = "SELECT w.id, p.amount x FROM workers w JOIN wages p ON p.worker = w.id"\n'
        "for row in db.execute(q):\n    log.info('%s', tuple(row))",
    ],
)
def test_pay_is_personal_data(code: str) -> None:
    assert leaks(code) in ({"pii-in-prompt"}, {"pii-in-log"})


@pytest.mark.parametrize(
    "code",
    [
        # The same words where they are not pay
        'rows = db.execute("SELECT id, gross, net FROM shipments").fetchall()\nsay(str(rows))',
        'rows = db.execute("SELECT i.net, i.amount FROM invoices i").fetchall()\nsay(str(rows))',
        # A table of pay, without an amount
        'rows = db.execute("SELECT month, status FROM payslips").fetchall()\nsay(str(rows))',
        # The column belongs to the other table
        'q = "SELECT o.amount FROM orders o JOIN payslips p ON p.order_id = o.id"\n'
        "say(str(db.execute(q).fetchall()))",
        # Numbers about many people
        'q = "SELECT team, AVG(salary) AS salary FROM staff GROUP BY team"\n'
        "say(str(db.execute(q).fetchall()))",
        'q = "SELECT SUM(net) AS net FROM payslips"\nsay(str(db.execute(q).fetchall()))',
        'staff = json.loads(Path("s.json").read_text())\n'
        "say(f\"{sum(p['salary'] for p in staff)}\")",
        'staff = json.loads(Path("s.json").read_text())\n'
        "say(f\"{statistics.mean(p['salary'] for p in staff)}\")",
        # What a job advert offers
        'rows = db.execute("SELECT title, salary FROM job_postings").fetchall()\nsay(str(rows))',
        'jobs = json.loads(Path("jobs.json").read_text())\n'
        "for job in jobs:\n    say(f\"{job['title']}: {job['salary']}\")",
        'posting = json.loads(Path("j.json").read_text())\nsay(f"{posting.get(\'salary\')}")',
        """
        from dataclasses import dataclass

        @dataclass
        class Vacancy:
            title: str
            salary: str

        for entry in json.loads(Path("v.json").read_text()):
            vacancy = Vacancy(**entry)
            say(f"{vacancy.title} {vacancy.salary}")
        """,
    ],
)
def test_what_is_not_the_pay_of_a_person(code: str) -> None:
    assert leaks(code) == set()


def test_a_full_host_name_in_a_log() -> None:
    code = """
        for host in json.loads(Path("inventory.json").read_text()):
            log.info("checking %s", host["fqdn"])
    """
    assert leaks(code) == {"hostname-in-log"}


def test_a_public_name_in_a_log() -> None:
    code = """
        for site in json.loads(Path("sites.json").read_text()):
            log.info("checking %s", site["public_fqdn"])
    """
    assert leaks(code) == set()
