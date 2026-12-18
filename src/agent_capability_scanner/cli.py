"""Command line interface. Thin: parse arguments, call core, print."""

from __future__ import annotations

import json
import os
import signal
import traceback
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Any, NoReturn

import typer

from agent_capability_scanner import __version__
from agent_capability_scanner.adapters.files import prefix_of, read_project
from agent_capability_scanner.core.analyze import analyze
from agent_capability_scanner.core.report import markdown
from agent_capability_scanner.core.review import REPRODUCED, Review, ReviewError, parse
from agent_capability_scanner.core.sarif import sarif
from agent_capability_scanner.core.scan import scan as scan_files
from agent_capability_scanner.core.unregistered import KIND as UNREGISTERED

# A reproduction prints this on a line of its own when the side effect was recorded.
SHOWN = "REPRODUCED"
# The skill keeps its scripts and reports here, inside the scanned project.
REVIEW_FOLDER = ".acs-review"
# Seconds. Some code takes the analysis far longer than its size suggests.
TIMEOUT = 600

app = typer.Typer(help="agent-capability-scanner command line.", no_args_is_help=True)

ProjectPath = Annotated[
    Path, typer.Argument(exists=True, help="A project folder or one Python file.")
]
Output = Annotated[
    Path | None,
    typer.Option("--output", "-o", help="Write to this file instead of printing."),
]
Seconds = Annotated[
    int,
    typer.Option(
        "--timeout",
        min=0,
        help="Stop after this many seconds, with exit code 2. 0 is no limit. Not on Windows.",
    ),
]


class Format(StrEnum):
    json = "json"
    sarif = "sarif"
    markdown = "markdown"


@app.callback()
def main() -> None:
    """agent-capability-scanner command line."""


@app.command()
def version() -> None:
    """Print the version."""
    typer.echo(__version__)


@app.command()
def graph(path: ProjectPath, output: Output = None, timeout: Seconds = TIMEOUT) -> None:
    """Print the capability graph of a Python project as JSON."""
    if output is not None:
        _refuse_links(output, path)
    try:
        with _within(timeout):
            project = read_project(path)
            found = analyze(project.files, project.skipped, project.package)
    except _OutOfTime:
        _too_slow(timeout)
    except Exception as error:
        _crashed(path, error)
    _write(found, output)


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
    review: Annotated[
        Path | None,
        typer.Option(
            exists=True,
            dir_okay=False,
            help="A review of the findings, to show in the Markdown report.",
        ),
    ] = None,
    timeout: Seconds = TIMEOUT,
) -> None:
    """Find risky paths from outside text to side effects, and leaks into prompts and logs.

    Exit code: 0 for no findings, 1 for findings, 2 when there was nothing to scan or the
    scan did not finish. Code it could not check is listed. It gives exit code 2 only when a
    limit of the scanner is the reason.
    """
    if review is not None and output_format is not Format.markdown:
        _fail("--review is shown in a report: use it with --format markdown")
    if output is not None:
        _refuse_links(output, path)
    try:
        with _within(timeout):
            project = read_project(path)
            unread = any(name.endswith(".py") for name, _ in project.skipped)
            if not project.files and not unread:
                typer.echo(f"no Python files in {path}", err=True)
                raise typer.Exit(2)
            result = scan_files(project.files, project.skipped, project.package)
    except typer.Exit:
        raise
    except _OutOfTime:
        _too_slow(timeout)
    except Exception as error:
        _crashed(path, error)
    if output_format is Format.sarif:
        _write(sarif(result, __version__, prefix_of(path, Path.cwd())), output)
    elif output_format is Format.markdown:
        reviews = _reviews(review, {f["id"] for f in result["findings"]})
        _write_text(markdown(result, __version__, path.resolve().name, reviews), output)
    else:
        _write(result, output)
    summary = (
        f"findings: {len(result['findings'])}, limited by code: {len(result['guarded'])},"
        f" not checked: {len(result['not_checked'])}"
    )
    tools = sum(1 for note in result["not_checked"] if note.get("kind") == UNREGISTERED)
    if tools:
        summary += f", unregistered tools: {tools}"
    typer.echo(summary, err=True)
    if not result["complete"]:
        _fail("the scan did not finish: it hit one of its limits, listed under not_checked")
    if result["findings"] and not exit_zero:
        raise typer.Exit(1)


