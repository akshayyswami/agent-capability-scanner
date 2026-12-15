"""Find out why a deployment does not come up.

    python doctor.py            check and explain
    python doctor.py --raw      only the check results
"""

import json
import shutil
import smtplib
import sys
from dataclasses import asdict

import boto3
import requests

from settings import Settings

MODEL_ID = "anthropic.claude-sonnet-4-6"


def check_http(s: Settings) -> str:
    resp = requests.get(f"{s.public_url}/healthz", timeout=s.request_timeout)
    return f"status {resp.status_code}, {resp.elapsed.total_seconds():.2f}s"


def check_smtp(s: Settings) -> str:
    with smtplib.SMTP(s.smtp_host, 587, timeout=10) as smtp:
        smtp.starttls()
        smtp.login(s.smtp_user, s.smtp_password)
    return "login ok"


def check_disk(s: Settings) -> str:
    usage = shutil.disk_usage("/")
    return f"{usage.free / usage.total:.0%} free"


CHECKS = {"http": check_http, "smtp": check_smtp, "disk": check_disk}


def run_checks(s: Settings) -> dict[str, str]:
    results = {}
    for name, check in CHECKS.items():
        try:
            results[name] = check(s)
        except Exception as err:
            results[name] = f"failed: {type(err).__name__}: {err}"
    return results


def diagnose(s: Settings, results: dict[str, str]) -> str:
    question = (
        "A deployment of our web shop was checked. Say what is most likely wrong and what to try first.\n\n"
        f"Settings:\n{json.dumps(asdict(s), indent=2)}\n\n"
        f"Checks:\n{json.dumps(results, indent=2)}"
    )
    runtime = boto3.client("bedrock-runtime", region_name=s.region)
    response = runtime.invoke_model(
        modelId=MODEL_ID,
        contentType="application/json",
        body=json.dumps(
            {
                "anthropic_version": "bedrock-2023-05-31",
                "max_tokens": 700,
                "messages": [{"role": "user", "content": question}],
            }
        ),
    )
    return json.loads(response["body"].read())["content"][0]["text"]


if __name__ == "__main__":
    settings = Settings()
    outcome = run_checks(settings)
    for key, value in outcome.items():
        print(f"{key:6} {value}")
    if "--raw" not in sys.argv:
        print()
        print(diagnose(settings, outcome))
