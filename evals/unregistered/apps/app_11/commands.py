"""Commands for the on-call helper."""

from __future__ import annotations

import subprocess


class GitLog:
    name = "git_log"
    description = "Show the latest commits of a repository."
    input_schema = {
        "type": "object",
        "properties": {"repo": {"type": "string"}},
        "required": ["repo"],
    }

    def __call__(self, repo: str) -> str:
        done = subprocess.run(
            ["git", "-C", repo, "log", "-5"], capture_output=True, text=True, check=False
        )
        return done.stdout
