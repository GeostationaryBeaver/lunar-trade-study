# for_agents: scratch work worth keeping

Checks, prototypes and measurements left by earlier agent work. To get up to speed on the repo, read the [README](../README.md) or [`AGENTS.md`](../AGENTS.md) instead.

| Item | What it is |
|---|---|
| [`geometry/check_geometry.py`](geometry/check_geometry.py) | Compares propagation, frames, visibility and PNT in `src/` with an independent model. Stops on non-Kepler orbit types until `oracle.py` has its own source for them |
| [`geometry/oracle.py`](geometry/oracle.py) | That independent model. Imports nothing from `src/`; keep it that way. Includes an SPK writer |
| [`geometry/make_reference.py`](geometry/make_reference.py) | Rebuilds the reference data in `tests/data/` from the oracle, never from `src/`. For use after changing a constant or convention on purpose |
| [`links/link_oracle.py`](links/link_oracle.py) | Independent check of link budgets, link selection, link holding and routing, on random mixed fleets |
| [`links/link_rules.py`](links/link_rules.py) | Scores the crosslink rule in use and its alternatives |
| [`links/choosing_isls.md`](links/choosing_isls.md) | What that comparison found |
| [`perf/`](perf/README.md) | Speed measurements, and faster prototypes of the slow parts |
| [`baseline_history.md`](baseline_history.md) | Which commits changed the baseline's results during the lunar refactor |

## Running

From the repo root. Put `python` in front of each. Times are from an M3 Pro.

```
for_agents/geometry/check_geometry.py --random 40              # seconds
for_agents/geometry/check_geometry.py --config configurations/simple_lunar_config.yaml
for_agents/links/link_oracle.py                                # seconds
for_agents/links/link_rules.py --terminals 3 2 1               # every timestep, no failures
for_agents/links/link_rules.py --terminals 3 2 mix --draws 200 --every 100
for_agents/links/link_rules.py --self-test
for_agents/perf/bench.py check                                 # about 30 s
for_agents/perf/bench.py kernels 15                            # or 40, about a minute or more
for_agents/perf/bench.py mc 15 -n 3
for_agents/perf/bench.py mc 40 --days 6.78 --fast-only         # 80k timesteps
for_agents/perf/profile_stages.py --mc 3
```

- The checks exit non-zero on a mismatch. No script writes to `results/`.
- `pytest` does not collect these scripts. They call private `src/` functions, so a rename breaks them with an error; fix the script or delete it.
- `perf/` needs `numba`, which is not in `requirements.txt`.
- If you change the ISL selection rule on purpose, update `update()` and `select()` in `link_oracle.py` first.
- The geometry oracle is two-body. It can check frames, sites and visibility for halo or frozen orbits, but not their dynamics.
