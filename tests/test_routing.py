"""Unit tests - run with:  python -m unittest discover -s tests -v"""

from __future__ import annotations

import io
import json
import math
import tempfile
import unittest
from pathlib import Path

from routing_sim.algorithms import bellman_ford, dijkstra
from routing_sim.benchmark import random_connected_network
from routing_sim.cli import RoutingShell
from routing_sim.distance_vector import DistanceVectorSimulator
from routing_sim.graph import Network, TopologyError
from routing_sim.topology_io import load_network, network_from_dict, save_network

ROOT = Path(__file__).resolve().parents[1]
INF = math.inf


def standard() -> Network:
    return load_network(ROOT / "topologies" / "standard.json")


EXPECTED_FROM_U = {"u": 0, "v": 2, "w": 3, "x": 1, "y": 2, "z": 4}


class NetworkValidationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.net = standard()

    def test_standard_topology_has_at_least_six_nodes(self) -> None:
        self.assertGreaterEqual(self.net.node_count, 6)
        self.assertEqual(self.net.link_count, 10)

    def test_rejects_bad_costs(self) -> None:
        for bad in (0, -1, INF, math.nan, True, "3", None, 10**9):
            with self.subTest(cost=bad), self.assertRaises(TopologyError):
                self.net.add_link("u", "z", bad)

    def test_rejects_bad_names_self_loops_and_duplicates(self) -> None:
        for bad in ("", "a b", "x" * 33, "../etc", "<script>", 5):
            with self.subTest(name=bad), self.assertRaises(TopologyError):
                self.net.add_node(bad)
        with self.assertRaises(TopologyError):
            self.net.add_link("u", "u", 1)
        with self.assertRaises(TopologyError):
            self.net.add_link("u", "v", 1)

    def test_unknown_node_and_link_operations(self) -> None:
        with self.assertRaises(TopologyError):
            self.net.add_link("u", "nope", 1)  # create_nodes defaults to False
        with self.assertRaises(TopologyError):
            self.net.remove_link("u", "z")
        with self.assertRaises(TopologyError):
            self.net.set_cost("u", "z", 3)

    def test_set_cost_is_symmetric_and_returns_old(self) -> None:
        self.assertEqual(self.net.set_cost("x", "y", 9), 1)
        self.assertEqual(self.net.cost("y", "x"), 9)

    def test_remove_node_drops_its_links(self) -> None:
        self.net.remove_node("x")
        self.assertEqual(self.net.link_count, 6)
        self.assertFalse(self.net.has_node("x"))

    def test_components_detect_partition(self) -> None:
        for a, b in (("x", "y"), ("w", "y"), ("w", "z")):
            self.net.remove_link(a, b)
        self.assertEqual(self.net.components(), [["u", "v", "w", "x"], ["y", "z"]])


class ShortestPathTests(unittest.TestCase):
    def test_textbook_distances(self) -> None:
        for algo in (dijkstra, bellman_ford):
            with self.subTest(algo=algo.__name__):
                result = algo(standard(), "u")
                self.assertEqual(result.dist, EXPECTED_FROM_U)
                self.assertEqual(result.path_to("z"), ["u", "x", "y", "z"])
                self.assertEqual(result.next_hop("w"), "x")

    def test_trace_is_opt_in_and_complete(self) -> None:
        self.assertEqual(dijkstra(standard(), "u").trace, ())
        d = dijkstra(standard(), "u", trace=True)
        self.assertEqual([s.selected for s in d.trace], ["u", "x", "v", "y", "w", "z"])
        b = bellman_ford(standard(), "u", trace=True)
        self.assertEqual(len(b.trace[-1].updates), 0)  # stopped early: no change

    def test_link_failure_changes_path(self) -> None:
        net = standard()
        net.remove_link("x", "y")
        for algo in (dijkstra, bellman_ford):
            r = algo(net, "u")
            self.assertEqual(r.cost_to("z"), 7)
            self.assertEqual(r.path_to("z"), ["u", "x", "w", "y", "z"])

    def test_cost_modification_changes_path(self) -> None:
        net = standard()
        net.set_cost("w", "y", 10)
        r = dijkstra(net, "u")
        self.assertEqual(r.cost_to("w"), 4)
        self.assertEqual(r.path_to("w"), ["u", "x", "w"])

    def test_partition_reports_unreachable(self) -> None:
        net = standard()
        for a, b in (("x", "y"), ("w", "y"), ("w", "z")):
            net.remove_link(a, b)
        for algo in (dijkstra, bellman_ford):
            r = algo(net, "u")
            self.assertFalse(r.is_reachable("z"))
            self.assertEqual(r.cost_to("z"), INF)
            self.assertIsNone(r.path_to("z"))
            self.assertIsNone(r.next_hop("y"))

    def test_isolated_and_single_node(self) -> None:
        net = Network()
        net.add_node("A")
        for algo in (dijkstra, bellman_ford):
            self.assertEqual(algo(net, "A").path_to("A"), ["A"])

    def test_unknown_source_and_destination(self) -> None:
        with self.assertRaises(TopologyError):
            dijkstra(standard(), "nope")
        with self.assertRaises(KeyError):
            dijkstra(standard(), "u").path_to("nope")

    def test_algorithms_agree_on_random_graphs(self) -> None:
        for seed in range(40):
            net = random_connected_network(30, seed=seed)
            d, b = dijkstra(net, "R0"), bellman_ford(net, "R0")
            for node in net.nodes:
                self.assertAlmostEqual(d.dist[node], b.dist[node])
                # every reported path must actually cost what is claimed
                path = d.path_to(node)
                cost = sum(net.cost(p, q) for p, q in zip(path, path[1:]))
                self.assertAlmostEqual(cost, d.dist[node])


