"""Safe JSON (de)serialisation of topologies.

Only plain JSON is accepted (no pickle/eval), the file size is bounded and
every field is validated through the Network API before it is used.

Format::

    {
      "nodes": ["A", "B", "C"],                 # optional, isolated nodes
      "links": [{"a": "A", "b": "B", "cost": 4}, ...]
    }
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

from .graph import MAX_LINKS, MAX_NODES, Network, TopologyError

MAX_FILE_BYTES = 5 * 1024 * 1024
_ALLOWED_TOP_KEYS = {"nodes", "links", "description"}
_ALLOWED_LINK_KEYS = {"a", "b", "cost"}


def network_from_dict(data: object) -> Network:
    if not isinstance(data, dict):
        raise TopologyError("topology must be a JSON object")
    unknown = set(data) - _ALLOWED_TOP_KEYS
    if unknown:
        raise TopologyError(f"unknown top-level keys: {sorted(unknown)}")

    nodes = data.get("nodes", [])
    links = data.get("links", [])
    if not isinstance(nodes, list) or not isinstance(links, list):
        raise TopologyError("'nodes' and 'links' must be lists")
    if len(nodes) > MAX_NODES or len(links) > MAX_LINKS:
        raise TopologyError("topology exceeds size limits")

    net = Network()
    for name in nodes:
        net.add_node(name)  # validates name and rejects duplicates
    for idx, link in enumerate(links):
        if not isinstance(link, dict) or set(link) != _ALLOWED_LINK_KEYS:
            raise TopologyError(f"links[{idx}] must have exactly the keys a, b, cost")
        net.add_link(link["a"], link["b"], link["cost"], create_nodes=True)
    return net


def network_to_dict(network: Network) -> dict:
    def num(x: float) -> float | int:
        return int(x) if float(x).is_integer() else x

    return {
        "nodes": network.nodes,
        "links": [{"a": l.a, "b": l.b, "cost": num(l.cost)} for l in network.links()],
    }


def load_network(path: str | os.PathLike) -> Network:
    p = Path(path)
    if not p.is_file():
        raise TopologyError(f"topology file not found: {p}")
    if p.stat().st_size > MAX_FILE_BYTES:
        raise TopologyError(f"topology file larger than {MAX_FILE_BYTES} bytes")
    try:
        with p.open("r", encoding="utf-8") as fh:
            data = json.load(fh)
    except json.JSONDecodeError as exc:
        raise TopologyError(f"invalid JSON in {p}: {exc.msg} (line {exc.lineno})") from None
    except UnicodeDecodeError:
        raise TopologyError(f"{p} is not UTF-8 text") from None
    return network_from_dict(data)


def save_network(network: Network, path: str | os.PathLike) -> Path:
    """Atomic write: a crash never leaves a half-written topology file."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=target.parent, prefix=".topology-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(network_to_dict(network), fh, indent=2)
            fh.write("\n")
        os.replace(tmp, target)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    return target


def to_dot(network: Network, highlight: list[str] | None = None) -> str:
    """Graphviz DOT export; optionally highlight a path."""
    on_path = set(zip(highlight, highlight[1:])) if highlight else set()
    lines = ["graph network {", "  node [shape=circle];"]
    for n in network.nodes:
        lines.append(f'  "{n}";')
    for l in network.links():
        bold = (l.a, l.b) in on_path or (l.b, l.a) in on_path
        style = ', color=red, penwidth=2.5' if bold else ""
        cost = int(l.cost) if l.cost.is_integer() else l.cost
        lines.append(f'  "{l.a}" -- "{l.b}" [label="{cost}"{style}];')
    lines.append("}")
    return "\n".join(lines) + "\n"
