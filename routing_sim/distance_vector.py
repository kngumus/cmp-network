"""Distributed distance-vector (RIP-like) routing simulator.

Unlike ``algorithms.bellman_ford`` - which sees the whole graph and computes
in one place - every node here only knows:

* the costs of its own attached links, and
* the last distance vector each neighbour advertised to it.

Nodes exchange vectors in synchronous rounds and apply the Bellman-Ford
equation ``D_x(y) = min_v { c(x, v) + D_v(y) }`` locally. Only nodes whose
vector changed advertise in the next round (triggered updates). This makes
convergence time, message count and the count-to-infinity problem visible,
none of which the centralised algorithm can show.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .graph import Network, TopologyError, validate_cost

INF = float("inf")


@dataclass(frozen=True, slots=True)
class Route:
    cost: float
    next_hop: str | None


@dataclass(frozen=True, slots=True)
class RouteChange:
    node: str
    dest: str
    old: Route | None
    new: Route


@dataclass(frozen=True, slots=True)
class RoundResult:
    round: int
    messages: int
    changes: tuple[RouteChange, ...]


@dataclass
class RunResult:
    converged: bool
    rounds: list[RoundResult] = field(default_factory=list)

    @property
    def round_count(self) -> int:
        return len(self.rounds)

    @property
    def message_count(self) -> int:
        return sum(r.messages for r in self.rounds)


@dataclass
class _NodeState:
    table: dict[str, Route] = field(default_factory=dict)
    neighbor_vectors: dict[str, dict[str, float]] = field(default_factory=dict)


class DistanceVectorSimulator:
    def __init__(
        self,
        network: Network,
        *,
        infinity: float | None = None,
        poisoned_reverse: bool = False,
    ) -> None:
        if network.node_count == 0:
            raise TopologyError("cannot simulate an empty network")
        self._net = network.copy()  # the simulator owns its own topology
        # Default "infinity" is larger than any simple path, so it never cuts
        # a real route; pass e.g. 16 to mimic RIP.
        default_inf = sum(link.cost for link in self._net.links()) + 1
        self._automatic_infinity = infinity is None
        self.infinity = default_inf if infinity is None else validate_cost(infinity)  ##3 LINES ARE FIXED ^^
        self.poisoned_reverse = poisoned_reverse
        self.round = 0
        self._state = {n: _NodeState() for n in self._net.nodes}
        self._pending: set[str] = set()
        for node in self._state:
            self._recompute(node)
            self._pending.add(node)

    # ----------------------------------------------------------------- queries
    @property
    def network(self) -> Network:
        return self._net.copy()

    @property
    def converged(self) -> bool:
        return not self._pending

    def table(self, node: str) -> dict[str, Route]:
        self._net.require_node(node)
        return dict(self._state[node].table)

    def cost(self, node: str, dest: str) -> float:
        route = self.table(node).get(dest)
        return INF if route is None else route.cost

    # -------------------------------------------------------------- simulation
    def step(self) -> RoundResult:
        """One synchronous round: pending nodes advertise, receivers recompute."""
        deliveries: list[tuple[str, str, dict[str, float]]] = []
        for sender in sorted(self._pending):
            for receiver in sorted(self._net.neighbors(sender)):
                deliveries.append((receiver, sender, self._advertisement(sender, receiver)))
        self._pending.clear()

        for receiver, sender, vector in deliveries:
            self._state[receiver].neighbor_vectors[sender] = vector

        changes: list[RouteChange] = []
        for receiver in sorted({r for r, _, _ in deliveries}):
            node_changes = self._recompute(receiver)
            if node_changes:
                changes.extend(node_changes)
                self._pending.add(receiver)

        self.round += 1
        return RoundResult(self.round, len(deliveries), tuple(changes))

    def run(self, max_rounds: int = 1000) -> RunResult:
        if max_rounds < 1:
            raise ValueError("max_rounds must be >= 1")
        result = RunResult(converged=False)
        while self._pending and len(result.rounds) < max_rounds:
            result.rounds.append(self.step())
        result.converged = not self._pending
        return result

    def change_link(self, a: str, b: str, cost: float | None) -> None:
        """Change (cost) or fail (cost=None) a link; only a and b notice locally."""
        if cost is None:
            self._net.remove_link(a, b)
            self._state[a].neighbor_vectors.pop(b, None)
            self._state[b].neighbor_vectors.pop(a, None)
        elif self._net.has_link(a, b):
            self._net.set_cost(a, b, cost)
        else:
            self._net.add_link(a, b, cost)
        self._expand_infinity_if_needed() ##added to check infinity at link change 

        for endpoint in (a, b):
            self._recompute(endpoint)
            # Advertise even without a change so a new neighbour learns our vector.
            self._pending.add(endpoint)

    # --------------------------------------------------------------- internals
    
    ##EKLENTİ YAPILAN KOD:
    def _expand_infinity_if_needed(self) -> None:
        if not self._automatic_infinity:
            return

        new_inf = sum(
            link.cost for link in self._net.links()
        ) + 1

        if new_inf <= self.infinity:
            return

        old_inf = self.infinity
        self.infinity = new_inf

        # Update the simulation-wide unreachable marker
        # in stored routing tables and neighbor vectors.
        for state in self._state.values():
            for dest, route in state.table.items():
                if route.cost >= old_inf:
                    state.table[dest] = Route(new_inf, None)

            for vector in state.neighbor_vectors.values():
                for dest, cost in vector.items():
                    if cost >= old_inf:
                        vector[dest] = new_inf

    ##EKLENTİ YAPILAN KODUN SONU
    
    
    
    def _advertisement(self, sender: str, receiver: str) -> dict[str, float]:
        table = self._state[sender].table
        if not self.poisoned_reverse:
            return {d: r.cost for d, r in table.items()}
        return {
            d: (self.infinity if r.next_hop == receiver and d != receiver else r.cost)
            for d, r in table.items()
        }

    def _recompute(self, node: str) -> list[RouteChange]:
        state = self._state[node]
        links = self._net.neighbors(node)
        dests = {node, *links, *state.table}
        for vector in state.neighbor_vectors.values():
            dests.update(vector)

        new_table: dict[str, Route] = {}
        for dest in sorted(dests):
            if dest == node:
                new_table[dest] = Route(0.0, None)
                continue
            best = Route(self.infinity, None)
            for nb in sorted(links):
                via = 0.0 if dest == nb else state.neighbor_vectors.get(nb, {}).get(dest, INF)
                candidate = min(links[nb] + via, self.infinity)
                if candidate < best.cost:
                    best = Route(candidate, nb)
            new_table[dest] = best

        changes = [
            RouteChange(node, d, state.table.get(d), r)
            for d, r in new_table.items()
            if state.table.get(d) != r
        ]
        state.table = new_table
        return changes
