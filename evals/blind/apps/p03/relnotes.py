"""relnotes v2.4.0 --since v2.3.1 --project tools/label-printer"""

import logging
import subprocess

import click
from openai import OpenAI

from forge import Forge

PROMPT = """Write release notes for users of a label printing tool.
Group the changes under New, Changed and Fixed. Leave out refactorings and
test changes. One line per change, plain words, no commit hashes."""


def commit_subjects(since, tag):
    out = subprocess.run(
        ["git", "log", "--no-merges", "--format=%s", f"{since}..{tag}"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    return [line for line in out.splitlines() if line.strip()]


def write_notes(subjects):
    client = OpenAI()
    answer = client.responses.create(
        model="gpt-5.4-mini",
        instructions=PROMPT,
        input="\n".join(f"- {s}" for s in subjects),
    )
    return answer.output_text.strip()


@click.command()
@click.argument("tag")
@click.option("--since", required=True, help="Tag of the previous release.")
@click.option("--project", required=True, help="owner/name on the forge.")
@click.option("--log-file", default="relnotes.log", show_default=True)
def main(tag, since, project, log_file):
    logging.basicConfig(
        filename=log_file,
        level=logging.INFO,
        format="%(asctime)s %(name)s %(levelname)s %(message)s",
    )
    subjects = commit_subjects(since, tag)
    if not subjects:
        raise click.ClickException(f"nothing between {since} and {tag}")
    notes = write_notes(subjects)
    click.echo(notes)
    link = Forge(project).create_release(tag, f"Release {tag}", notes)
    click.echo(f"\nDraft saved: {link}")


if __name__ == "__main__":
    main()
