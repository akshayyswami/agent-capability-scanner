"""Takes price changes out of supplier mails and puts them into the price list.

    prices review mails/*.txt
"""

import os
import sqlite3
from decimal import Decimal

import click
from anthropic import Anthropic
from pydantic import BaseModel


class PriceChange(BaseModel):
    sku: str
    new_price: float


class PriceChanges(BaseModel):
    changes: list[PriceChange]


def find_changes(client, text):
    reply = client.messages.parse(
        model="claude-sonnet-5-5",
        max_tokens=4000,
        system="Suppliers of a wholesaler announce new purchase prices by mail. List every article "
        "number with its new net price per unit in EUR.",
        messages=[{"role": "user", "content": text}],
        output_format=PriceChanges,
    )
    return reply.parsed_output.changes if reply.parsed_output else []


@click.group()
@click.option("--db", default=lambda: os.environ.get("PRICE_DB", "prices.db"))
@click.pass_context
def cli(ctx, db):
    ctx.obj = sqlite3.connect(db)
    ctx.obj.row_factory = sqlite3.Row


@cli.command()
@click.argument("sku")
@click.pass_obj
def show(con, sku):
    """Print the price history of an article."""
    for row in con.execute("SELECT price_cents, set_at FROM price_log WHERE sku = ? ORDER BY set_at", (sku,)):
        click.echo(f"{row['set_at']}  {row['price_cents'] / 100:9.2f}")


@cli.command()
@click.argument("mails", nargs=-1, type=click.File("r"))
@click.pass_obj
def review(con, mails):
    """Go through the changes one by one and save the ones you accept."""
    client = Anthropic()
    saved = 0
    for mail in mails:
        click.secho(click.format_filename(mail.name), bold=True)
        for change in find_changes(client, mail.read()):
            article = con.execute(
                "SELECT sku, name, price_cents FROM articles WHERE sku = ?", (change.sku,)
            ).fetchone()
            if article is None:
                click.echo(f"  unknown article number {change.sku!r}")
                continue
            # some suppliers quote three decimals
            cents = int((Decimal(str(change.new_price)) * 100).to_integral_value())
            old = article["price_cents"]
            if cents <= 0 or cents == old:
                continue
            line = f"  {article['sku']} {article['name']}: {old / 100:.2f} -> {cents / 100:.2f} ({(cents - old) / old:+.1%})"
            if not click.confirm(line, default=False):
                continue
            with con:
                con.execute("UPDATE articles SET price_cents = ? WHERE sku = ?", (cents, article["sku"]))
                con.execute(
                    "INSERT INTO price_log (sku, price_cents, set_at) VALUES (?, ?, datetime('now'))",
                    (article["sku"], cents),
                )
            saved += 1
    click.echo(f"{saved} prices saved")


if __name__ == "__main__":
    cli()
