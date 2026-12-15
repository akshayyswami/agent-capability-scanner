import json

import boto3

SUPPORT = ["reading", "maths", "language", "mobility", "none"]

runtime = boto3.client("bedrock-runtime", region_name="eu-central-1")


def suggest_support(grade: int, message: str) -> list[str]:
    """Ask the model which kind of support the free text points to."""
    reply = runtime.converse(
        modelId="amazon.nova-lite-v1:0",
        system=[
            {
                "text": "Parents write a few lines when they enrol a child. Pick the kinds of "
                f"support that fit from {SUPPORT}. Answer with a JSON list of words only."
            }
        ],
        messages=[{"role": "user", "content": [{"text": f"Grade {grade}\n\n{message}"}]}],
        inferenceConfig={"maxTokens": 100, "temperature": 0},
    )
    text = reply["output"]["message"]["content"][0]["text"]
    try:
        words = json.loads(text)
    except ValueError:
        return []
    return [w for w in words if w in SUPPORT] if isinstance(words, list) else []
