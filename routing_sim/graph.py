"""Network topology model.

Routers are nodes, links are undirected edges with a strictly positive cost.
All mutating operations validate their input so that the algorithms can rely
on a well-formed graph (no self-loops, no non-finite or non-positive costs).
"""

from __future__ import annotations

import math
import re
from collections import deque
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from types import MappingProxyType

NODE_NAME_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,32}$")
MAX_LINK_COST = 1_000_000
MAX_NODES = 10_000
MAX_LINKS = 200_000


class TopologyError(ValueError):
    """Raised when an operation would produce an invalid topology."""


@dataclass(frozen=True, slots=True)
class Link:
    a: str
    b: str
    cost: float


def validate_node_name(name: object) -> str:
    if not isinstance(name, str) or not NODE_NAME_PATTERN.fullmatch(name):
        raise TopologyError(
            f"invalid node name {name!r}: use 1-32 chars of letters, digits, '_' or '-'"
        )
    return name


def validate_cost(cost: object) -> float:
    # bool is a subclass of int; reject it explicitly.
    if isinstance(cost, bool) or not isinstance(cost, (int, float)):
        raise TopologyError(f"link cost must be a number, got {cost!r}")
    value = float(cost)
    if not math.isfinite(value) or value <= 0 or value > MAX_LINK_COST:
        raise TopologyError(
            f"link cost must be a finite number in (0, {MAX_LINK_COST}], got {cost!r}"
        )
    return value


def parse_cost(text: str) -> float:
    """Parse a cost typed by a user (CLI) into a validated number."""
    try:
        value = float(text)
    except ValueError:
        raise TopologyError(f"link cost must be a number, got {text!r}") from None
    return validate_cost(value)


class Network:
    """Undirected weighted graph backed by an adjacency map.

    Memory is O(V + E); neighbour lookup is O(1) on average.
    """

    __slots__ = ("_adj", "_link_count")

    def __init__(self) -> None:
        self._adj: dict[str, dict[str, float]] = {}
        self._link_count = 0

    # ----------------------------------------------------------------- queries
    @property
    def nodes(self) -> list[str]:
        return sorted(self._adj)

    @property
    def node_count(self) -> int:
        return len(self._adj)

    @property
    def link_count(self) -> int:
        return self._link_count

    def has_node(self, name: str) -> bool:
        return name in self._adj

    def has_link(self, a: str, b: str) -> bool:
        return b in self._adj.get(a, {})

    def neighbors(self, node: str) -> Mapping[str, float]:
        self.require_node(node)
        return MappingProxyType(self._adj[node])

    def cost(self, a: str, b: str) -> float:
        self.require_link(a, b)
        return self._adj[a][b]

    def links(self) -> Iterator[Link]:
        """Each undirected link exactly once, in deterministic order."""
        for a in sorted(self._adj):
            for b in sorted(self._adj[a]):
                if a < b:
                    yield Link(a, b, self._adj[a][b])

    def require_node(self, name: str) -> None:
        if name not in self._adj:
            raise TopologyError(f"unknown node {name!r}")

    def require_link(self, a: str, b: str) -> None:
        self.require_node(a)
        self.require_node(b)
        if b not in self._adj[a]:
            raise TopologyError(f"no link between {a!r} and {b!r}")

    def components(self) -> list[list[str]]:
        """Connected components (BFS), each sorted, ordered by first node."""
        seen: set[str] = set()
        result: list[list[str]] = []
        for start in self.nodes:
            if start in seen:
                continue
            seen.add(start)
            queue, comp = deque([start]), []
            while queue:
                node = queue.popleft()
                comp.append(node)
                for nb in self._adj[node]:
                    if nb not in seen:
                        seen.add(nb)
                        queue.append(nb)
            result.append(sorted(comp))
        return result

    # --------------------------------------------------------------- mutations
    def add_node(self, name: str) -> None:
        validate_node_name(name)
        if name in self._adj:
            raise TopologyError(f"node {name!r} already exists")
        if len(self._adj) >= MAX_NODES:
            raise TopologyError(f"node limit ({MAX_NODES}) reached")
        self._adj[name] = {}

    def remove_node(self, name: str) -> None:
        self.require_node(name)
        for nb in list(self._adj[name]):
            self.remove_link(name, nb)
        del self._adj[name]

    def add_link(self, a: str, b: str, cost: object, *, create_nodes: bool = False) -> None:
        validate_node_name(a)
        validate_node_name(b)
        value = validate_cost(cost)
        if a == b:
            raise TopologyError("self-loops are not allowed")
        if self._link_count >= MAX_LINKS:
            raise TopologyError(f"link limit ({MAX_LINKS}) reached")
        for n in (a, b):
            if n not in self._adj:
                if not create_nodes:
                    raise TopologyError(f"unknown node {n!r} (add it first)")
                self.add_node(n)
        if b in self._adj[a]:
            raise TopologyError(f"link {a}-{b} already exists (use 'cost' to modify it)")
        self._adj[a][b] = value
        self._adj[b][a] = value
        self._link_count += 1

    def remove_link(self, a: str, b: str) -> None:
        self.require_link(a, b)
        del self._adj[a][b]
        del self._adj[b][a]
        self._link_count -= 1

    def set_cost(self, a: str, b: str, cost: object) -> float:
        """Change the cost of an existing link; returns the previous cost."""
        self.require_link(a, b)
        value = validate_cost(cost)
        old = self._adj[a][b]
        self._adj[a][b] = value
        self._adj[b][a] = value
        return old

    def copy(self) -> Network:
        clone = Network()
        clone._adj = {n: dict(nbrs) for n, nbrs in self._adj.items()}
        clone._link_count = self._link_count
        return clone
