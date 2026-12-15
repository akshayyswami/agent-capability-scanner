import os

import psycopg
from psycopg.rows import dict_row


def connect():
    return psycopg.connect(os.environ["CLAIMS_DSN"], row_factory=dict_row, autocommit=True)


def open_claims(con):
    return con.execute(
        "SELECT c.id, c.policy_no, c.kind, c.statement, c.claimed_amount, p.cover_limit "
        "FROM claims c JOIN policies p USING (policy_no) WHERE c.state = 'open' ORDER BY c.filed_at"
    ).fetchall()


def set_state(con, claim_id, state, reason):
    con.execute("UPDATE claims SET state = %s, reason = %s WHERE id = %s", (state, reason, claim_id))
