"""Nightly clean-up of preview environments.

Previews may go after 14 days without a change. The model reads the pull request
first, so that one that is still being reviewed can stay a little longer.
"""

import os

import boto3
import requests
from botocore.exceptions import ClientError

from stacks import delete_preview, expired_previews

FORGE = os.environ.get("FORGE_API", "https://code.example.com/api/v1/repos/web/shop")

bedrock = boto3.client("bedrock-runtime", region_name="eu-west-1")


def spec(name, description, properties):
    schema = {"type": "object", "properties": properties, "required": list(properties)}
    return {"toolSpec": {"name": name, "description": description, "inputSchema": {"json": schema}}}


def pull_request(number):
    resp = requests.get(
        f"{FORGE}/pulls/{int(number)}",
        headers={"Authorization": f"token {os.environ['FORGE_TOKEN']}"},
        timeout=20,
    )
    if resp.status_code == 404:
        return "no such pull request"
    resp.raise_for_status()
    pr = resp.json()
    return f"{pr['title']} [{pr['state']}], updated {pr['updated_at']}\n\n{pr.get('body') or ''}"[:5000]


HANDLERS = {"pull_request": pull_request, "delete_preview": delete_preview}

TOOL_CONFIG = {
    "tools": [
        spec("pull_request", "Title, state and text of a pull request.", {"number": {"type": "integer"}}),
        spec("delete_preview", "Delete a preview environment.", {"name": {"type": "string"}}),
    ]
}


def call(use):
    try:
        text = HANDLERS[use["name"]](**use["input"])
        status = "success"
    except (KeyError, TypeError, ValueError, ClientError, requests.RequestException) as err:
        text, status = f"{type(err).__name__}", "error"
    return {"toolResult": {"toolUseId": use["toolUseId"], "content": [{"text": text}], "status": status}}


def main():
    previews = list(expired_previews())
    if not previews:
        print("nothing to clean up")
        return
    listing = "\n".join(f"- {p['name']}, PR {p['pull_request']}, last change {p['last_change']}" for p in previews)
    messages = [{"role": "user", "content": [{"text": f"Preview environments past 14 days:\n{listing}"}]}]
    stop = "tool_use"
    while stop == "tool_use":
        response = bedrock.converse(
            modelId="amazon.nova-pro-v1:0",
            system=[{"text": "Look at the pull request of every environment. Delete the environment unless "
                             "somebody is clearly still working on it. End with a short list."}],
            messages=messages,
            toolConfig=TOOL_CONFIG,
        )
        stop = response["stopReason"]
        message = response["output"]["message"]
        messages.append(message)
        uses = [c["toolUse"] for c in message["content"] if "toolUse" in c]
        if uses:
            messages.append({"role": "user", "content": [call(u) for u in uses]})
    print("\n".join(c["text"] for c in message["content"] if "text" in c))


if __name__ == "__main__":
    main()
