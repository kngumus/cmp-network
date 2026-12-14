# Technical notes for the report

Material the group can adapt into the report sections (Design, Findings,
Evaluation). Scenario measurements come from `results/*.log` and can be regenerated
with `python run_scenarios.py` (or `py run_scenarios.py` on Windows); timings
vary by machine. The benchmark snapshot below is from the verified Windows
Python 3.10.5 run. The DV round/message counts were also reproduced on a
separate copy with the automatic infinity correction applied.

## 1. Algorithm comparison

| Property | Dijkstra | Bellman-Ford |
|---|---|---|
| Idea | Greedy: permanently settle the closest unsettled node | Relax every edge repeatedly until nothing improves |
| Complexity (this implementation) | O((V+E) log V), binary heap | O(V·E) worst case, early exit |
| Negative costs | Not allowed by the algorithm | Theoretical algorithm permits negative edges and detects reachable negative cycles; this simulator rejects non-positive costs for both algorithms |
| Information needed | Whole topology (link-state) | Whole topology here; only neighbours in the distributed form (distance-vector) |
| Protocol family | OSPF, IS-IS | RIP (distributed variant) |
| Standard topology, source u | 6 nodes settled, 10 relaxations | 2 iterations, 40 relaxations |
| After x–y failure, source u | 6 nodes settled, 9 relaxations | 3 iterations, 54 relaxations |
| 1600 routers / 4799 links | 6.745 ms | 26.113 ms (9 iterations) |

Observations:

* Both algorithms always produced identical costs (40 random graphs in the
  unit tests, independent Floyd–Warshall checks and scenario comparisons). Paths can differ only when two
  paths have equal cost.
* Bellman-Ford's iteration count is far below the V−1 bound because the
  in-place variant uses distances updated earlier in the same pass and the
  loop stops at the first pass without changes. The worst-case V−1 bound
  still applies.
* Dijkstra counts an attempted relaxation only when the neighbour is not yet
  settled (one per undirected link in a connected graph). Bellman-Ford scans
  all 2E directed edges per iteration, but counts a relaxation attempt only
  when the source distance is finite. The different amounts of work and
  implementation overhead help explain the measured 3.1–4.1× runtime gap.
* Raising a link cost can invalidate a route using that link; lowering a cost
  can also create a better route that previously did not use that link. Both
  centralised algorithms recalculate from the updated topology.

## 2. Example steps (standard topology, source u)

Dijkstra (textbook table, `route dijkstra u --trace`):

```
Step | N'     | D(v),p(v) | D(w),p(w) | D(x),p(x) | D(y),p(y) | D(z),p(z)
0    | u      | 2,u       | 5,u       | 1,u       | ∞         | ∞
1    | ux     | 2,u       | 4,x       |           | 2,x       | ∞
2    | uxv    |           | 4,x       |           | 2,x       | ∞
3    | uxvy   |           | 3,y       |           |           | 4,y
4    | uxvyw  |           |           |           |           | 4,y
5    | uxvywz |           |           |           |           |
```

Bellman-Ford (`route bf u --trace`): iteration 1 performs 9 improving
relaxations and already reaches the final values; iteration 2 makes no
change and the algorithm stops.

## 3. Why centralised Bellman-Ford does not model distributed convergence

`bellman_ford()` runs in one process that holds the *entire, current*
topology. Every relaxation immediately sees the latest distance of every
node, and a topology change simply triggers a fresh computation from
scratch. In a real distance-vector protocol:

1. **Each router knows only its own links** and the last vector each
   neighbour sent. It never sees the whole graph.
2. **Information is delayed**: vectors travel one hop per exchange, so a
   change at one end of the network needs several rounds to reach the
   other end.
3. **State is stale, not recomputed**: after a change, routers keep using
   old neighbour vectors, which may describe routes that pass through the
   router itself. This produces routing loops and **count-to-infinity**.
4. **Messages are asynchronous and can be lost**; convergence time and
   overhead (number of messages) are real costs.

The centralised algorithm hides all four effects: it converges in one call,
never uses stale information and therefore never loops. Our
`distance_vector.py` module models points 1–3 (synchronous rounds; message
loss is listed as a limitation) and measures the difference:

