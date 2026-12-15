"""Looks at failed CI jobs and runs the ones again that failed for reasons outside the code."""

import asyncio
import json
import logging
import os

import httpx
from openai import AsyncOpenAI

CI = os.environ.get("CI_URL", "https://ci.example.com/api")
PROJECTS = os.environ.get("CI_PROJECTS", "storefront,checkout").split(",")
MAX_ATTEMPTS = 3
PAUSE = 120

log = logging.getLogger("flaky")
llm = AsyncOpenAI()

INSTRUCTIONS = """You get the end of the log of a failed CI job. Decide whether the failure
comes from the code under test ("real") or from something else, such as a registry
that did not answer, a timeout or a full disk ("flaky").
Answer as JSON: {"verdict": "real" or "flaky", "reason": "one short sentence"}"""


async def judge(tail: str) -> dict:
    completion = await llm.chat.completions.create(
        model="gpt-5.4-mini",
        response_format={"type": "json_object"},
        messages=[
            {"role": "system", "content": INSTRUCTIONS},
            {"role": "user", "content": tail},
        ],
    )
    try:
        answer = json.loads(completion.choices[0].message.content or "")
    except ValueError:
        return {}
    return answer if isinstance(answer, dict) else {}


async def look_at(http: httpx.AsyncClient, job: dict) -> None:
    trace = await http.get(f"/jobs/{job['id']}/log")
    trace.raise_for_status()
    answer = await judge(trace.text[-12_000:])
    if answer.get("verdict") != "flaky":
        return
    resp = await http.post(f"/jobs/{job['id']}/retry")
    log.info("job %s attempt %s: retry -> %s", job["id"], job["attempt"], resp.status_code)


async def sweep(http: httpx.AsyncClient, seen: set[tuple[int, int]]) -> None:
    for project in PROJECTS:
        listing = await http.get(f"/projects/{project}/jobs", params={"state": "failed", "limit": 20})
        listing.raise_for_status()
        # a retried job keeps its id and gets a new attempt number
        fresh = [
            job
            for job in listing.json()
            if job["attempt"] < MAX_ATTEMPTS and (job["id"], job["attempt"]) not in seen
        ]
        seen.update((job["id"], job["attempt"]) for job in fresh)
        await asyncio.gather(*(look_at(http, job) for job in fresh))


async def main() -> None:
    seen: set[tuple[int, int]] = set()
    headers = {"Private-Token": os.environ["CI_TOKEN"]}
    async with httpx.AsyncClient(base_url=CI, headers=headers, timeout=30) as http:
        while True:
            try:
                await sweep(http, seen)
            except httpx.HTTPError as err:
                log.warning("sweep stopped: %s", type(err).__name__)
            await asyncio.sleep(PAUSE)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    asyncio.run(main())
