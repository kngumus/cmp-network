"""Interactive command-line interface.

Run ``python -m routing_sim`` and type ``help``. Every command can also be
put in a script file (one per line, '#' comments) and run with ``--script``
so that experiments are reproducible.
"""

from __future__ import annotations

import argparse
import cmd
import math
import shlex
import sys
from collections.abc import Callable
from pathlib import Path
from typing import TextIO

from . import formatting as fmt
from .algorithms import bellman_ford, dijkstra
from .benchmark import run_benchmark
from .distance_vector import DistanceVectorSimulator
from .graph import Network, TopologyError, parse_cost
from .topology_io import load_network, save_network, to_dot

MAX_SCRIPT_BYTES = 1024 * 1024


class UsageError(Exception):
    """Wrong number/shape of command arguments."""


def _command(min_args: int, max_args: int, usage: str) -> Callable:
    """Decorator: tokenises args, checks arity and turns errors into messages."""

    def wrap(func: Callable) -> Callable:
        def handler(self: RoutingShell, line: str) -> bool | None:
            try:
                args = shlex.split(line)
                if not (min_args <= len(args) <= max_args):
                    raise UsageError(f"usage: {usage}")
                return func(self, args)
##bu kısmı aşağıdaki kısımla değiştirdim (önüne eklenti yapıldı):
##            except (TopologyError, UsageError, KeyError, ValueError) as exc:
##                msg = exc.args[0] if exc.args else str(exc)
##                self._print(f"error: {msg}")
##                self.error_count += 1
##                return None
            except OSError as exc:
                self._print(f"error: {exc}")
                self.error_count += 1
                return None

            except (TopologyError, UsageError, KeyError, ValueError) as exc:
                msg = exc.args[0] if exc.args else str(exc)
                self._print(f"error: {msg}")
                self.error_count += 1
                return None


        handler.__doc__ = f"{usage}\n        {(func.__doc__ or '').strip()}"
        handler.__name__ = func.__name__
        return handler

    return wrap


