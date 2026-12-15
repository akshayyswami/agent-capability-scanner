"""Stands in for the part of FastAPI that p25 uses: a form that is posted to a function."""

from __future__ import annotations

import inspect
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import Response


@dataclass(frozen=True)
class Form:
    alias: str | None = None


class FastAPI(Starlette):
    def post(self, path: str, response_class: type[Response]) -> Callable[..., Any]:
        def register(view: Callable[..., Any]) -> Callable[..., Any]:
            fields = inspect.signature(view).parameters.items()

            async def endpoint(request: Request) -> Response:
                form = await request.form()
                values = {name: form[field.default.alias or name] for name, field in fields}
                return response_class(await run_in_threadpool(view, **values))

            self.add_route(path, endpoint, methods=["POST"])
            return view

        return register
