# Routing Algorithms Simulator (Project 7)

Command-line simulator that models routers as nodes and links as weighted
edges, computes shortest paths with **Dijkstra** and **Bellman-Ford**, and
shows every step of both algorithms. A separate **distributed
distance-vector** simulator demonstrates convergence and count-to-infinity,
which the centralised Bellman-Ford computation cannot model.

Pure Python standard library, no third-party dependencies.

## Requirements

* Python 3.10 or newer (revision verified on Windows with Python 3.10.5)
* Optional: Graphviz (`dot`) to render exported topology pictures

## Quick start

```bash
cd routing-sim
python -m routing_sim -t topologies/standard.json      # interactive shell
python -m unittest discover -s tests -v                # 30 unit tests
python run_scenarios.py                                # regenerate results/*.log
```

On Windows, use `py` instead of `python` if the Python launcher is available
but `python` is not on PATH. Run the commands from the inner `routing-sim/`
folder containing `run_scenarios.py` and `tests/`.

Run a single scenario live (for the presentation demo):

```bash
python -m routing_sim -t topologies/standard.json -s scenarios/02_link_failure.txt
```

To save scenario logs outside the project (PowerShell example):

```powershell
py run_scenarios.py --out "$env:TEMP/routing-sim-test"
Get-Content .\results\08_scale.log -Encoding UTF8
```

## Commands

| Command | Purpose |
|---|---|
| `load FILE` / `save FILE` | Read / write a JSON topology |
| `node add NAME` / `node del NAME` | Add / remove a router |
| `link add A B COST` | Add a link (missing nodes are created) |
| `link del A B` | Remove a link (link failure) |
| `cost A B NEW` | Modify a link cost |
| `show` | Nodes, links, connected segments |
| `route dijkstra\|bf\|both SRC [DST] [--trace]` | Path + total cost, or full forwarding table; `--trace` prints every step |
| `compare SRC` | Runs both algorithms and verifies all costs match |
| `dv start [--poison] [--infinity N]` | Start distributed distance-vector simulation on a snapshot |
| `dv run [MAX] [--verbose]`, `dv step` | Exchange vectors until convergence / one round |
| `dv link A B COST\|down` | Change or fail a link inside the DV simulation |
| `dv show`, `dv check` | Routing tables of all nodes / compare against Dijkstra |
| `bench [SIZES]` | Timing on random connected graphs, e.g. `bench 50,100,200` |
| `dot FILE [SRC DST]` | Graphviz export, optional highlighted shortest path |

Example session:

```
routing> route dijkstra u z
u -> z: u -> x -> y -> z  (total cost 4)
routing> link del x y
routing> route dijkstra u z
u -> z: u -> x -> w -> y -> z  (total cost 7)
```

## Topology file format

```json
{
  "nodes": ["A", "B", "C"],
  "links": [{"a": "A", "b": "B", "cost": 4}, {"a": "B", "b": "C", "cost": 1}]
}
```

Node names: 1–32 chars of `A-Z a-z 0-9 _ -`. Costs: finite numbers in
(0, 1 000 000]. Links are undirected.

## Project layout

```
routing_sim/
  graph.py            Network model + input validation
  algorithms.py       Dijkstra (binary heap) and Bellman-Ford (early exit), traces
  distance_vector.py  Distributed DV simulator (rounds, messages, poisoned reverse)
  formatting.py       Text tables (textbook-style Dijkstra table, BF iterations)
  topology_io.py      Safe JSON load/save, Graphviz export
  benchmark.py        Random connected graph generator + timing
  cli.py              Interactive shell / script runner
topologies/           standard.json (6 routers), count_to_infinity.json, campus8.json
scenarios/            Reproducible command scripts for each required test
results/              Logs produced by run_scenarios.py (test evidence)
tests/                Unit tests
docs/report_notes.md  Technical notes for the report
```

## Test scenarios (required by the assignment)

| # | Scenario | Script | What it shows |
|---|---|---|---|
| 1 | Standard topology | `01_standard_topology.txt` | Full Dijkstra / BF traces, forwarding table, cost agreement |
| 2 | Link failure | `02_link_failure.txt` | x–y removed, u→z cost 4 → 7 via new path |
| 3 | Cost modification | `03_cost_change.txt` | w–y cost 1 → 10 changes u→w path |
| 4 | Partition | `04_partition.txt` | Two segments, destinations reported UNREACHABLE, healing |
| 5 | Error conditions | `05_error_conditions.txt` | 11 invalid commands rejected, topology intact |
| 6 | DV convergence | `06_dv_count_to_infinity.txt` | Good news fast (2 rounds), bad news slow (47 rounds), poisoned reverse (3 rounds) |
| 7 | DV partition | `07_dv_partition.txt` | Counting to infinity (16) after partition |
| 8 | Scale | `08_scale.txt` | 10 → 1600 routers, five runs per size, median runtime and relaxations |

## Design decisions

* **Validation at the boundary**: every mutation goes through `Network`, so
  algorithms never see self-loops, duplicate links, NaN/∞/negative costs.
  JSON loading has a size limit, a strict schema and no code execution.
* **Determinism**: neighbours and edges are processed in sorted order and
  ties keep the first-found predecessor, so traces are reproducible.
  Equal-cost paths may still differ between the two algorithms; `compare`
  therefore checks costs, not paths.
* **Tracing is opt-in**: snapshots cost O(V) memory per step, so normal
  runs (and the benchmark) do not record them.
* **Complexity**: Dijkstra O((V+E) log V) with lazy-deletion heap;
  Bellman-Ford O(V·E) worst case, stops as soon as an iteration changes nothing.
* **Command error handling**: the command decorator converts validation and
  file-system errors (`OSError`) into `error: ...` messages and counts them;
  `--script` exits with status 1 if any command failed. An invalid DOT output
  path does not terminate the shell.
* **DV infinity policy**: the automatic finite infinity threshold starts at
  the sum of link costs plus one and grows when needed after link changes.
  Stored unreachable markers (including cached neighbour advertisements) are
  migrated to the new threshold. An explicitly supplied threshold remains
  fixed. Automatic threshold adjustment is simulator-wide bookkeeping, not a
  real distributed routing protocol operation.
* **Portable scenario runner**: uses `os.chdir` with `try/finally` to restore
  the working directory, including on Python 3.10; absolute external output
  paths are supported.

## Verification

The revised suite contains 30 tests (27 in `tests/test_routing.py` and three
in `tests/test_regressions.py`). The new independent Floyd–Warshall reference
checks both algorithms on 20 eight-node random graphs (2,560 source/destination
comparisons), including unreachable nodes and fractional costs. Additional tests
cover automatic infinity expansion, expensive reconnection, explicit infinity
limits, and recovery after a failed DOT export.

Windows / Python 3.10.5 verification: all 30 tests passed; all eight scenario
scripts completed with zero rejected commands except scenario 5, which
intentionally rejects 11 invalid commands. The external output directory was
also tested successfully. See `results/*.log` and `docs/report_notes.md`.

The scale experiment uses sizes 10, 50, 100, 200, 400, 800 and 1600, base seed
42 (graph seed = 42 + size), source R0, positive link costs 1–20, and five
runs per size. Each algorithm uses the same graph at a given size. Timings
are medians of Python algorithm execution, not real router forwarding times.

