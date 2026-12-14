"""Settings read from the environment."""

from __future__ import annotations

import os


def billing_key() -> str:
    return os.environ["BILLING_API_KEY"]
