"""Scale experiment: Dijkstra vs Bellman-Ford on random connected graphs."""

from __future__ import annotations

import math
import random
import statistics

from .algorithms import bellman_ford, dijkstra
from .formatting import render_table
from .graph import Network


def random_connected_network(n: int, *, extra_edges_per_node: float = 2.0,
                             max_cost: int = 20, seed: int = 0) -> Network:
    """Random spanning tree (guarantees connectivity) plus extra random links."""
    if n < 2:
        raise ValueError("n must be >= 2")
    rng = random.Random(seed)
    names = [f"R{i}" for i in range(n)]
    net = Network()
    for name in names:
        net.add_node(name)
    order = names[:]
    rng.shuffle(order)
    for i in range(1, n):
        net.add_link(order[i], order[rng.randrange(i)], rng.randint(1, max_cost))
    target = min(int(n * extra_edges_per_node) + n - 1, n * (n - 1) // 2)
    attempts = 0
    while net.link_count < target and attempts < target * 20:
        attempts += 1
        a, b = rng.sample(names, 2)
        if not net.has_link(a, b):
            net.add_link(a, b, rng.randint(1, max_cost))
    return net


##def run_benchmark(sizes: list[int], *, repeats: int = 3, seed: int = 42) -> str:  ##repeats'i 5 yaptım
def run_benchmark(sizes: list[int], *, repeats: int = 5, seed: int = 42) -> str:
    rows = []
    for n in sizes:
        net = random_connected_network(n, seed=seed + n)
        d_times, b_times = [], []
        for _ in range(repeats):
            d = dijkstra(net, "R0")
            b = bellman_ford(net, "R0")
            d_times.append(d.elapsed_ns)
            b_times.append(b.elapsed_ns)
            if any(not math.isclose(d.dist[k], b.dist[k]) for k in d.dist):
                raise AssertionError("Dijkstra and Bellman-Ford disagree")
        d_ms, b_ms = statistics.median(d_times) / 1e6, statistics.median(b_times) / 1e6
        rows.append([n, net.link_count, f"{d_ms:.3f}", d.relaxations,
                     f"{b_ms:.3f}", b.rounds, b.relaxations, f"{b_ms / d_ms:.1f}x"])
    table = render_table(
        ["Nodes", "Links", "Dijkstra ms", "Dijkstra relax", "BF ms", "BF iters",
         "BF relax", "BF/Dijkstra"], rows)
    return table + f"\n(median of {repeats} runs per size, seed={seed}, costs 1-20, source R0)"
