import csv
import io
from collections import Counter
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Flow:
    src: str
    dst: str
    port: int
    action: str


@dataclass
class Labels:
    """Short labels for machines, handed out in order of appearance."""

    prefix: str = "machine"
    by_address: dict[str, str] = field(default_factory=dict)

    def of(self, address: str) -> str:
        return self.by_address.setdefault(address, f"{self.prefix}-{len(self.by_address) + 1}")


def read_flows(raw: bytes) -> list[Flow]:
    rows = csv.DictReader(io.StringIO(raw.decode("utf-8")))
    return [Flow(r["src_ip"], r["dst_ip"], int(r["dst_port"]), r["action"].lower()) for r in rows]


def summarize(flows: list[Flow], labels: Labels, top: int = 40) -> str:
    counts = Counter((f.src, f.dst, f.port, f.action) for f in flows)
    lines = ["from | to | port | action | times"]
    for (src, dst, port, action), n in counts.most_common(top):
        action = "deny" if action == "deny" else "allow"
        lines.append(f"{labels.of(src)} | {labels.of(dst)} | {port} | {action} | {n}")
    return "\n".join(lines)
