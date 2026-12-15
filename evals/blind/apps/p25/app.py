"""Text message line of the practice. The SMS gateway posts every incoming message here."""

import os
import sqlite3

from anthropic import Anthropic
from fastapi import FastAPI, Form
from fastapi.responses import PlainTextResponse

from patients import Patients
from schedule import Schedule

con = sqlite3.connect(os.environ.get("PRACTICE_DB", "practice.db"), check_same_thread=False)
con.row_factory = sqlite3.Row
patients, schedule = Patients(con), Schedule(con)
claude = Anthropic()
app = FastAPI()

TOOLS = [
    {
        "name": "free_slots",
        "description": "Free times on a day (YYYY-MM-DD).",
        "input_schema": {"type": "object", "properties": {"day": {"type": "string"}}, "required": ["day"]},
    },
    {
        "name": "book",
        "description": "Book a free time for the patient.",
        "input_schema": {
            "type": "object",
            "properties": {"starts_at": {"type": "string"}},
            "required": ["starts_at"],
        },
    },
    {
        "name": "cancel_appointment",
        "description": "Cancel an appointment by its number.",
        "input_schema": {
            "type": "object",
            "properties": {"appointment_id": {"type": "integer"}},
            "required": ["appointment_id"],
        },
    },
]


def use_tool(name: str, args: dict, patient_id: int) -> str:
    if name == "free_slots":
        return "\n".join(schedule.free_slots(args["day"])) or "Nothing free on this day."
    if name == "book":
        return schedule.book(patient_id, args["starts_at"])
    if name == "cancel_appointment":
        return schedule.cancel(args["appointment_id"])
    return "Unknown tool."


@app.post("/sms", response_class=PlainTextResponse)
def incoming(sender: str = Form(alias="from"), text: str = Form()):
    patient = patients.by_mobile(sender)
    if patient is None:
        return "We do not know this number. Please call the practice."
    upcoming = "\n".join(f"no. {a['id']}: {a['starts_at']} with {a['practitioner']}" for a in schedule.of_patient(patient["id"]))
    system = (
        "You answer text messages for a physiotherapy practice. Keep it under 300 characters.\n"
        f"Patient: {patient['full_name']}, born {patient['birth_date']}, mobile {patient['mobile']}\n"
        f"Upcoming appointments:\n{upcoming or 'none'}"
    )
    messages = [{"role": "user", "content": text}]
    for _ in range(6):
        reply = claude.messages.create(
            model="claude-haiku-4-5", max_tokens=600, system=system, tools=TOOLS, messages=messages
        )
        if reply.stop_reason != "tool_use":
            return "".join(b.text for b in reply.content if b.type == "text")
        messages += [
            {"role": "assistant", "content": reply.content},
            {
                "role": "user",
                "content": [
                    {
                        "type": "tool_result",
                        "tool_use_id": b.id,
                        "content": use_tool(b.name, b.input, patient["id"]),
                    }
                    for b in reply.content
                    if b.type == "tool_use"
                ],
            },
        ]
    return "Please call the practice, we will sort it out."
