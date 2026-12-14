"""Text helpers."""

from __future__ import annotations

import re


def redact(text: str, *values: str) -> str:
    for value in filter(None, values):
        forms = [value, value.split(".")[0]] if value[0].isalpha() else [value]
        for form in forms:
            text = re.sub(re.escape(form), "[hidden]", text, flags=re.IGNORECASE)
    return text
