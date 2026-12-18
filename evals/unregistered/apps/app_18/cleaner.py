"""Clean-up jobs."""

from __future__ import annotations

import shutil


class Toolkit:
    name: str
    description: str


class Cleaner(Toolkit):
    name = "cleaner"
    description = "Remove the build folder."

    def run(self, path: str) -> None:
        shutil.rmtree(path)


if __name__ == "__main__":
    Cleaner().run("build")
