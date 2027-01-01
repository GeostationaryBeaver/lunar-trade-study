# for_agents: what earlier agents settled, and tools worth reusing

Read [`../agent_summary.md`](../agent_summary.md) (the code as it is) and [`../TODOS.md`](../TODOS.md) (what is left) first. This folder adds:

| Item | Use it when |
|---|---|
| [`DECISIONS.md`](DECISIONS.md) | Before changing a modelling choice. Gives each decision, its reason, its evidence, and what is still open |
| [`geometry/check_geometry.py`](geometry/check_geometry.py) | After changing propagation, frames, visibility or PNT. Compares `src/` with an independent model. Stops on non-Kepler orbit types until you give `oracle.py` its own source for them |
| [`geometry/oracle.py`](geometry/oracle.py) | Library for the above. Imports nothing from `src/`; keep it that way. Includes an SPK writer |
| [`geometry/make_reference.py`](geometry/make_reference.py) | After changing a constant or convention on purpose. Rebuilds the reference data in `tests/data/` from the oracle, never from `src/` |
| [`links/link_rules.py`](links/link_rules.py) | Before changing how ISLs are chosen. Scores the rule in use and its alternatives on splits, throughput and switching, with an exact solver for what is possible |
| [`links/link_oracle.py`](links/link_oracle.py) | After rewriting link budgets, link selection, link holding or routing. Independent check on random mixed fleets |
| [`perf/bench.py`](perf/bench.py) | Doing the speed work in `TODOS.md`. Checks and times the array kernels against `src/` |
| [`perf/kernels.py`](perf/kernels.py) | Starting point for that work: NumPy and Numba versions of the slow parts. `bench.py check` shows whether they still match `src/` |
| [`perf/profile_stages.py`](perf/profile_stages.py) | Finding where `main.py` spends its time |

`perf/common.py` and `perf/config40.yaml` support the `perf/` scripts. The config has 40 satellites. Eight of them sit 0.01° in RAAN from where older timings had them, because the loader now rejects satellites that start in the same place.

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
- If you change the ISL selection rule on purpose, update `update()` and `select()` in `link_oracle.py` first.
- The geometry oracle is two-body. It can check frames, sites and visibility for halo or frozen orbits, but not their dynamics.

## Speed, measured on the refactored code

Measured 2026-12-31 with held ISLs. Milliseconds at 15 / 40 satellites, 11,803 timesteps, Numba on 11 threads unless marked serial. Runs vary by up to about 30%.

| Hot spot | `src/` now | NumPy | Numba |
|---|---|---|---|
| User visibility | 1487 / 3016 | 25 / 57 | 1.8 / 4.0 |
| ISL pair check | 4140 / 28649 | 32 / 261 | 1.0 / 10.2 |
| ISL capacity | 1790 / 7211 | 9 / 71 | 1.4 / 9.3 |
| Steps in view (once per design) | 27 / 46 | not tried | 1.0 / 18, serial |
| Link selection | 493 / 3184 | not tried | 9.2 / 44, serial |
| Routing | 465 / 662 | not tried | 3.2 / 14 |
| PNT | 944 / 1788 | 8.6 / 17 | 0.3 / 0.5 |

- **Whole Monte Carlo sample, geometry reused:** 6.29 s to 17 ms at 15 satellites (geometry once: 139 ms); 16.79 s to 92 ms at 40 (geometry once: 313 ms). On one thread: 30 ms and 176 ms.
- **Link selection is serial,** because each step starts from the links held before. Use the cores by running samples in parallel instead.
- **Order of work:** with 3 samples and a saved ISL file, visibility takes 40%, ISL capacity 19%, PNT 12%, routing 6.6%, link selection 6.2%, DTE rates 5%. `TODOS.md` "Next up" turns this into steps.
- **Compile cost:** about 4 s for the first full evaluation in a process.
- **Scarce terminals stay slow.** The repair step in link selection is still Python. At 40 satellites and 1,181 timesteps, a sample takes 8 ms with 3 terminals each, 103 ms with 2, and 8.5 s with 1. Compile the repair only if such designs are swept.
- **Mixed ISL types** that can't link to each other never form one network, so links are chosen again at every step. Results stay right and switching stays low, but it is slower.
- **Memory:** 80,025 timesteps at 40 satellites peak at 2.8 GB.
- **From the older, pre-refactor tests, not rerun:**
  - GPU: the pair check at 40 satellites and 80k steps took 36 ms with Numba, 267 ms with PyTorch on the Mac GPU.
  - Processes: 40 designs × 20 samples took 7.1 s in one multi-threaded process and 3.1 s with 10 workers, plus 3–4 s of startup. Use one Numba thread per worker.
