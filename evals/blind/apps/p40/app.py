"""Receives the repair form of the tenant website."""

import uuid

from starlette.applications import Starlette
from starlette.background import BackgroundTask
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from assistant import handle_request


async def repair_request(request: Request) -> JSONResponse:
    form = await request.form()
    try:
        tenant_no = int(form["tenant_no"])
        unit = str(form["unit"])[:20]
        message = str(form["message"])[:5000]
    except (KeyError, ValueError):
        return JSONResponse({"error": "tenant_no, unit and message are needed"}, status_code=422)
    request_id = uuid.uuid4().hex
    return JSONResponse(
        {"request": request_id},
        status_code=202,
        background=BackgroundTask(handle_request, request_id, tenant_no, unit, message),
    )


app = Starlette(routes=[Route("/repairs", repair_request, methods=["POST"])])
