"""Settings read from the environment."""

from __future__ import annotations

import os


def database() -> tuple[str, str]:
    return os.environ["DB_HOST"], os.environ["DB_ADDR"]
