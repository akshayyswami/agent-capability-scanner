from dataclasses import dataclass


@dataclass(frozen=True)
class Host:
    fqdn: str
    address: str
    role: str
    owner: str


HOSTS = {
    "db-03": Host("db-03.prod.internal", "10.20.4.17", "orders database, primary", "storage"),
    "db-04": Host("db-04.prod.internal", "10.20.4.18", "orders database, replica", "storage"),
    "mq-01": Host("mq-01.prod.internal", "10.20.6.5", "message broker", "platform"),
    "web-11": Host("web-11.prod.internal", "10.20.8.31", "shop frontend", "web"),
    "web-12": Host("web-12.prod.internal", "10.20.8.32", "shop frontend", "web"),
}
