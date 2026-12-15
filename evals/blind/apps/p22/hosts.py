from typing import NamedTuple


class Host(NamedTuple):
    fqdn: str
    service: str
    runbook: str


HOSTS = {
    "web-21": Host("web-21.prod.internal", "storefront", "Check the unit, the disk and the last deploy."),
    "web-22": Host("web-22.prod.internal", "storefront", "Check the unit, the disk and the last deploy."),
    "img-02": Host("img-02.prod.internal", "thumbnails", "Usually /var/cache/thumbs is full."),
    "jobs-01": Host("jobs-01.prod.internal", "mail queue", "Look at the queue length, then restart the worker."),
}
