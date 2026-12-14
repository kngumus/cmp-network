
import math
import random
import unittest

from routing_sim.algorithms import dijkstra, bellman_ford
from routing_sim.distance_vector import DistanceVectorSimulator
from routing_sim.graph import Network


class RoutingRegressionTests(unittest.TestCase):

    def test_against_floyd_warshall(self):
        for seed in range(20):
            rng = random.Random(seed)
            net = Network()
            nodes = [f"R{i}" for i in range(8)]

            for node in nodes:
                net.add_node(node)

            for i, a in enumerate(nodes):
                for b in nodes[i + 1:]:
                    if rng.random() < 0.3:
                        net.add_link(
                            a, b, rng.randint(1, 20) / 2
                        )

            # Independent Floyd-Warshall reference
            dist = {
                (a, b): 0.0 if a == b else math.inf
                for a in nodes
                for b in nodes
            }

            for link in net.links():
                dist[link.a, link.b] = link.cost
                dist[link.b, link.a] = link.cost

            for k in nodes:
                for a in nodes:
                    for b in nodes:
                        dist[a, b] = min(
                            dist[a, b],
                            dist[a, k] + dist[k, b]
                        )

            # Verify both routing algorithms
            for algo in (dijkstra, bellman_ford):
                for a in nodes:
                    result = algo(net, a)

                    for b in nodes:
                        with self.subTest(
                            seed=seed,
                            algo=algo.__name__,
                            src=a,
                            dst=b
                        ):
                            self.assertEqual(
                                result.cost_to(b),
                                dist[a, b]
                            )

                            path = result.path_to(b)

                            if math.isinf(dist[a, b]):
                                self.assertIsNone(path)
                            else:
                                self.assertIsNotNone(path)

                                self.assertEqual(
                                    (path[0], path[-1]),
                                    (a, b)
                                )

                                self.assertEqual(
                                    len(path),
                                    len(set(path))
                                )

                                actual_cost = sum(
                                    net.cost(x, y)
                                    for x, y in zip(
                                        path, path[1:]
                                    )
                                )

                                self.assertEqual(
                                    actual_cost,
                                    dist[a, b]
                                )

    def test_dv_reconnect_with_expensive_link(self):
        net = Network()

        for node in "ABC":
            net.add_node(node)

        net.add_link("A", "B", 1)
        net.add_link("B", "C", 1)

        for poison in (False, True):
            with self.subTest(poisoned_reverse=poison):
                sim = DistanceVectorSimulator(
                    net,
                    poisoned_reverse=poison
                )

                self.assertTrue(sim.run().converged)

                # Disconnect C
                sim.change_link("B", "C", None)
                self.assertTrue(sim.run().converged)

                self.assertGreaterEqual(
                    sim.cost("A", "C"),
                    sim.infinity
                )

                # Restore connectivity with a higher cost
                sim.change_link("B", "C", 10)
                self.assertTrue(sim.run().converged)

                self.assertEqual(sim.cost("A", "C"), 11)
                self.assertEqual(sim.cost("C", "A"), 11)

    def test_dv_explicit_infinity_stays_fixed(self):
        net = Network()

        for node in "ABC":
            net.add_node(node)

        net.add_link("A", "B", 1)
        net.add_link("B", "C", 1)

        for poison in (False, True):
            with self.subTest(poisoned_reverse=poison):
                sim = DistanceVectorSimulator(
                    net,
                    infinity=16,
                    poisoned_reverse=poison
                )

                self.assertTrue(sim.run().converged)

                sim.change_link("A", "B", 20)
                self.assertTrue(sim.run().converged)

                # Explicit infinity must remain unchanged
                self.assertEqual(sim.infinity, 16)

                # The centralized shortest path still exists
                self.assertEqual(
                    dijkstra(sim.network, "A").cost_to("C"),
                    21
                )

                # RIP-like distance limit is respected
                self.assertGreaterEqual(
                    sim.cost("A", "C"),
                    sim.infinity
                )


if __name__ == "__main__":
    unittest.main()
