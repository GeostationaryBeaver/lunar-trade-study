# Choosing crosslinks: what was compared

The rule in use is in [`docs/decisions.md`](../../docs/decisions.md#choosing-crosslinks). Most of these numbers came from `link_rules.py` in December 2026, before the baseline's users moved to within 50 km of the site.

**The three schemes considered.** All of them connect the network first:

| Scheme | Idea | Name in `link_rules.py` |
|---|---|---|
| **A, in use** | Keep until break; choose the longest-lasting links first | `current` |
| B | Keep until break; choose the fastest links first | `hold_fastest` |
| C | Choose at every step, but replace a held link only with one at least twice as fast | `twice_as_fast` |
| Old rule | Choose at every step, fastest first | `connect_first` |

**Why A:** it changes links least, and it doesn't need regular orbital planes, so it suits mixed fleets. All three connected the network as well as the old rule at 3 terminals.

**New links per satellite per hour,** counted at both ends, without failures:

| Case | Old rule | A | B | C |
|---|---|---|---|---|
| Baseline, 3 terminals | 11.0 | 2.1 | 3.7 | 3.7 |
| Baseline, 2 terminals | 12.9 | 1.2 | 1.8 | 2.4 |
| Mixed two-body fleet, from the research run | 7.6 | 1.0 | 1.4 | 4.7 (Ka-band run) |

**Share of timesteps in which the network splits,** for the baseline with 200 failure draws, every 100th step:

| Rule | 3 terminals | 2 terminals | Mix of 1, 2 and 3 |
|---|---|---|---|
| Strongest-first | 8.13% | 99.63% | 83.79% |
| In-plane first (only roughly +Grid) | 0.39% | 97.48% | 73.83% |
| Old rule | 0% | 0.10% | 22.43% |
| **A, in use** | **0%** | **0%** | **20.13%** |
| B and C | 0% | 0.03% | 20.39% |
| Cannot be connected by any rule | 0% | 0% | 17.21% |

- **Scores don't change yet.** Repointing is still instant and free, and the 1 Gbps proximity cap hides speed differences at 3 terminals. A setup delay is the natural next step ([LINK-01](../../docs/tasks/comms.md#link-01-crosslink-selection-next-steps)).
- **Trade-off of A with scarce terminals:** it gives slightly less user-to-user availability than B or C: 84.9% against 85.5% with 1 terminal each and no failures, and 85.55% against 85.63% with a random mix of 1 to 3 and 200 failure draws. With 2 or 3 each, all are equal. Those were measured with users 500 km from the site. At 50 km, A, B and C tie in every case.
- **No scheme guarantees connectivity.** A swap can also separate two satellites that were joined, if that leaves fewer groups overall.
- **Limits:** the baseline is one 3×5 constellation. Rules that hold links are only approximate when sampled every 100th step. The mixed-terminal column depends on the random mix. Nothing here was tested on halos.
- **Standing:** this is a modelling stand-in, not standard practice. A fixed +Grid is the usual research baseline. Starlink's real method was not found.
- **Sources.** No paper tests exactly A.
  - [2503.18340](https://arxiv.org/abs/2503.18340): planned link schedules for cislunar networks.
  - [2501.13280](https://arxiv.org/abs/2501.13280): trades capacity and latency against link changes.
  - [2604.15528](https://arxiv.org/abs/2604.15528): mainly about the number of hops, but compares links that stay feasible for longer.
  - [2511.16063](https://arxiv.org/abs/2511.16063): acquisition delays, modelled at 30–60 s in low Earth orbit.
