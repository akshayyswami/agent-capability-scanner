import json
import logging
import re
from dataclasses import dataclass
from pathlib import Path

import requests
import yaml

log = logging.getLogger("capacity.usage")

# lines look like: node_filesystem_size_bytes{device="...",mountpoint="/export/home"} 7.9e+12
METRIC = re.compile(r'^node_filesystem_(size|avail)_bytes\{[^}]*mountpoint="([^"]+)"[^}]*\} (\S+)', re.M)
HISTORY = Path("history.json")


@dataclass
class Node:
    label: str
    fqdn: str
    ip: str
    mount: str


def load_nodes(path="nodes.yaml"):
    return [Node(**entry) for entry in yaml.safe_load(Path(path).read_text())["nodes"]]


def read_usage(node):
    log.info("reading %s at %s", node.fqdn, node.ip)
    text = requests.get(f"http://{node.ip}:9100/metrics", timeout=10).text
    values = {kind: float(value) for kind, mount, value in METRIC.findall(text) if mount == node.mount}
    return round(100 * (1 - values["avail"] / values["size"]), 1)


def with_history(usage, day):
    """Adds today's numbers and returns the last eight runs per label."""
    history = json.loads(HISTORY.read_text()) if HISTORY.exists() else {}
    for label, percent in usage.items():
        history.setdefault(label, []).append([day, percent])
    HISTORY.write_text(json.dumps(history, indent=1))
    return {label: history[label][-8:] for label in usage}
