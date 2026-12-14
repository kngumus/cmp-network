"""Plain-text renderers for results (tables, traces). No side effects."""

from __future__ import annotations

import math
from collections.abc import Sequence

from .algorithms import ShortestPaths
from .distance_vector import DistanceVectorSimulator, RoundResult
from .graph import Network


def fmt_cost(value: float) -> str:
    if value == math.inf:
        return "∞"
    return str(int(value)) if float(value).is_integer() else f"{value:g}"


def render_table(headers: Sequence[str], rows: Sequence[Sequence[object]]) -> str:
    cells = [[str(h) for h in headers]] + [[str(c) for c in r] for r in rows]
    widths = [max(len(row[i]) for row in cells) for i in range(len(headers))]
    sep = "+" + "+".join("-" * (w + 2) for w in widths) + "+"

    def line(row: Sequence[str]) -> str:
        return "| " + " | ".join(c.ljust(w) for c, w in zip(row, widths)) + " |"

    out = [sep, line(cells[0]), sep, *(line(r) for r in cells[1:]), sep]
    return "\n".join(out)


def _dist_prev(dist: float, prev: str | None) -> str:
    return "∞" if dist == math.inf else f"{fmt_cost(dist)},{prev or '-'}"


def describe_network(network: Network) -> str:
    rows = [(l.a, l.b, fmt_cost(l.cost)) for l in network.links()]
    comps = network.components()
    parts = [
        f"Nodes ({network.node_count}): {', '.join(network.nodes) or '-'}",
        f"Links ({network.link_count}):",
        render_table(["A", "B", "Cost"], rows) if rows else "  (none)",
        f"Connected components: {len(comps)}",
    ]
    if len(comps) > 1:
        parts += [f"  segment {i + 1}: {{{', '.join(c)}}}" for i, c in enumerate(comps)]
    return "\n".join(parts)


def dijkstra_trace_table(result: ShortestPaths) -> str:
    """Textbook (Kurose & Ross) style table: Step | N' | D(v),p(v) ..."""
    others = [n for n in result.dist if n != result.source]
    headers = ["Step", "N'", *(f"D({n}),p({n})" for n in others)]
    rows = []
    for step in result.trace:
        settled = set(step.settled)
        row = [step.index, "".join(step.settled) if all(len(n) == 1 for n in step.settled)
               else ",".join(step.settled)]
        for n in others:
            row.append("" if n in settled else _dist_prev(step.dist[n], step.prev[n]))
        rows.append(row)
    return render_table(headers, rows)


def dijkstra_trace_log(result: ShortestPaths) -> str:
    lines = []
    for step in result.trace:
        lines.append(f"[step {step.index}] select {step.selected} (D={fmt_cost(step.selected_cost)})"
                     f" -> N' = {{{', '.join(step.settled)}}}")
        if not step.updates:
            lines.append("    no distance improved")
        for r in step.updates:
            lines.append(f"    relax {r.via}->{r.target}: {fmt_cost(r.old)} -> {fmt_cost(r.new)}")
    return "\n".join(lines)


def bellman_ford_trace(result: ShortestPaths) -> str:
    nodes = list(result.dist)
    headers = ["Iter", *(f"D({n}),p({n})" for n in nodes), "updates"]
    rows = [
        ["init", *("0,-" if n == result.source else "∞" for n in nodes), "-"]
    ]
    log = []
    for it in result.trace:
        rows.append([it.index, *(_dist_prev(it.dist[n], it.prev[n]) for n in nodes), len(it.updates)])
        log.append(f"[iteration {it.index}] {len(it.updates)} update(s)"
                   + (" -> no change, stop early" if not it.updates else ""))
        for r in it.updates:
            log.append(f"    relax {r.via}->{r.target}: {fmt_cost(r.old)} -> {fmt_cost(r.new)}")
    return render_table(headers, rows) + "\n" + "\n".join(log)


def path_summary(result: ShortestPaths, dst: str) -> str:
    path = result.path_to(dst)
    if path is None:
        return f"{result.source} -> {dst}: UNREACHABLE (no path; nodes are in different segments)"
    return f"{result.source} -> {dst}: {' -> '.join(path)}  (total cost {fmt_cost(result.cost_to(dst))})"


def forwarding_table(result: ShortestPaths) -> str:
    rows = []
    for dst in result.dist:
        if dst == result.source:
            continue
        path = result.path_to(dst)
        rows.append([
            dst,
            result.next_hop(dst) or "-",
            fmt_cost(result.cost_to(dst)),
            " -> ".join(path) if path else "UNREACHABLE",
        ])
    return render_table(["Destination", "Next hop", "Cost", "Path"], rows)


def stats_line(result: ShortestPaths) -> str:
    unit = "nodes settled" if result.algorithm == "dijkstra" else "iterations"
    return (f"{result.algorithm}: {result.rounds} {unit}, {result.relaxations} edge relaxations, "
            f"{result.elapsed_ns / 1000:.1f} µs")


def dv_tables(sim: DistanceVectorSimulator) -> str:
    nodes = sim.network.nodes
    rows = []
    for n in nodes:
        table = sim.table(n)
        row = [n]
        for d in nodes:
            r = table.get(d)
            row.append("?" if r is None else ("∞" if r.next_hop is None and d != n
                                              else f"{fmt_cost(r.cost)},{r.next_hop or '-'}"))
        rows.append(row)
    return render_table(["node \\ dest", *nodes], rows)


def dv_round_log(rounds: Sequence[RoundResult], *, verbose: bool = False, limit: int = 60) -> str:
    lines = []
    for i, r in enumerate(rounds):
        if i >= limit:
            lines.append(f"... ({len(rounds) - limit} more rounds)")
            break
        lines.append(f"[round {r.round}] {r.messages} message(s), {len(r.changes)} route change(s)")
        if verbose:
            for c in r.changes:
                old = "none" if c.old is None else f"{fmt_cost(c.old.cost)} via {c.old.next_hop or '-'}"
                new = ("∞" if c.new.next_hop is None and c.node != c.dest
                       else f"{fmt_cost(c.new.cost)} via {c.new.next_hop or '-'}")
                lines.append(f"    {c.node}: route to {c.dest}: {old} -> {new}")
    return "\n".join(lines)
