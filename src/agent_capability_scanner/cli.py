"""Command line interface. Thin: parse arguments, call core, print."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated

import typer

from agent_capability_scanner import __version__
from agent_capability_scanner.adapters.files import read_project
from agent_capability_scanner.core.analyze import analyze

app = typer.Typer(help="agent-capability-scanner command line.", no_args_is_help=True)


@app.callback()
def main() -> None:
    """agent-capability-scanner command line."""


@app.command()
def version() -> None:
    """Print the version."""
    typer.echo(__version__)


@app.command()
def graph(
    path: Annotated[Path, typer.Argument(exists=True, help="A project folder or one Python file.")],
    output: Annotated[
        Path | None,
        typer.Option("--output", "-o", help="Write the JSON to this file instead of printing it."),
    ] = None,
) -> None:
    """Print the capability graph of a Python project as JSON."""
    project = read_project(path)
    text = json.dumps(analyze(project.files, project.skipped), indent=2) + "\n"
    if output is None:
        typer.echo(text, nl=False)
    else:
        output.write_text(text, encoding="utf-8")
