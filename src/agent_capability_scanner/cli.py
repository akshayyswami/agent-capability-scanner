"""Command line interface. Thin: parse arguments, call core, print."""

from __future__ import annotations

import json
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Any

import typer

from agent_capability_scanner import __version__
from agent_capability_scanner.adapters.files import prefix_of, read_project
from agent_capability_scanner.core.analyze import analyze
from agent_capability_scanner.core.sarif import sarif
from agent_capability_scanner.core.scan import scan as scan_files

app = typer.Typer(help="agent-capability-scanner command line.", no_args_is_help=True)

ProjectPath = Annotated[
    Path, typer.Argument(exists=True, help="A project folder or one Python file.")
]
Output = Annotated[
    Path | None,
    typer.Option("--output", "-o", help="Write to this file instead of printing."),
]


class Format(StrEnum):
    json = "json"
    sarif = "sarif"


@app.callback()
def main() -> None:
    """agent-capability-scanner command line."""


@app.command()
def version() -> None:
    """Print the version."""
    typer.echo(__version__)


@app.command()
def graph(path: ProjectPath, output: Output = None) -> None:
    """Print the capability graph of a Python project as JSON."""
    project = read_project(path)
    _write(analyze(project.files, project.skipped), output)


@app.command()
def scan(
    path: ProjectPath,
    output_format: Annotated[
        Format, typer.Option("--format", "-f", help="Output format.")
    ] = Format.json,
    output: Output = None,
    exit_zero: Annotated[
        bool, typer.Option("--exit-zero", help="Exit 0 even when there are findings.")
    ] = False,
) -> None:
    """Find risky paths from outside text to side effects, and leaks into prompts and logs.

    Exit code: 0 for no findings, 1 for findings, 2 when there was nothing to scan. Parts of
    the code that could not be checked are listed, but do not change the exit code.
    """
    project = read_project(path)
    if not project.files and not project.skipped:
        typer.echo(f"no Python files in {path}", err=True)
        raise typer.Exit(2)
    result = scan_files(project.files, project.skipped)
    if output_format is Format.sarif:
        _write(sarif(result, __version__, prefix_of(path, Path.cwd())), output)
    else:
        _write(result, output)
    typer.echo(
        f"findings: {len(result['findings'])}, limited by code: {len(result['guarded'])},"
        f" not checked: {len(result['not_checked'])}",
        err=True,
    )
    if result["findings"] and not exit_zero:
        raise typer.Exit(1)


def _write(data: dict[str, Any], output: Path | None) -> None:
    text = json.dumps(data, indent=2) + "\n"
    if output is None:
        typer.echo(text, nl=False)
    else:
        output.write_text(text, encoding="utf-8")
