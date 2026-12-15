import uuid

import uvicorn
from starlette.applications import Starlette
from starlette.routing import WebSocketRoute
from starlette.websockets import WebSocket, WebSocketDisconnect

from agent import graph, parcels


async def chat(ws: WebSocket) -> None:
    recipient = parcels.recipient_for(ws.cookies.get("parcel_session", ""))
    if recipient is None:
        await ws.close(code=4401)
        return
    await ws.accept()
    config = {"configurable": {"thread_id": uuid.uuid4().hex}, "recursion_limit": 12}
    try:
        while True:
            text = (await ws.receive_text())[:2000]
            state = await graph.ainvoke({"messages": [("user", text)], "recipient_id": recipient}, config)
            await ws.send_text(state["messages"][-1].text)
    except WebSocketDisconnect:
        pass


app = Starlette(routes=[WebSocketRoute("/chat", chat)])

if __name__ == "__main__":
    uvicorn.run(app, port=8055)
