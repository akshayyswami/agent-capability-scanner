"""Stands in for the part of Flask that p34 uses. `Flask.ask` takes the place of a browser."""

from __future__ import annotations

from collections.abc import Callable
from types import SimpleNamespace
from typing import Any


class _Context(SimpleNamespace):
    def __contains__(self, name: str) -> bool:
        return name in vars(self)

    def pop(self, name: str, default: Any = None) -> Any:
        return vars(self).pop(name, default)


g = _Context()
session: dict[str, Any] = {}
request = SimpleNamespace(get_json=lambda: None)


class HTTPError(Exception):
    """Ends a request with a status."""


def abort(status: int) -> None:
    raise HTTPError(status)


def jsonify(**values: Any) -> dict[str, Any]:
    return values


class Flask:
    def __init__(self, name: str) -> None:
        self.secret_key = ""
        self.routes: dict[str, Callable[[], Any]] = {}
        self.teardown: list[Callable[[BaseException | None], None]] = []

    def post(self, path: str) -> Callable[[Callable[[], Any]], Callable[[], Any]]:
        def register(view: Callable[[], Any]) -> Callable[[], Any]:
            self.routes[path] = view
            return view

        return register

    def teardown_appcontext(self, done: Callable[[BaseException | None], None]) -> None:
        self.teardown.append(done)

    def ask(self, path: str, body: Any, signed_in: dict[str, Any]) -> Any:
        """Post JSON to the app. `signed_in` is the session, which the app itself has signed."""
        session.clear()
        session.update(signed_in)
        request.get_json = lambda: body
        try:
            return self.routes[path]()
        finally:
            for done in self.teardown:
                done(None)
