# Performance

Back to the [task index](../../TODOS.md), which explains the format.

## Ready to start

### SPEED-01: Faster runs: arrays, geometry reuse, then Numba

**Depends on:** Nothing

**Why:** A prototype cuts a 15-satellite Monte Carlo sample from 6.29 s to 17 ms, including link selection, once geometry is computed. Timings and prototypes are in [`for_agents/perf/`](../../for_agents/perf/README.md).

**Where:** `src/roi_coverage.py`, `src/network_performance.py`, `src/pnt_performance.py`, `src/dte_performance.py`, `src/isl_performance.py`

**Steps:**

Share of a 3-sample Monte Carlo run at 15 satellites, with the ISL file already saved: visibility 40%, ISL capacity 19%, PNT 12%, routing 6.6%, link selection 6.2%, DTE rates 5%. Work in this order:

1. **Visibility.** Return arrays instead of a dict per visible satellite. The rest depends on this. Network and PNT each compute it again in every sample.
2. **Geometry reuse.** Compute geometry once per constellation and reuse it for every sample, because failures don't move satellites. Link selection must still rerun.
3. **ISL capacity, then PNT, then DTE rates,** in chunked NumPy. A full (T, S, S) float64 array is 1 GB at 80k steps and 40 satellites. Convert the ISL pair check too: it is slow on the first run, before the ISL file exists.
4. **Link selection, then routing,** in Numba. Links are held from step to step, so the steps of one sample must run in order. Routing is one array-based Dijkstra per source user. Do not use a maximum spanning tree for routing: it needs symmetric capacities. Add `numba` to `requirements.txt`.
5. **Processes across constellations,** only if sweeps are still slow.

Run `for_agents/perf/bench.py check` after each step. It needs `numba`.

**Done when:** Not defined yet. After each step, `bench.py check` must show that results still match.

**Open questions:** None recorded.

**Related:** [ORBIT-01](orbits.md#orbit-01-read-orbits-from-files), [BUG-08](bugs.md#bug-08-crosslink-types-that-cant-link-to-each-other-are-slow), [BUG-09](bugs.md#bug-09-one-crosslink-terminal-per-satellite-is-slow)

## Needs a decision

None.

## Blocked

None.

## Deferred

None.
