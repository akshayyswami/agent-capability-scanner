from datetime import datetime, timedelta, timezone

import boto3

KEEP_FOR = timedelta(days=14)

cloudformation = boto3.client("cloudformation", region_name="eu-west-1")


def _tags(stack):
    return {t["Key"]: t["Value"] for t in stack.get("Tags", [])}


def _last_change(stack):
    return stack.get("LastUpdatedTime") or stack["CreationTime"]


def is_expired_preview(stack):
    return (
        stack["StackName"].startswith("preview-")
        and _tags(stack).get("lifecycle") == "preview"
        and datetime.now(timezone.utc) - _last_change(stack) > KEEP_FOR
    )


def expired_previews():
    pages = cloudformation.get_paginator("describe_stacks").paginate()
    for page in pages:
        for stack in page["Stacks"]:
            if is_expired_preview(stack):
                yield {
                    "name": stack["StackName"],
                    "pull_request": _tags(stack).get("pull-request"),
                    "last_change": _last_change(stack).date().isoformat(),
                }


def delete_preview(name):
    found = cloudformation.describe_stacks(StackName=name)["Stacks"]
    if len(found) != 1 or not is_expired_preview(found[0]):
        return f"{name} is not an expired preview stack, left alone"
    cloudformation.delete_stack(StackName=found[0]["StackName"])
    return f"{name} is being deleted"
