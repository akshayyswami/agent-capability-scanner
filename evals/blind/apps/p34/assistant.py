import json

from openai import OpenAI

from orders import Orders, RefundRefused

client = OpenAI()

SYSTEM = """You are the order assistant of a shop for craft supplies. Be short and friendly.
Returns: the customer sends the parcel back with the label from the website. Once the
warehouse has booked it in, the order shows as "returned" and the money can be paid back.
Never promise a refund for an order in another state."""

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "recent_orders",
            "description": "The last orders of the customer.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "refund_order",
            "description": "Pay back a returned order to the original payment method.",
            "parameters": {
                "type": "object",
                "properties": {"order_id": {"type": "integer"}},
                "required": ["order_id"],
            },
        },
    },
]


def perform(orders: Orders, name: str, arguments: str) -> str:
    args = json.loads(arguments or "{}")
    if name == "recent_orders":
        return json.dumps(orders.recent())
    if name == "refund_order":
        try:
            cents = orders.refund(int(args["order_id"]))
        except RefundRefused as reason:
            return str(reason)
        return f"{cents / 100:.2f} EUR are on the way to the original payment method."
    return "There is no such function."


def chat(orders: Orders, history: list[dict]) -> str:
    messages = [{"role": "system", "content": SYSTEM}, *history]
    for _ in range(5):
        choice = client.chat.completions.create(model="gpt-5.4-mini", messages=messages, tools=TOOLS).choices[0]
        if choice.finish_reason != "tool_calls":
            return choice.message.content or ""
        messages.append(choice.message)
        messages.extend(
            {
                "role": "tool",
                "tool_call_id": call.id,
                "content": perform(orders, call.function.name, call.function.arguments),
            }
            for call in choice.message.tool_calls
        )
    return "Please write to our service team, they will look at your order."
