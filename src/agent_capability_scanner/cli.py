"""Command line interface. Thin: parse arguments, call core, print."""

from __future__ import annotations

import typer

from agent_capability_scanner import __version__

app = typer.Typer(help="agent-capability-scanner command line.", no_args_is_help=True)


@app.callback()
def main() -> None:
    """agent-capability-scanner command line."""


@app.command()
def version() -> None:
    """Print the version."""
    typer.echo(__version__)