class DistanceVectorTests(unittest.TestCase):
    def assert_matches_dijkstra(self, sim: DistanceVectorSimulator) -> None:
        net = sim.network
        for src in net.nodes:
            truth = dijkstra(net, src)
            for dst, cost in truth.dist.items():
                got = sim.cost(src, dst)
                self.assertEqual(INF if got >= sim.infinity else got, cost, (src, dst))

    def test_converges_to_shortest_paths(self) -> None:
        sim = DistanceVectorSimulator(standard())
        self.assertTrue(sim.run().converged)
        self.assert_matches_dijkstra(sim)

    def test_count_to_infinity_and_poisoned_reverse(self) -> None:
        topo = load_network(ROOT / "topologies" / "count_to_infinity.json")
        rounds = {}
        for poison in (False, True):
            sim = DistanceVectorSimulator(topo, poisoned_reverse=poison)
            sim.run()
            sim.change_link("x", "y", 60)
            result = sim.run()
            self.assertTrue(result.converged)
            self.assert_matches_dijkstra(sim)
            rounds[poison] = result.round_count
        self.assertGreater(rounds[False], 40)  # slow: counting up to 50/51
        self.assertLess(rounds[True], 5)

    def test_partition_counts_to_infinity_then_unreachable(self) -> None:
        sim = DistanceVectorSimulator(standard(), infinity=16)
        sim.run()
        for a, b in (("x", "y"), ("w", "y"), ("w", "z")):
            sim.change_link(a, b, None)
        result = sim.run()
        self.assertTrue(result.converged)
        self.assertGreater(result.round_count, 3)
        self.assertIsNone(sim.table("u")["z"].next_hop)
        self.assert_matches_dijkstra(sim)

    ##EK TEST BAŞLADI:
    def test_default_infinity_after_cost_increase(self) -> None:
        net = Network()

        for node in "ABC":
            net.add_node(node)

        net.add_link("A", "B", 1)
        net.add_link("B", "C", 1)

        for poison in (False, True):
            with self.subTest(poisoned_reverse=poison):
                sim = DistanceVectorSimulator(
                    net, poisoned_reverse=poison
                )

                self.assertTrue(sim.run().converged)

                sim.change_link("A", "B", 10)

                self.assertTrue(sim.run().converged)
                self.assertEqual(sim.cost("A", "C"), 11)
                self.assert_matches_dijkstra(sim)


    ##EK TEST BİTTİ


    def test_does_not_mutate_caller_network(self) -> None:
        net = standard()
        sim = DistanceVectorSimulator(net)
        sim.change_link("x", "y", None)
        self.assertTrue(net.has_link("x", "y"))


class TopologyIOTests(unittest.TestCase):
    def test_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = save_network(standard(), Path(tmp) / "t.json")
            self.assertEqual(list(load_network(path).links()), list(standard().links()))

    def test_rejects_malformed_documents(self) -> None:
        bad_docs = [
            [],
            {"links": "nope"},
            {"evil": 1},
            {"links": [{"a": "A", "b": "B"}]},
            {"links": [{"a": "A", "b": "B", "cost": 1, "x": 2}]},
            {"links": [{"a": "A", "b": "B", "cost": -5}]},
            {"nodes": ["A", "A"]},
        ]
        for doc in bad_docs:
            with self.subTest(doc=doc), self.assertRaises(TopologyError):
                network_from_dict(doc)

    def test_rejects_invalid_json_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "bad.json"
            p.write_text("{not json", encoding="utf-8")
            with self.assertRaises(TopologyError):
                load_network(p)
            p.write_text(json.dumps({"links": []}), encoding="utf-8")
            self.assertEqual(load_network(p).node_count, 0)


class CliTests(unittest.TestCase):
    def run_cmds(self, *commands: str) -> tuple[str, RoutingShell]:
        out = io.StringIO()
        shell = RoutingShell(standard(), stdout=out)
        for c in commands:
            shell.onecmd(c)
        return out.getvalue(), shell

    def test_route_and_compare(self) -> None:
        out, shell = self.run_cmds("route both u z --trace", "compare u")
        self.assertIn("u -> x -> y -> z  (total cost 4)", out)
        self.assertIn("costs identical", out)
        self.assertEqual(shell.error_count, 0)

    def test_errors_are_reported_not_raised(self) -> None:
        out, shell = self.run_cmds("link add u u 1", "cost a b c", "route x", "bogus", "dv run")
        self.assertEqual(shell.error_count, 5)
        self.assertEqual(out.count("error:"), 5)
##ekleme yaptığım yer:

    def test_dot_export_handles_file_errors(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "missing" / "graph.dot"
            good = Path(tmp) / "graph.dot"

            out, shell = self.run_cmds(
                f'dot "{bad.as_posix()}"',
                f'dot "{good.as_posix()}" u z',
                "route both u z",
            )

            self.assertEqual(shell.error_count, 1)
            self.assertIn("error:", out)
            self.assertFalse(bad.exists())
            self.assertIn(
                "graph network {",
                good.read_text(encoding="utf-8")
            )
            self.assertIn(
                "color=red",
                good.read_text(encoding="utf-8")
            )
            self.assertIn("total cost 4", out)
##ekleme bitti

    def test_partition_via_cli(self) -> None:
        out, _ = self.run_cmds("link del x y", "link del w y", "link del w z", "route dijkstra u z")
        self.assertIn("UNREACHABLE", out)


if __name__ == "__main__":
    unittest.main()
