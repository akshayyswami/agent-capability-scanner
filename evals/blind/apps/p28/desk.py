import os

import requests

COMPONENTS = {
    "heating": "Heating and air",
    "lighting": "Electrical",
    "furniture": "Furniture",
    "cleaning": "Cleaning",
    "access": "Keys and badges",
}


class FacilitiesDesk:
    url = os.environ.get("TRACKER_URL", "https://tracker.example.com")

    def __init__(self):
        self.http = requests.Session()
        self.http.auth = (os.environ["TRACKER_USER"], os.environ["TRACKER_TOKEN"])

    def open_request(self, category: str, summary: str, reported_by: str) -> str:
        component = COMPONENTS.get(category)
        if component is None:
            raise ValueError(f"category must be one of {', '.join(COMPONENTS)}")
        resp = self.http.post(
            f"{self.url}/rest/api/2/issue",
            json={
                "fields": {
                    "project": {"key": "FAC"},
                    "issuetype": {"name": "Request"},
                    "components": [{"name": component}],
                    "summary": " ".join(summary.split())[:200],
                    "labels": ["from-chat", f"chat-{reported_by}"],
                }
            },
            timeout=20,
        )
        resp.raise_for_status()
        return resp.json()["key"]
