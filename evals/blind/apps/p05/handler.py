"""POST /enrolments: stores the form and adds a first idea of the support a child needs."""

import json
import logging
import os
import uuid

import boto3

from suggest import suggest_support

logger = logging.getLogger()
logger.setLevel(logging.INFO)

table = boto3.resource("dynamodb", region_name="eu-central-1").Table(
    os.environ.get("ENROLMENTS_TABLE", "enrolments")
)

REQUIRED = ("child_name", "birth_date", "guardian_email", "guardian_phone", "street", "postcode", "grade")


def respond(status, body):
    return {
        "statusCode": status,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps(body),
    }


def handler(event, context):
    try:
        form = json.loads(event["body"])
    except (KeyError, TypeError, ValueError):
        return respond(400, {"error": "body must be JSON"})

    logger.info("enrolment form received: %s", form)

    missing = [name for name in REQUIRED if not form.get(name)]
    if missing:
        return respond(422, {"missing": missing})

    enrolment_id = uuid.uuid4().hex
    support = suggest_support(int(form["grade"]), form.get("message", "")[:2000])
    table.put_item(
        Item={
            "id": enrolment_id,
            **{name: str(form[name]) for name in REQUIRED},
            "message": form.get("message", ""),
            "suggested_support": support,
            "state": "new",
        }
    )
    logger.info("stored enrolment %s, support=%s", enrolment_id, support)
    return respond(201, {"id": enrolment_id})
