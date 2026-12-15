"""Starts the standard warehouse reports on request and mails them to the people who read them."""

import os
import smtplib
import subprocess
import sys
from datetime import date, timedelta
from email.message import EmailMessage
from pathlib import Path
from typing import Literal

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

Kind = Literal["stock", "returns", "picking-errors"]


class ReportServer:
    scripts = {
        "stock": "stock_levels.py",
        "returns": "returns_by_reason.py",
        "picking-errors": "picking_errors.py",
    }
    readers = {
        "stock": "purchasing@warehouse.example.com",
        "returns": "quality@warehouse.example.com",
        "picking-errors": "shift-leads@warehouse.example.com",
    }
    longest = timedelta(days=92)

    def __init__(self, script_dir: Path, out_dir: Path):
        self.script_dir = script_dir
        self.out_dir = out_dir
        self.mcp = MCPServer("warehouse-reports")
        self.mcp.add_tool(self.run_report, description="Run a report over a period, both days included.")
        self.mcp.add_tool(self.finished_reports, description="Names of the report files that exist.")
        self.mcp.add_tool(self.mail_report, description="Mail a finished report to its usual readers.")

    def run_report(self, kind: Kind, first: date, last: date) -> str:
        if last < first or last - first > self.longest:
            raise ToolError("the period has to be between one day and three months")
        out = self.out_dir / f"{kind}_{first.isoformat()}_{last.isoformat()}.csv"
        command = [
            sys.executable,
            str(self.script_dir / self.scripts[kind]),
            "--from", first.isoformat(),
            "--to", last.isoformat(),
            "--out", str(out),
        ]
        self.out_dir.mkdir(parents=True, exist_ok=True)
        try:
            subprocess.run(command, check=True, capture_output=True, timeout=600)
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
            raise ToolError(f"the {kind} report did not finish") from None
        return out.name

    def finished_reports(self) -> list[str]:
        return sorted(p.name for p in self.out_dir.glob("*.csv"))

    def mail_report(self, name: str) -> str:
        if name not in self.finished_reports():
            raise ToolError("there is no such report")
        msg = EmailMessage()
        msg["From"] = "reports@warehouse.example.com"
        msg["To"] = self.readers[name.split("_")[0]]
        msg["Subject"] = f"Report {name.removesuffix('.csv')}"
        msg.set_content("The report is attached.")
        msg.add_attachment((self.out_dir / name).read_text(encoding="utf-8"), subtype="csv", filename=name)
        with smtplib.SMTP(os.environ.get("SMTP_HOST", "smtp.example.com")) as smtp:
            smtp.send_message(msg)
        return f"{name} was mailed"


if __name__ == "__main__":
    ReportServer(
        Path(os.environ.get("REPORT_SCRIPTS", "/opt/warehouse/reports")),
        Path(os.environ.get("REPORT_OUT", "/var/lib/warehouse/reports")),
    ).mcp.run()
