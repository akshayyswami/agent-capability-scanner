import os
import sqlite3

from flask import Flask, abort, g, jsonify, request, session

from assistant import chat
from orders import Orders

app = Flask(__name__)
app.secret_key = os.environ["SESSION_KEY"]


def db() -> sqlite3.Connection:
    if "db" not in g:
        g.db = sqlite3.connect(os.environ.get("SHOP_DB", "shop.db"))
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(_exc):
    con = g.pop("db", None)
    if con is not None:
        con.close()


@app.post("/api/order-chat")
def order_chat():
    customer_id = session.get("customer_id")
    if customer_id is None:
        abort(401)
    # the page keeps the conversation and sends it along every time
    history = [
        {"role": m["role"], "content": str(m["content"])[:2000]}
        for m in request.get_json()["messages"][-12:]
        if m.get("role") in ("user", "assistant")
    ]
    return jsonify(reply=chat(Orders(db(), customer_id), history))
