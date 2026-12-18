"""Jobs of the release script."""

from __future__ import annotations

import subprocess


class ReleaseNotes:
    name = "release-notes"
    description = "Print the commit subjects since the last tag."

    def __call__(self, repo: str) -> str:
        done = subprocess.run(
            ["git", "-C", repo, "log", "--format=%s", "-20"],
            capture_output=True,
            text=True,
            check=False,
        )
        return done.stdout


if __name__ == "__main__":
    print(ReleaseNotes()("."))
