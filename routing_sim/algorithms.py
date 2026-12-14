"""Centralised (link-state style) shortest-path algorithms.

Both functions see the *whole* topology at once, which is exactly what a
link-state router does after flooding LSAs. Tracing is opt-in because the
per-step snapshots cost O(V) memory each (O(V^2) for Dijkstra overall).
"""

from __future__ import annotations

import heapq
import math
import time
from dataclasses import dataclass, field

from .graph import Network

INF = math.inf


class NegativeCycleError(RuntimeError):
    """Bellman-Ford detected a negative-cost cycle reachable from the source."""


@dataclass(frozen=True, slots=True)
class Relaxation:
    """An edge relaxation that improved a distance estimate."""

    via: str
    target: str
    old: float
    new: float


@dataclass(frozen=True, slots=True)
class DijkstraStep:
    index: int
    selected: str
    selected_cost: float
    settled: tuple[str, ...]
    updates: tuple[Relaxation, ...]
    dist: dict[str, float]
    prev: dict[str, str | None]


@dataclass(frozen=True, slots=True)
class BellmanFordIteration:
    index: int
    updates: tuple[Relaxation, ...]
    dist: dict[str, float]
    prev: dict[str, str | None]


@dataclass(frozen=True)
class ShortestPaths:
    algorithm: str
    source: str
    dist: dict[str, float]
    prev: dict[str, str | None]
    trace: tuple = ()
    relaxations: int = 0
    rounds: int = 0  # Dijkstra: nodes settled, Bellman-Ford: iterations run
    elapsed_ns: int = 0
    stats: dict = field(default_factory=dict)

    def is_reachable(self, dst: str) -> bool:
        return self.dist.get(dst, INF) != INF

    def cost_to(self, dst: str) -> float:
        if dst not in self.dist:
            raise KeyError(dst)
        return self.dist[dst]

    def path_to(self, dst: str) -> list[str] | None:
        """Node sequence source..dst, or None when dst is unreachable."""
        if dst not in self.dist:
            raise KeyError(dst)
        if not self.is_reachable(dst):
            return None
        path, node, guard = [], dst, len(self.dist)
        while node is not None:
            path.append(node)
            node = self.prev[node]
            guard -= 1
            if guard < 0:  # defensive: prev pointers must never form a cycle
                raise RuntimeError("corrupted predecessor map")
        path.reverse()
        return path

    def next_hop(self, dst: str) -> str | None:
        path = self.path_to(dst)
        if not path or len(path) < 2:
            return None
        return path[1]


def dijkstra(network: Network, source: str, *, trace: bool = False) -> ShortestPaths:
    """Binary-heap Dijkstra, O((V + E) log V). Requires non-negative costs.

    Ties are broken deterministically: equal-cost heap entries pop in node
    name order and an existing predecessor is kept on equal-cost relaxations.
    """
    network.require_node(source)
    started = time.perf_counter_ns()

    dist: dict[str, float] = dict.fromkeys(network.nodes, INF)
    prev: dict[str, str | None] = dict.fromkeys(network.nodes, None)
    dist[source] = 0.0
    heap: list[tuple[float, str]] = [(0.0, source)]
    settled: set[str] = set()
    order: list[str] = []
    steps: list[DijkstraStep] = []
    relaxations = 0
    stale_pops = 0

    while heap:
        d, u = heapq.heappop(heap)
        if u in settled:  # lazy deletion of outdated heap entries
            stale_pops += 1
            continue
        settled.add(u)
        order.append(u)

        updates: list[Relaxation] = []
        nbrs = network.neighbors(u)
        for v in sorted(nbrs):
            if v in settled:
                continue
            relaxations += 1
            candidate = d + nbrs[v]
            if candidate < dist[v]:
                if trace:
                    updates.append(Relaxation(u, v, dist[v], candidate))
                dist[v] = candidate
                prev[v] = u
                heapq.heappush(heap, (candidate, v))

        if trace:
            steps.append(
                DijkstraStep(len(steps), u, d, tuple(order), tuple(updates), dict(dist), dict(prev))
            )

    return ShortestPaths(
        algorithm="dijkstra",
        source=source,
        dist=dist,
        prev=prev,
        trace=tuple(steps),
        relaxations=relaxations,
        rounds=len(order),
        elapsed_ns=time.perf_counter_ns() - started,
        stats={"stale_heap_pops": stale_pops},
    )


def bellman_ford(network: Network, source: str, *, trace: bool = False) -> ShortestPaths:
    """Bellman-Ford with early termination, O(V * E) worst case.

    Each undirected link is relaxed in both directions. Relaxations inside an
    iteration use values updated earlier in the same iteration (the classic
    in-place variant), so the iteration count depends on edge order; edges are
    processed in sorted order to keep runs reproducible.
    """
    network.require_node(source)
    started = time.perf_counter_ns()

    nodes = network.nodes
    edges: list[tuple[str, str, float]] = []
    for link in network.links():
        edges.append((link.a, link.b, link.cost))
        edges.append((link.b, link.a, link.cost))
    edges.sort()

    dist: dict[str, float] = dict.fromkeys(nodes, INF)
    prev: dict[str, str | None] = dict.fromkeys(nodes, None)
    dist[source] = 0.0
    iterations: list[BellmanFordIteration] = []
    relaxations = 0
    rounds = 0

    for i in range(1, max(len(nodes), 1)):
        changed = False
        updates: list[Relaxation] = []
        for u, v, c in edges:
            du = dist[u]
            if du == INF:
                continue
            relaxations += 1
            candidate = du + c
            if candidate < dist[v]:
                if trace:
                    updates.append(Relaxation(u, v, dist[v], candidate))
                dist[v] = candidate
                prev[v] = u
                changed = True
        rounds = i
        if trace:
            iterations.append(BellmanFordIteration(i, tuple(updates), dict(dist), dict(prev)))
        if not changed:
            break

    # Unreachable with the positive costs Network enforces, but kept so the
    # algorithm stays correct if it is ever fed a directed/negative graph.
    for u, v, c in edges:
        if dist[u] != INF and dist[u] + c < dist[v]:
            raise NegativeCycleError(f"negative cycle reachable via {u}->{v}")

    return ShortestPaths(
        algorithm="bellman-ford",
        source=source,
        dist=dist,
        prev=prev,
        trace=tuple(iterations),
        relaxations=relaxations,
        rounds=rounds,
        elapsed_ns=time.perf_counter_ns() - started,
        stats={"directed_edges": len(edges)},
    )


ALGORITHMS = {
    "dijkstra": dijkstra,
    "bf": bellman_ford,
    "bellman-ford": bellman_ford,
}