def _reviews(review: Path | None, known: set[str]) -> dict[str, Review]:
    if review is None:
        return {}
    try:
        found = parse(json.loads(review.read_text(encoding="utf-8")), known)
    except (ReviewError, json.JSONDecodeError, UnicodeDecodeError) as error:
        _fail(f"{review}: {error}")
    folder = review.parent.resolve()
    for entry in found.values():
        if entry.verdict != REPRODUCED:
            continue
        for name in (entry.script, entry.output):
            path = (folder / name).resolve()
            if not path.is_relative_to(folder) or not path.is_file():
                _fail(f"{review}: there is no file {name} in its folder")
        printed = (folder / entry.output).read_text(encoding="utf-8", errors="replace")
        if SHOWN not in printed.splitlines():
            _fail(f"{review}: {entry.output} has no line that is exactly {SHOWN}")
    return found


class _OutOfTime(BaseException):
    """Not an Exception, so that nothing which recovers from errors can swallow it."""


@contextmanager
def _within(seconds: int) -> Iterator[None]:
    """Interrupt what runs inside after `seconds`, in a regular expression too."""
    if not seconds or not hasattr(signal, "SIGALRM"):  # Windows has no such signal
        yield
        return

    def stop(number: int, frame: object) -> None:
        raise _OutOfTime

    before = signal.signal(signal.SIGALRM, stop)
    signal.alarm(seconds)
    try:
        yield
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, before)


def _too_slow(seconds: int) -> NoReturn:
    _fail(f"the scan did not finish within {seconds} seconds; --timeout sets the limit")


def _refuse_links(output: Path, scanned: Path) -> None:
    """Stop before writing through a symbolic link that the scanned project may have planted.

    That is the file itself, a folder on the way to it inside the scanned or the current folder,
    and anything in the review folder, where the skill goes on to write more files.
    """
    target = _absolute(output)
    roots = [_absolute(scanned if scanned.is_dir() else scanned.parent), _absolute(Path())]
    folders = [
        folder
        for folder in target.parents
        if folder.name == REVIEW_FOLDER
        or any(folder != root and folder.is_relative_to(root) for root in roots)
    ]
    _stop_at_a_link(output, [target, *folders])
    # Nothing on the way is a link, so looking inside the review folder stays inside it.
    for folder in folders:
        if folder.name == REVIEW_FOLDER:
            inside = (top / name for top, dirs, names in folder.walk() for name in dirs + names)
            _stop_at_a_link(output, inside)


def _stop_at_a_link(output: Path, paths: Iterable[Path]) -> None:
    for path in paths:
        if path.is_symlink():
            _fail(f"not writing to {output}: {path} is a symbolic link")


def _absolute(path: Path) -> Path:
    # Path.resolve() would follow the very link that is looked for.
    return Path(os.path.abspath(path))  # noqa: PTH100


def _crashed(path: Path, error: Exception) -> NoReturn:
    # An exit code of 1 means "there are findings", so a crash must not end with it.
    traceback.print_exc()
    _fail(f"could not scan {path}: {type(error).__name__}")


def _fail(message: str) -> NoReturn:
    typer.echo(message, err=True)
    raise typer.Exit(2)


def _write(data: dict[str, Any], output: Path | None) -> None:
    _write_text(json.dumps(data, indent=2) + "\n", output)


def _write_text(text: str, output: Path | None) -> None:
    if output is None:
        typer.echo(text, nl=False)
    else:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(text, encoding="utf-8")
