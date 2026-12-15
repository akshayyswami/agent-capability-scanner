"""Writes first drafts of product texts from the raw supplier descriptions.

Looks for products without a draft, at most --limit per run. Editors go through
the drafts in the catalogue tool before anything is published.
"""

import argparse
import os
import sys

import boto3
from boto3.dynamodb.conditions import Attr

REGION = os.environ.get("AWS_REGION", "eu-west-1")
MODEL = "amazon.nova-pro-v1:0"

STYLE = """You write for an online shop for garden tools. 60 to 90 words, plain,
no superlatives. Name material, size and what the tool is for. Use only facts
from the supplier text. If the text is too thin, write TOO THIN."""


def todo(table, limit):
    # a scan is fine, the table has a few thousand items
    found = []
    args = {"FilterExpression": Attr("draft_text").not_exists() & Attr("supplier_text").exists()}
    while len(found) < limit:
        page = table.scan(**args)
        found += page["Items"]
        if "LastEvaluatedKey" not in page:
            break
        args["ExclusiveStartKey"] = page["LastEvaluatedKey"]
    return found[:limit]


def write(bedrock, product):
    stream = bedrock.converse_stream(
        modelId=MODEL,
        system=[{"text": STYLE}],
        messages=[
            {
                "role": "user",
                "content": [{"text": f"{product['title']}\n\n{product['supplier_text'][:8000]}"}],
            }
        ],
        inferenceConfig={"maxTokens": 400, "temperature": 0.4},
    )["stream"]
    parts = []
    for event in stream:
        if "contentBlockDelta" in event:
            parts.append(event["contentBlockDelta"]["delta"].get("text", ""))
            print(".", end="", flush=True)
    return "".join(parts).strip()


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--table", default="catalogue")
    parser.add_argument("--limit", type=int, default=25)
    args = parser.parse_args()

    table = boto3.resource("dynamodb", region_name=REGION).Table(args.table)
    bedrock = boto3.client("bedrock-runtime", region_name=REGION)
    skipped = 0
    for product in todo(table, args.limit):
        text = write(bedrock, product)
        if not text or "TOO THIN" in text:
            skipped += 1
            continue
        table.update_item(
            Key={"sku": product["sku"]},
            UpdateExpression="SET draft_text = :t, draft_state = :s",
            ExpressionAttributeValues={":t": text[:2000], ":s": "needs_editor"},
        )
        print(f" {product['sku']}")
    if skipped:
        print(f"{skipped} products need a better supplier text", file=sys.stderr)


if __name__ == "__main__":
    main()
