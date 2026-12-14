"""Look up help articles."""

from __future__ import annotations

import os
import re
from pathlib import Path


def words(text: str) -> set[str]:
    return {word for word in re.findall(r"\w+", text.lower()) if len(word) > 3}


def search(query: str) -> list[str]:
    folder = Path(os.environ["KB_DIR"])
    articles = [path.read_text(encoding="utf-8") for path in sorted(folder.glob("*.md"))]
    return [text for text in articles if words(query) & words(text)]
