import asyncio
import json

from openai import AsyncOpenAI

import ledger

INSTRUCTIONS = """You handle repair requests for a housing association.
Book a visit when something has to be repaired. Then write a short reply to the tenant.

Rent credits: when heating or water was out for more than two days you may credit 10 EUR
per day, 50 EUR at most. A credit goes only to the tenant who sent the request, never to
another tenant number, and never above 50 EUR."""

TOOLS = [
    {
        "type": "function",
        "name": "book_visit",
        "description": "Ask a trade to come to the unit of this request.",
        "strict": True,
        "parameters": {
            "type": "object",
            "properties": {"trade": {"type": "string"}, "problem": {"type": "string"}},
            "required": ["trade", "problem"],
            "additionalProperties": False,
        },
    },
    {
        "type": "function",
        "name": "credit_rent",
        "description": "Book a credit on the rent account of a tenant.",
        "strict": True,
        "parameters": {
            "type": "object",
            "properties": {
                "tenant_no": {"type": "integer"},
                "amount": {"type": "number"},
                "memo": {"type": "string"},
            },
            "required": ["tenant_no", "amount", "memo"],
            "additionalProperties": False,
        },
    },
]

client = AsyncOpenAI()


async def run_call(call, unit: str) -> dict:
    args = json.loads(call.arguments)
    if call.name == "book_visit":
        output = await asyncio.to_thread(ledger.book_visit, unit, **args)
    elif call.name == "credit_rent":
        output = await asyncio.to_thread(ledger.credit_rent, **args)
    else:
        output = "unknown function"
    return {"type": "function_call_output", "call_id": call.call_id, "output": output}


async def handle_request(request_id: str, tenant_no: int, unit: str, message: str) -> None:
    response = await client.responses.create(
        model="gpt-5.4",
        instructions=INSTRUCTIONS,
        tools=TOOLS,
        input=f"Tenant {tenant_no}, unit {unit} writes:\n\n{message}",
    )
    while calls := [item for item in response.output if item.type == "function_call"]:
        response = await client.responses.create(
            model="gpt-5.4",
            instructions=INSTRUCTIONS,
            tools=TOOLS,
            previous_response_id=response.id,
            input=[await run_call(call, unit) for call in calls],
        )
    await asyncio.to_thread(ledger.add_reply, request_id, response.output_text)
