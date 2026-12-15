"""Explain yesterday's firewall export: python main.py 2026-11-30"""

import logging
import os
import sys

import boto3

from flows import Labels, read_flows, summarize

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
log = logging.getLogger("fwreport")

BUCKET = os.environ.get("EXPORT_BUCKET", "example-firewall-exports")
MODEL_ID = os.environ.get("MODEL_ID", "anthropic.claude-haiku-4-5-20251001-v1:0")


def explain(table: str) -> str:
    bedrock = boto3.client("bedrock-runtime", region_name="eu-west-1")
    result = bedrock.converse(
        modelId=MODEL_ID,
        system=[{"text": "You read firewall counts for a network team. Point out port scans, "
                         "machines that are denied over and over, and odd ports. Be brief."}],
        messages=[{"role": "user", "content": [{"text": table}]}],
        inferenceConfig={"maxTokens": 800},
    )
    return "".join(part.get("text", "") for part in result["output"]["message"]["content"])


def main(day: str) -> None:
    s3 = boto3.client("s3", region_name="eu-west-1")
    raw = s3.get_object(Bucket=BUCKET, Key=f"daily/{day}.csv")["Body"].read()
    flows = read_flows(raw)
    log.info("read %d flows for %s", len(flows), day)

    labels = Labels()
    text = explain(summarize(flows, labels))
    log.info("summary has %d characters, %d machines", len(text), len(labels.by_address))

    print(text)
    print()
    for address, label in labels.by_address.items():
        print(f"{label:>12}  {address}")


if __name__ == "__main__":
    main(sys.argv[1])
