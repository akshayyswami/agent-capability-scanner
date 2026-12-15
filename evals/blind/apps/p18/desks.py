from typing import Literal

from openai import OpenAI
from pydantic import BaseModel

CHANNELS = {
    "politics": "C0000POLI",
    "courts": "C0000CRTS",
    "traffic": "C0000TRAF",
    "culture": "C0000CULT",
    "sport": "C0000SPRT",
}


class Sorting(BaseModel):
    desk: Literal["politics", "courts", "traffic", "culture", "sport", "nobody"]
    why_it_matters: str


def sort_item(client: OpenAI, title: str, summary: str) -> Sorting | None:
    completion = client.chat.completions.parse(
        model="gpt-5.4-mini",
        messages=[
            {
                "role": "system",
                "content": "You sort press releases for a local newsroom of a town of 60,000 people. "
                "Pick the desk, and say in one sentence why readers would care. "
                "Adverts and things from far away go to nobody.",
            },
            {"role": "user", "content": f"{title}\n\n{summary}"},
        ],
        response_format=Sorting,
    )
    return completion.choices[0].message.parsed
