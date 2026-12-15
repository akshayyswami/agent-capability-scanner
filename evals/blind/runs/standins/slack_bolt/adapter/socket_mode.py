from slack_bolt import App


class SocketModeHandler:
    def __init__(self, app: App, app_token: str) -> None:
        self._app = app

    def start(self) -> None:
        self._app.deliver()