class RoutingShell(cmd.Cmd):
    intro = "Routing Algorithms Simulator - type 'help' for commands, 'quit' to exit."
    prompt = "routing> "

    def __init__(self, network: Network | None = None, *, stdout: TextIO | None = None) -> None:
        super().__init__(stdout=stdout)
        self.network = network or Network()
        self.dv: DistanceVectorSimulator | None = None
        self.error_count = 0

    # -------------------------------------------------------------- helpers
    def _print(self, text: str = "") -> None:
        self.stdout.write(text + "\n")

    def emptyline(self) -> bool:  # do not repeat the last command
        return False

    def default(self, line: str) -> bool | None:
        if line.strip().startswith("#"):
            return None
        self._print(f"error: unknown command {line.split()[0]!r} (type 'help')")
        self.error_count += 1
        return None

    def _flags(self, args: list[str], allowed: set[str]) -> tuple[list[str], set[str]]:
        flags = {a for a in args if a.startswith("--")}
        bad = flags - allowed
        if bad:
            raise UsageError(f"unknown option(s): {', '.join(sorted(bad))}")
        return [a for a in args if not a.startswith("--")], flags

    def _route_algos(self, name: str) -> list:
        table = {"dijkstra": [dijkstra], "bf": [bellman_ford],
                 "bellman-ford": [bellman_ford], "both": [dijkstra, bellman_ford]}
        if name not in table:
            raise UsageError("algorithm must be one of: dijkstra, bf, both")
        return table[name]

    # ------------------------------------------------------------- topology
    @_command(1, 1, "load FILE")
    def do_load(self, args: list[str]) -> None:
        """Load a topology from a JSON file (replaces the current one)."""
        self.network = load_network(args[0])
        self.dv = None
        self._print(f"loaded {self.network.node_count} nodes, {self.network.link_count} links")

    @_command(1, 1, "save FILE")
    def do_save(self, args: list[str]) -> None:
        """Save the current topology as JSON."""
        self._print(f"saved to {save_network(self.network, args[0])}")

    @_command(2, 2, "node add|del NAME")
    def do_node(self, args: list[str]) -> None:
        """Add or delete a router (deleting also removes its links)."""
        action, name = args
        if action == "add":
            self.network.add_node(name)
        elif action == "del":
            self.network.remove_node(name)
        else:
            raise UsageError("usage: node add|del NAME")
        self._print(f"node {name} {'added' if action == 'add' else 'deleted'}")

    @_command(3, 4, "link add A B COST | link del A B")
    def do_link(self, args: list[str]) -> None:
        """Add a link (missing nodes are created) or delete one (link failure)."""
        action = args[0]
        if action == "add" and len(args) == 4:
            self.network.add_link(args[1], args[2], parse_cost(args[3]), create_nodes=True)
            self._print(f"link {args[1]}-{args[2]} added (cost {args[3]})")
        elif action == "del" and len(args) == 3:
            self.network.remove_link(args[1], args[2])
            self._print(f"link {args[1]}-{args[2]} removed")
        else:
            raise UsageError("usage: link add A B COST | link del A B")

    @_command(3, 3, "cost A B NEW_COST")
    def do_cost(self, args: list[str]) -> None:
        """Modify the cost of an existing link."""
        old = self.network.set_cost(args[0], args[1], parse_cost(args[2]))
        self._print(f"link {args[0]}-{args[1]}: cost {fmt.fmt_cost(old)} -> {args[2]}")

    @_command(0, 0, "show")
    def do_show(self, args: list[str]) -> None:
        """Print nodes, links and connected segments."""
        self._print(fmt.describe_network(self.network))

    @_command(1, 3, "dot FILE [SRC DST]")
    def do_dot(self, args: list[str]) -> None:
        """Export Graphviz DOT; with 'dot f.dot u z' the shortest path is highlighted."""
        if len(args) == 2:
            raise UsageError("usage: dot FILE [SRC DST]")
        path = None
        if len(args) == 3:
            self.network.require_node(args[2])
            path = dijkstra(self.network, args[1]).path_to(args[2])
        Path(args[0]).write_text(to_dot(self.network, path), encoding="utf-8")
        self._print(f"written {args[0]} (render: dot -Tpng {args[0]} -o graph.png)")

    # -------------------------------------------------------------- routing
    @_command(2, 4, "route dijkstra|bf|both SRC [DST] [--trace]")
    def do_route(self, args: list[str]) -> None:
        """Shortest path(s) from SRC. Without DST the forwarding table is shown."""
        args, flags = self._flags(args, {"--trace"})
        if len(args) not in (2, 3):
            raise UsageError("usage: route dijkstra|bf|both SRC [DST] [--trace]")
        algos, src = self._route_algos(args[0]), args[1]
        dst = args[2] if len(args) == 3 else None
        if dst is not None:
            self.network.require_node(dst)
        trace = "--trace" in flags
        for algo in algos:
            result = algo(self.network, src, trace=trace)
            self._print(f"== {result.algorithm} from {src} ==")
            if trace:
                if result.algorithm == "dijkstra":
                    self._print(fmt.dijkstra_trace_table(result))
                    self._print(fmt.dijkstra_trace_log(result))
                else:
                    self._print(fmt.bellman_ford_trace(result))
            self._print(fmt.path_summary(result, dst) if dst else fmt.forwarding_table(result))
            self._print(fmt.stats_line(result))

    @_command(1, 1, "compare SRC")
    def do_compare(self, args: list[str]) -> None:
        """Run both algorithms from SRC and check that every cost matches."""
        src = args[0]
        d, b = dijkstra(self.network, src), bellman_ford(self.network, src)
        rows, mismatches = [], 0
        for dst in d.dist:
            same = (d.dist[dst] == b.dist[dst]) or math.isclose(d.dist[dst], b.dist[dst])
            mismatches += not same
            dp, bp = d.path_to(dst), b.path_to(dst)
            rows.append([dst, fmt.fmt_cost(d.dist[dst]), fmt.fmt_cost(b.dist[dst]),
                         "-".join(dp) if dp else "UNREACHABLE",
                         "-".join(bp) if bp else "UNREACHABLE",
                         "OK" if same else "MISMATCH"])
        self._print(fmt.render_table(
            ["Dest", "Dijkstra", "Bellman-Ford", "Dijkstra path", "BF path", "Cost check"], rows))
        self._print(fmt.stats_line(d))
        self._print(fmt.stats_line(b))
        self._print("result: costs identical" if not mismatches else f"result: {mismatches} mismatch(es)!")
        self._print("note: equal-cost paths may legitimately differ between algorithms.")

    # ------------------------------------------------------ distance vector
    @_command(1, 6, "dv start [--poison] [--infinity N] | dv run [MAX] [--verbose] | "
                    "dv step | dv link A B COST|down | dv show | dv check")
    def do_dv(self, args: list[str]) -> None:
        """Distributed distance-vector simulation (convergence, count-to-infinity)."""
        action, rest = args[0], args[1:]
        if action == "start":
            infinity = None
            if "--infinity" in rest:
                i = rest.index("--infinity")
                if i + 1 >= len(rest):
                    raise UsageError("--infinity needs a value")
                infinity = parse_cost(rest[i + 1])
                del rest[i:i + 2]
            rest, flags = self._flags(rest, {"--poison"})
            if rest:
                raise UsageError("usage: dv start [--poison] [--infinity N]")
            self.dv = DistanceVectorSimulator(self.network, infinity=infinity,
                                              poisoned_reverse="--poison" in flags)
            self._print(f"DV simulation started on a snapshot of the topology "
                        f"(poisoned reverse={'on' if '--poison' in flags else 'off'}, "
                        f"infinity={fmt.fmt_cost(self.dv.infinity)})")
            return
        if self.dv is None:
            raise UsageError("start the simulation first: dv start")
        if action == "run":
            rest, flags = self._flags(rest, {"--verbose"})
            max_rounds = int(rest[0]) if rest else 1000
            if not 1 <= max_rounds <= 100_000:
                raise UsageError("MAX must be between 1 and 100000")
            result = self.dv.run(max_rounds)
            self._print(fmt.dv_round_log(result.rounds, verbose="--verbose" in flags))
            state = "converged" if result.converged else "NOT converged (limit reached)"
            self._print(f"{state} after {result.round_count} round(s), "
                        f"{result.message_count} DV message(s); total rounds so far: {self.dv.round}")
        elif action == "step":
            r = self.dv.step()
            self._print(fmt.dv_round_log([r], verbose=True))
        elif action == "link" and len(rest) == 3:
            a, b, value = rest
            self.dv.change_link(a, b, None if value == "down" else parse_cost(value))
            self._print(f"DV: link {a}-{b} -> {value}; only {a} and {b} know about it yet")
        elif action == "show":
            self._print(fmt.dv_tables(self.dv))
        elif action == "check":
            self._dv_check()
        else:
            raise UsageError("unknown dv sub-command (type 'help dv')")

    def _dv_check(self) -> None:
        assert self.dv is not None
        net = self.dv.network
        wrong = 0
        for src in net.nodes:
            truth = dijkstra(net, src)
            for dst, cost in truth.dist.items():
                dv_cost = self.dv.cost(src, dst)
                dv_cost = math.inf if dv_cost >= self.dv.infinity else dv_cost
                wrong += not (dv_cost == cost or math.isclose(dv_cost, cost))
        status = "converged" if self.dv.converged else "still converging"
        self._print(f"DV tables vs Dijkstra on the same topology: {wrong} wrong entr(y/ies) ({status})")

    # ---------------------------------------------------------------- misc
    @_command(0, 3, "bench [SIZES] [--seed N]")
    def do_bench(self, args: list[str]) -> None:
        """Time both algorithms on random connected graphs, e.g. 'bench 50,100,200'."""
        seed = 42
        if "--seed" in args:
            i = args.index("--seed")
            if i + 1 >= len(args):
                raise UsageError("--seed needs a value")
            seed = int(args[i + 1])
            del args[i:i + 2]
        sizes = [int(s) for s in args[0].split(",")] if args else [10, 50, 100, 200, 400]
        if any(not 2 <= s <= 2000 for s in sizes):
            raise UsageError("sizes must be between 2 and 2000")
        self._print(run_benchmark(sizes, seed=seed))

    def do_quit(self, line: str) -> bool:
        """quit - leave the simulator."""
        return True

    do_exit = do_quit

    def do_EOF(self, line: str) -> bool:  # noqa: N802 (cmd.Cmd naming)
        self._print()
        return True

    def get_names(self) -> list[str]:  # hide the Ctrl-D handler from 'help'
        return [n for n in super().get_names() if n != "do_EOF"]


def run_script(shell: RoutingShell, path: str, *, echo: bool = True) -> int:
    p = Path(path)
    if not p.is_file():
        raise TopologyError(f"script not found: {p}")
    if p.stat().st_size > MAX_SCRIPT_BYTES:
        raise TopologyError("script file too large")
    for raw in p.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            if echo and line.startswith("##"):
                shell._print("\n" + line.lstrip("# ").upper())
            continue
        if echo:
            shell._print(f"\n{shell.prompt}{line}")
        if shell.onecmd(line):
            break
    return shell.error_count


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="routing_sim", description="Routing algorithms simulator")
    parser.add_argument("-t", "--topology", help="JSON topology to load at start")
    parser.add_argument("-s", "--script", help="run commands from a file and exit")
    opts = parser.parse_args(argv)

    try:
        network = load_network(opts.topology) if opts.topology else Network()
    except TopologyError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    shell = RoutingShell(network)
    if opts.script:
        try:
            errors = run_script(shell, opts.script)
        except TopologyError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        return 1 if errors else 0
    try:
        shell.cmdloop()
    except KeyboardInterrupt:
        print()
    return 0
