import os

import boto3

s3 = boto3.client("s3", region_name="eu-central-1")
vendors = boto3.resource("dynamodb", region_name="eu-central-1").Table(os.environ.get("VENDOR_TABLE", "vendors"))
letters = boto3.resource("dynamodb", region_name="eu-central-1").Table(os.environ.get("LETTER_TABLE", "letters"))


def fetch(bucket: str, key: str) -> bytes:
    return s3.get_object(Bucket=bucket, Key=key)["Body"].read()


def note(key: str, subject: str, summary: str) -> str:
    letters.put_item(Item={"letter": key, "subject": subject, "summary": summary, "state": "read"})
    return "noted"


def change_bank_details(vendor_no: str, iban: str, bic: str) -> str:
    vendors.update_item(
        Key={"vendor_no": vendor_no},
        UpdateExpression="SET iban = :i, bic = :b",
        ExpressionAttributeValues={":i": iban, ":b": bic},
    )
    return f"bank details of vendor {vendor_no} changed"
