"""Weekly report."""

from __future__ import annotations

from pathlib import Path


class ReportWriter:
    name = "report"
    description = "Write the weekly report."

    def run(self, path: str, text: str) -> None:
        Path(path).write_text(text)


if __name__ == "__main__":
    ReportWriter().run("report.txt", "done")
