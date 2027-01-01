# for_agents: what earlier agents settled, and tools worth reusing

Read [`../agent_summary.md`](../agent_summary.md) (the code as it is) and [`../TODOS.md`](../TODOS.md) (what is left) first. This folder adds:

| Item | Use it when |
|---|---|
| [`DECISIONS.md`](DECISIONS.md) | Before changing a modelling choice. Gives each decision, its reason, its evidence, and what is still open |
| [`geometry/check_geometry.py`](geometry/check_geometry.py) | After changing propagation, frames, visibility or PNT, or adding an orbit source such as SPK files. Compares `src/` with an independent model |
| [`geometry/oracle.py`](geometry/oracle.py) | Library for the above. Imports nothing from `src/`; keep it that way. Includes an SPK writer |
| [`geometry/make_reference.py`](geometry/make_reference.py) | After changing a constant or convention on purpose. Rebuilds the reference data in `tests/data/` from the oracle, never from `src/` |
| [`links/link_rules.py`](links/link_rules.py) | Before changing how ISLs are chosen. Scores selection rules on splits, throughput and switching, with an exact solver for what is possible |
| [`links/link_oracle.py`](links/link_oracle.py) | After rewriting link budgets, link selection or routing. Independent check on random mixed fleets |
| [`perf/bench.py`](perf/bench.py) | Doing the speed work in `TODOS.md`. Checks and times the array kernels against `src/` |
| [`perf/kernels.py`](perf/kernels.py) | Starting point for that work: NumPy and Numba versions of the slow parts, matched to `src/` at `81a286e` |
| [`perf/profile_stages.py`](perf/profile_stages.py) | Finding where `main.py` spends its time |

`perf/common.py` and `perf/config40.yaml` (40 satellites) support the `perf/` scripts.

## Running

From the repo root. Prefix each with `conda run -n Astro_SP python`. Times are from an M3 Pro.

```
for_agents/geometry/check_geometry.py --random 40              # seconds
for_agents/geometry/check_geometry.py --config configurations/simple_lunar_config.yaml
for_agents/links/link_oracle.py                                # seconds
for_agents/links/link_rules.py --terminals 3 2 1               # every timestep, no failures
for_agents/links/link_rules.py --terminals 3 2 mix --draws 200 --every 100
for_agents/links/link_rules.py --self-test
for_agents/perf/bench.py check                                 # about 30 s
for_agents/perf/bench.py kernels 15                            # or 40, which takes a few minutes
for_agents/perf/bench.py mc 15 -n 3
for_agents/perf/bench.py mc 40 --days 6.78 --fast-only         # 80k timesteps
for_agents/perf/profile_stages.py --mc 3
```

- The checks exit non-zero on a mismatch. No script writes to `results/`.
- `pytest` does not collect these scripts. They call private `src/` functions, so a rename breaks them with an error; fix the script or delete it.
- `perf/` needs `numba`, which is installed in `Astro_SP` but is not in `requirements.txt`.
- If you change the ISL selection rule on purpose, update `select()` in `link_oracle.py` first.
- The geometry oracle is two-body. It can check frames, sites and visibility for halo or frozen orbits, but not their dynamics.

## Speed, measured on the refactored code

Milliseconds at 15 / 40 satellites, 11,803 timesteps, Numba on 11 threads. A second run at 15 satellites was 5-30% faster, so treat these as approximate.

| Hot spot | `src/` now | NumPy | Numba |
|---|---|---|---|
| User visibility | 1593 / 3335 | 24 / 64 | 1.5 / 4.8 |
| ISL pair check | 4123 / 30236 | 32 / 290 | 1.1 / 10.8 |
| ISL capacity | 1774 / 7557 | 9 / 78 | 1.1 / 11.2 |
| Link selection | 523 / 2597 | not tried | 3.5 / 19 |
| Routing | 388 / 726 | not tried | 4.2 / 19 |
| PNT | 945 / 1938 | 9.5 / 18 | 0.3 / 0.5 |

- **Whole Monte Carlo sample, geometry reused:** 6.53 s to 12 ms at 15 satellites (geometry once: 133 ms); 16.63 s to 54 ms at 40 (geometry once: 247 ms). A 2026-12-31 rerun at 15 satellites gave 5.78 s to 10.9 ms.
- **Order of work:** with 3 samples and a saved ISL file, visibility takes 41%, ISL capacity 20%, PNT 12%, link selection 7%, routing about 6%. Routing is not the priority. `TODOS.md` "Next up" turns this into steps.
- **Compile cost:** about 4 s for the first full evaluation in a process.
- **Scarce terminals stay slow.** The repair step in link selection is still Python. At 40 satellites and 1,181 timesteps, a sample takes 7.6 s with 1 terminal each, 0.45 s with 2. At 3 each, no timestep needed repair in the runs above. Compile the repair only if such designs are swept.
- **Memory:** 80,025 timesteps at 40 satellites peak at 2.4 GB.
- **From the older, pre-refactor tests, not rerun:**
  - GPU: the pair check at 40 satellites and 80k steps took 36 ms with Numba, 267 ms with PyTorch on the Mac GPU.
  - Processes: 40 designs × 20 samples took 7.1 s in one multi-threaded process and 3.1 s with 10 workers, plus 3–4 s of startup. Use one Numba thread per worker.
