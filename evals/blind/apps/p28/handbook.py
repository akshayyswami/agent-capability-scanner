import os

import boto3

agent_runtime = boto3.client("bedrock-agent-runtime", region_name="eu-central-1")


def passages(question: str, count: int = 4) -> list[str]:
    """Passages from the office handbook that fit the question."""
    found = agent_runtime.retrieve(
        knowledgeBaseId=os.environ["HANDBOOK_KB_ID"],
        retrievalQuery={"text": question[:1000]},
        retrievalConfiguration={"vectorSearchConfiguration": {"numberOfResults": count}},
    )
    return [hit["content"]["text"] for hit in found["retrievalResults"]]
