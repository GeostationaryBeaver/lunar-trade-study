# Bugs

Back to the [task index](../../TODOS.md), which explains the format.

**New here? Start with these.** None of them changes the baseline results. Most were reproduced in January 2027. [BUG-06](#bug-06-some-csvs-dont-flag-low-orbits), [BUG-08](#bug-08-crosslink-types-that-cant-link-to-each-other-are-slow), [BUG-14](#bug-14-the-uhf_electra-antenna-size-and-its-old-label-disagree) and the failure draws in [BUG-10](#bug-10-order-changes-a-designs-label-and-failure-draws) were confirmed only by reading the code.

**Before running sweeps,** look at [BUG-10](#bug-10-order-changes-a-designs-label-and-failure-draws) to [BUG-13](#bug-13-designs-from-one-variants-orbit-sweep-share-a-config_name), [BUG-15](#bug-15-one-rejected-orbit-stops-a-whole-sweep) and [TOOL-02](tooling_and_plots.md#tool-02-refactor-plot).

- **Misleading results without an error:** [BUG-01](#bug-01-identical-designs-can-count-as-different), [BUG-02](#bug-02-two-designs-in-one-variant-can-share-a-config_name), [BUG-14](#bug-14-the-uhf_electra-antenna-size-and-its-old-label-disagree)
- **Slow, but correct:** [BUG-08](#bug-08-crosslink-types-that-cant-link-to-each-other-are-slow), [BUG-09](#bug-09-one-crosslink-terminal-per-satellite-is-slow)

Bugs in `plot/` belong to [TOOL-02](tooling_and_plots.md#tool-02-refactor-plot).

## Ready to start

### BUG-01: Identical designs can count as different

**Depends on:** Nothing

**Why:** A sweep can run the same design twice under different `constellation_id`s. Scores are not affected.

**Where:** `Constellation.contents` and `_check_repeat` in `src/constellation.py`

**Steps:**

Not written down. The causes:
- the same satellites listed in another order
- circular orbits that split the same position differently between `argp_deg`, RAAN and phase
- `XL` against `xl`, `bus: auto` against the bus it picks, and a blank `crosslink_comms` against `none`

**Done when:** Not defined yet.

**Open questions:** None recorded.

**Related:** [BUG-10](#bug-10-order-changes-a-designs-label-and-failure-draws)

### BUG-02: Two designs in one variant can share a `config_name`

**Depends on:** Nothing

**Why:** It happens if spacecraft ids contain underscores, e.g. `A_B` with `C`, and `A` with `B_C`. Their `constellation_id`s differ.

**Where:** `_variant_designs` in `src/constellation.py`

**Steps:**

The fix is not written down. To reproduce: in one variant, let one shell sweep spacecraft `[A_B, A]` and another sweep `[C, B_C]`, and give each spacecraft a different PNT payload. Two designs get the same name.

**Done when:** Not defined yet.

**Open questions:** None recorded.

**Related:** [BUG-13](#bug-13-designs-from-one-variants-orbit-sweep-share-a-config_name)

### BUG-03: Some malformed configs give a raw Python error

**Depends on:** Nothing

**Why:** `main.py` reads some settings before the checks in `constellation.py` run.

| Mistake | Error | Raised in |
|---|---|---|
| `prob_isl_failure` missing | `KeyError` | `monte_carlo.py` |
| `step_s: [200]` | `TypeError` | `roi_coverage.py` |
| An orbit name given as a list inside a list | `TypeError` | `constellation.py` |
| A huge `step_s` or duration | `OverflowError` | `roi_coverage.py` or `ephemeris.py` |
| A huge whole number for `sma_km` | `OverflowError` | `orbits.py` |

**Where:** The files in the table, and the load order in `main()` in `src/main.py`

**Steps:**

Not written down.

**Done when:** Not defined yet.

**Open questions:** None recorded.

### BUG-04: Extreme eccentricity can stop a run

**Depends on:** Nothing

**Why:** At e = 0.999999, Kepler's equation may not converge. Tests up to e = 0.9999 had no failures.

**Where:** `_solve_kepler` in `src/ephemeris.py`

**Steps:**

Not written down.

**Done when:** Not defined yet.

**Open questions:** None recorded.

### BUG-05: Confusing message at the lowest-altitude limit

**Depends on:** Nothing

**Why:** At 11.999999 km the orbit is rejected, but the message shows "12.0 km". Altitude is rounded to 1 mm on purpose, so 11.9999999 km is accepted.

**Where:** `src/orbits.py`

**Steps:**

Not written down.

**Done when:** Not defined yet.

**Open questions:** None recorded.

### BUG-06: Some CSVs don't flag low orbits

**Depends on:** Nothing

**Why:** Only the `main.py` and `prox_performance.py` CSVs flag a low periapsis. The network, DTE and PNT CSVs don't. All of them print the warning.

**Where:** The CSV writers in `network_performance.py`, `dte_performance.py` and `pnt_performance.py`

**Steps:**

Not written down.

**Done when:** Not defined yet.

**Open questions:** None recorded.

### BUG-07: `main.py`'s runtime estimate is far too high

**Depends on:** Nothing

**Why:** It says 1.3 minutes for a 12 s run.

**Where:** `_estimate_runtime` in `src/main.py`

**Steps:**

Not written down. The estimate uses an old calibration.

**Done when:** Not defined yet.

**Open questions:** None recorded.

### BUG-08: Crosslink types that can't link to each other are slow

**Depends on:** Nothing

**Why:** They never form one network, so links are chosen again at every step. Results are correct.

**Where:** `_update_isl_links` in `src/network_performance.py`

**Steps:**

Not written down.

**Done when:** Not defined yet.

**Open questions:** None recorded.

**Related:** [LINK-01](comms.md#link-01-crosslink-selection-next-steps), [SPEED-01](performance.md#speed-01-faster-runs-arrays-geometry-reuse-then-numba)

### BUG-09: One crosslink terminal per satellite is slow

**Depends on:** Nothing

**Why:** Link selection is slow at 40 or more satellites: roughly 10 to 25 ms per time step at 40, or 2 to 5 minutes per lunar day at 200 s steps. With 2 or 3 terminals it takes 0.1 to 0.3 ms. Results are correct.

**Where:** `_select_isl_links` in `src/network_performance.py`

**Steps:**

Not written down. Compile the repair step only if such designs are swept.

**Done when:** Not defined yet.

**Open questions:** None recorded.

**Related:** [LINK-01](comms.md#link-01-crosslink-selection-next-steps), [SPEED-01](performance.md#speed-01-faster-runs-arrays-geometry-reuse-then-numba)

### BUG-10: Order changes a design's label and failure draws

**Depends on:** Nothing

**Why:** Reordering shells or satellites changes the label and the Monte Carlo failure draws, so the same design can score slightly differently.

**Where:** `src/constellation.py`, `src/monte_carlo.py`

**Steps:**

Not written down.

**Done when:** Not defined yet.

**Open questions:** None recorded.

**Related:** [BUG-01](#bug-01-identical-designs-can-count-as-different)

### BUG-11: The same-place check covers only the start

**Depends on:** Nothing

**Why:** Two satellites that start in the same place are rejected, but satellites whose orbits cross later are not checked.

**Where:** `src/constellation.py`

**Steps:**

Not written down.

**Done when:** Not defined yet.

**Open questions:** None recorded.

### BUG-12: `fill` inside `planes` can't be swept

**Depends on:** Nothing

**Why:** No value inside `planes` is expanded, including `fill`.

**Where:** `src/constellation.py`

**Steps:**

Not written down. Until then, use one config per count, or `variants`.

**Done when:** Not defined yet.

**Open questions:** None recorded.

### BUG-13: Designs from one variant's orbit sweep share a `config_name`

**Depends on:** Nothing

**Why:** In variants mode they can only be told apart by `constellation_id` or the shell columns.

**Where:** `_variant_designs` in `src/constellation.py`

**Steps:**

Not written down.

**Done when:** Not defined yet.

**Open questions:** None recorded.

**Related:** [BUG-02](#bug-02-two-designs-in-one-variant-can-share-a-config_name)

## Needs a decision

### BUG-14: The `uhf_electra` antenna size and its old label disagree

**Depends on:** Nothing

**Why:** The size, 0.045 m², gives about 0 dBi, but the label used to say 10 dBi. If 10 dBi was meant, its rates are 10 times too low. The baseline doesn't use this radio.

**Where:** `PROXIMITY_PRESETS` in `src/presets.py`

**Steps:**

Choose the intended gain, then correct the size if needed.

**Done when:** Not defined yet.

**Open questions:**

- Was 0 dBi or 10 dBi intended?

**Related:** [LINK-05](comms.md#link-05-lunar-radios-and-a-realistic-link-budget)

### BUG-15: One rejected orbit stops a whole sweep

**Depends on:** Nothing

**Why:** The sweep stops before anything runs.

**Where:** `src/constellation.py`

**Steps:**

Decide first. The fix is not written down.

**Done when:** Not defined yet.

**Open questions:**

- Should a sweep skip a rejected orbit instead of stopping?

## Blocked

None.

## Deferred

None.
