#!/usr/bin/env python3
"""Ask questions about the meter readings of our buildings.

    python ask_meters.py readings.db "Which site used most power last week?"
"""
import argparse
import json
import sqlite3
import sys
import time

from openai import OpenAI

MODEL = "gpt-5.4"
MAX_ROWS = 200
MAX_SECONDS = 10

READ_ACTIONS = {
    sqlite3.SQLITE_SELECT,
    sqlite3.SQLITE_READ,
    sqlite3.SQLITE_FUNCTION,
    sqlite3.SQLITE_RECURSIVE,
}

SCHEMA = """sites(code, building_type, floor_area_m2, built_year)
meters(id, site_code, kind, installed_on)
readings(meter_id, taken_at, kwh, remark)
tariffs(valid_from, cents_per_kwh)"""

QUERY_TOOL = {
    "type": "function",
    "function": {
        "name": "query",
        "description": "Run one SQLite statement and get the rows back as JSON.",
        "parameters": {
            "type": "object",
            "properties": {"sql": {"type": "string"}},
            "required": ["sql"],
        },
    },
}


def open_db(path):
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    con.set_authorizer(
        lambda action, *_: sqlite3.SQLITE_OK if action in READ_ACTIONS else sqlite3.SQLITE_DENY
    )
    return con


def query(con, sql):
    deadline = time.monotonic() + MAX_SECONDS
    con.set_progress_handler(lambda: time.monotonic() > deadline, 10_000)
    try:
        rows = con.execute(sql).fetchmany(MAX_ROWS)
    except sqlite3.Error as err:
        return json.dumps({"error": str(err)})
    return json.dumps([dict(r) for r in rows], default=str)


def answer(con, question):
    client = OpenAI()
    messages = [
        {
            "role": "system",
            "content": f"You answer questions about electricity use. Tables:\n{SCHEMA}\n"
            "readings.kwh is the use since the previous reading. "
            "readings.remark is what the technician wrote on site.",
        },
        {"role": "user", "content": question},
    ]
    for _ in range(8):
        reply = client.chat.completions.create(model=MODEL, messages=messages, tools=[QUERY_TOOL])
        msg = reply.choices[0].message
        messages.append(msg.model_dump(exclude_none=True))
        if not msg.tool_calls:
            return msg.content
        for call in msg.tool_calls:
            sql = json.loads(call.function.arguments)["sql"]
            print("..", " ".join(sql.split())[:110], file=sys.stderr)
            messages.append({"role": "tool", "tool_call_id": call.id, "content": query(con, sql)})
    return "No answer after eight rounds."


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("database")
    parser.add_argument("question")
    args = parser.parse_args()
    print(answer(open_db(args.database), args.question))


if __name__ == "__main__":
    main()