| Event (count_to_infinity.json) | Centralised BF/Dijkstra | Distributed DV |
|---|---|---|
| Initial convergence | 1 computation | 2 rounds, 10 messages |
| x–y cost 4 → 1 (good news) | 1 computation | 2 rounds, 6 messages |
| x–y cost 4 → 60 (bad news) | 1 computation | **47 rounds, 96 messages** (y and z bounce the route to x upward 1 by 1 until 50/51) |
| Same, with poisoned reverse | 1 computation | 3 rounds, 8 messages |
| Partition of standard topology, infinity = 16 | Immediately UNREACHABLE | 15 rounds, 129 messages counting up to 16 |

Poisoned reverse prevents the two-node loop shown here, but does not
eliminate all longer routing loops. RIP uses a finite metric ceiling of 16;
our weighted simulator uses this only as a RIP-like optional limit, not as
an implementation of the RIP wire protocol.

Automatic infinity is initially the sum of all link costs plus one. On a
link change it grows if necessary and migrates old unreachable markers in
routing tables and cached neighbour vectors. A user-specified ceiling stays
fixed, even when it excludes a physically reachable route. The automatic
adjustment is global simulator bookkeeping and is not part of a real local
router's distributed protocol.

## 4. Limitations / remaining work

* DV rounds are synchronous and lossless; real routers use timers, jitter
  and may lose updates.
* Links are undirected and symmetric; asymmetric costs are not modelled.
* Timings come from a single-threaded Python implementation and are only
  meaningful relative to each other, not as absolute router performance.
* No GUI; the topology picture is produced via Graphviz export (`dot`).

## 5. Updated scale experiment

Windows, Python 3.10.5; five runs per size, median elapsed time in milliseconds;
source R0; base seed 42 (actual graph seed 42 + node count); costs 1–20.
The same connected graph is used for both algorithms and all repetitions at
that size. Graph construction and trace formatting are not included in the
algorithm-reported elapsed time. Each repetition checks distance agreement.

| Nodes | Links | Dijkstra ms | Dijkstra relax | BF ms | BF iterations | BF relax | BF/Dijkstra |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 10 | 29 | 0.024 | 29 | 0.085 | 3 | 174 | 3.5x |
| 50 | 149 | 0.137 | 149 | 0.553 | 4 | 1118 | 4.0x |
| 100 | 299 | 0.364 | 299 | 1.257 | 6 | 3383 | 3.4x |
| 200 | 599 | 0.612 | 599 | 1.894 | 5 | 4904 | 3.1x |
| 400 | 1199 | 1.406 | 1199 | 4.833 | 6 | 13321 | 3.4x |
| 800 | 2399 | 2.663 | 2399 | 10.898 | 7 | 30580 | 4.1x |
| 1600 | 4799 | 6.745 | 4799 | 26.113 | 9 | 76719 | 3.9x |

Dijkstra was faster at all seven sizes in this workload. The result does not
establish universal runtime ratios or real network forwarding performance.
One graph per size and a fixed algorithm execution order limit the scope of
the performance comparison. At 1600 nodes, Bellman-Ford used nine iterations
and approximately 3.9 times the median execution time of Dijkstra.

## 6. Revision verification and regression evidence

- Original suite: 25 tests passed. Revised suite: 30 tests passed in 0.197 s
  on Windows with Python 3.10.5.
- Automatic infinity regression: A–B–C initially has link costs 1 and 1.
  Raising A–B to 10 must produce A-to-C cost 11, not an unreachable result.
  Verified with poisoned reverse enabled and disabled.
- Reconnection regression: disconnect B–C, converge, then reconnect with
  cost 10. A-to-C and C-to-A must both return 11.
- Explicit infinity regression: a ceiling of 16 stays fixed after a cost
  increase even though centralised Dijkstra still finds cost 21.
- DOT export regression: a missing parent directory previously raised
  FileNotFoundError. After catching OSError, the test passes; a valid DOT
  file is written and a subsequent routing command still returns cost 4.
- Independent reference: 20 eight-node graphs, two algorithms and all
  source/destination pairs yield 2,560 comparisons against Floyd–Warshall.
  Paths, costs, reachability and absence of repeated nodes are checked.
- Scenario runner: replaced Python 3.11-only contextlib.chdir with os.chdir
  and try/finally. Output paths are no longer forced to be relative to the
  project root. Both default and external output directories were verified.
- All eight scenario scripts completed; only scenario 5 rejected commands
  (11 intentional invalid inputs). The campus topology comparison returned
  identical costs for all eight destinations; GUEST–CORE2–CORE1–ADMIN costs 9.

## 7. Reporting and contributions

Use the final submitted logs as evidence. Record actual individual student
contributions and AI-assisted resources accurately, including assistance with
review, debugging, regression tests and documentation. No claim of work or
understanding by an individual should be made without verification.
