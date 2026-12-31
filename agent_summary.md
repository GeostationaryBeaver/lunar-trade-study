# Agent Summary: Lunar Trade Study Refactor

A hand-off note for coding agents. Read this file first, then `TODOS.md`. This file covers what the repo was, what has changed, and where things stand. `TODOS.md` covers what is still to do and why.

**Current through:** the 2026-12-30 refactor on `chore/invasive-refactor`, built on commit `1c3bfc3`. §4.7 describes the code as it is now; §3 and §4.1–4.6 are history.

---

## 1. What this repo is

- **Origin.** A fork of Clayton Lieberman's `mars-satellite-model`, an MIT SDM 2026 thesis tool. Commit `b7ac7ac` is the unmodified fork.
- **What the original did.** It evaluated Mars relay and navigation constellations with a Monte Carlo trade study covering coverage, inter-satellite links (ISL), user-to-user and user-to-DTE-satellite networking, direct-to-Earth (DTE) links, positioning (PNT), and launch cost.
- **Goal of the fork.** Turn it into a **lunar** constellation trade study for the RASC-AL competition. The study's four interests:
  1. CR3BP halo/NRHO orbits for CPNT
  2. low-maintenance frozen orbits
  3. orbits that exploit or survive the uneven lunar gravity field
  4. comms (orbiter–orbiter, orbiter–base, orbiter–rover, orbiter–Earth) and imaging performance
- **Status.** The first phase is done: a **bare-bones lunar conversion**. The pipeline runs end to end around a point-mass Moon with two-body Kepler orbits. Everything beyond that, including non-Kepler orbits, lunar frames, real lunar comms models, and cost, is still to do and is listed in `TODOS.md`.

---

## 2. How to run

- **Environment.** Use the conda env **`Astro_SP`** (Python 3.12.9, spiceypy 8.4.0, numpy 2.5.4, astropy 8.0.3). `requirements.txt` lists every third-party import, with the tested versions as comments. poliastro is no longer used.
- **Main run.** Run this **from the repo root**, because `spice/`, `results/main_runs/` and `results/isl_runs/` are relative paths. A run takes about 12–16 s with no saved ISL file, and `--quiet` no longer has any effect:
  ```
  conda run -n Astro_SP python src/main.py configurations/simple_lunar_config.yaml [--quiet]
  ```
- **Module CLIs.** `network_performance.py`, `dte_performance.py`, `pnt_performance.py` and `prox_performance.py` each have their own CLI. With `--save-csv` each writes a new timestamped CSV to `results/<x>_runs/`; those directories are gitignored.
- **SPICE kernels.** `naif0012.tls`, `pck00011.tpc` and `de440s.bsp` are in `spice/`. They are gitignored and download automatically from NAIF if missing.
- **Windows-only.** `src/run_awake.py` (it uses `ctypes.windll`) and `run_meliora_phases.bat`. The `.bat` file points to `configurations\meliora_new_phase3.yaml`, which does not exist, even at `b7ac7ac`.
- **Tests.** From the repo root: `conda run -n Astro_SP python -m pytest -q`. The suite takes seconds and works offline once the SPICE kernels are in `spice/`.
- **Only lunar config.** `configurations/simple_lunar_config.yaml` is the only config that runs on the current code. See §5.

---

## 3. How the original (Mars) repo worked

Line numbers below refer to `b7ac7ac` unless marked otherwise. This section is history: §4.7 lists what has changed.

### 3.1 Control flow (`src/main.py`)

1. **Load and set up.**
   - `main()` loads the YAML and builds `MonteCarloSettings`, `CoverageConfig` (from `sim_settings`) and `DteSettings` (from `dte_settings`).
   - It reads two thresholds: `local_throughput_threshold_mbps` and `positional_accuracy_threshold_m`.
   - If `monte_carlo.enabled: false`, it runs 1 sample with no failures. Dust stays on at a fixed percentile if `dust.enabled`.
2. **Enumerate constellations.** `constellation.load_from_yaml_auto` produces the list:
   - `Shell` holds classical elements plus Walker P/S/F. Plane k gets RAAN + 360k/P. Satellite j gets ν0 + 360j/S + 360F·k/P.
   - An optional `longitude_cluster_deg` replaces Walker phasing, but only when P = 1 and S ≥ 2.
   - YAML modes:
     - `manual`: one constellation.
     - `sweep`: list-valued fields expand into a cartesian product.
     - `variants`: named shell sets, plus an optional `spacecraft_sweep`.
   - `Constellation.identifier` builds IDs such as `S1(500km_e0.001_85deg_R0_3x5F1_SAT_1)`.
3. **Compute DTE visibility fractions once.** `compute_dte_visibility_fractions` uses only `constellations[0]` (`dte_performance.py:536` today). Power and cost then use those fractions for every constellation, so in sweeps they are approximate.
4. **Run each constellation** (`run_monte_carlo_for_constellation`):
   1. Compute a deterministic cost baseline: power, then mass, then launches.
   2. For each MC sample:
      - Draw Bernoulli failures (whole spacecraft, prox, ISL, DTE and PNT separately) and a dust bin per (user, t).
      - Apply them as `satellite_overrides`.
      - Run network (with dust), DTE and PNT.
      - If a sample throws an exception, its metrics are recorded as 0.
   3. **MC mode** reports P0/P50/P100 across samples of "% time meeting threshold" for u2u, u2d, dte and pnt (`*_pct_p0/p50/p100`), `avg_p50`, and pooled P5/P50/P95 rates. **Deterministic mode** (`monte_carlo.enabled: false`) writes only `*_mbps_p5/p50/p95` (or `pnt_m_*`) and `*_pct_threshold`. The tracked sanity-check CSV uses the deterministic format.
5. **Write output.** `IncrementalCSVWriter` appends one row per constellation to `results/main_runs/trade_study_results_<config>_<timestamp>.csv`. The columns are IDs, mass, volume and launches, then the metric columns, then `spacecraft_{1..5}_*`.

### 3.2 Modules (`src/`)

| Module | Role |
|---|---|
| `constants.py` | Body radius, sol length, rotation rate, c, k_B, h. Mars values originally. |
| `orbit_utils.py` | `create_orbit`: poliastro `Orbit.from_classical`, two-body only. |
| `coverage.py`, now `roi_coverage.py` | 4 users: a site plus 3 points at ROI km on bearings 0/120/240°. The body is a sphere with Z-axis spin, and visibility uses an elevation mask only. `simulate_visible_ephemerides_roi` returns per-(user, t) lists of visible satellites with range, elevation, azimuth and off-nadir angle. The epoch is `Time.now()`. Satellite states are cached in `$TMPDIR` as NPZ, keyed by SHA1. |
| `isl_performance.py` | Satellite-to-satellite line of sight with a spherical occulter. There are no range, pointing or terminal limits. Computes range and light-time `tau_s`. Exports NPZ primitives `feasible`/`range_km`/`tau_s` (T,S,S), and has its own `$TMPDIR` state cache. |
| `network_performance.py` | Each timestep, builds an ISL graph with `throughput.estimate_data_rate` capacities and adds prox capacities with dust loss. Dust bin 0 (≈ 0.001 dB) is applied even with dust disabled (`:576`). Runs widest-path (max-min) Dijkstra for user→DTE-capable satellite (u2d) and user→user over 12 ordered pairs (u2u). Persistent ISL cache: `results/isl_runs/isl_primitives__<geometry-only id>__<dur><unit>_<step>s.npz`. |
| `dte_performance.py` | SPICE Earth vector, J2000 with LT+S correction, from the body centre. Runs on its **own** time grid (`dte_settings`). Uses a spherical line-of-sight test. Rate selection is `best_link`, `sum` or `per_sat`. Propagates again with no cache. |
| `pnt_performance.py` | Static weighted least squares in ENU: no clock state, a DEM vertical prior, and the worst-case σ over visible satellites. Fewer than 2 satellites gives 1e6 m. Outputs σ_2D. |
| `throughput.py` | Link budgets. RF uses free-space path loss and an Eb/N0 margin; optical uses photons per bit. Also holds the Mars dust loss models. |
| `power.py` | Payload power gives peak power through bus fractions. Average power uses duty factors: ISL 1.0, prox = visible fraction, DTE = Earth-visible fraction. This is the only reader of `crosslink_terminals`. |
| `cost.py` | Dry mass = 128 + 547 × peak kW, the Mars-orbiter regression. Then the rocket equation: 150 m/s plus 1000 m/s orbit insertion. Volume comes from a regression. Launches = max(wet/16,800 kg, volume/120 m³), from Falcon Heavy to Mars-transfer limits. The count is fractional. |
| `monte_carlo.py` | Failure sampling, and dust sampled from `MARS_DUST_BINS` (MSL τ bins) with `storm_multiplier`. |
| `presets.py` | `LinkParams` presets: `PROXIMITY_PRESETS`, `CROSSLINK_PRESETS`, `DTE_PRESETS`, PNT presets, `BUS_SPECS`, `MARS_DUST_BINS` and the mass regression. |
| `widest_path_dte.py` | A standalone Mars→Earth relay study via Sun–Mars and Sun–Earth L4/L5 points. Not imported by `main.py`. |
| `migrate_isl_cache.py`, `prox_performance.py`, `run_awake.py` | Utilities and a standalone CLI. |

### 3.3 YAML schema (top level)

- **`mode`:** one of manual, sweep or variants.
- **`sim_settings`:** `emin_deg`, the duration key (see §4.3), `step_s`, `site_lat_deg`, `site_lon_deg_e`, `ROI`, `prox_losses`, `isl_losses`, and the two thresholds.
- **`dte_settings`:** `epoch`, the duration and step keys, `emin_deg`, `selection_rule`, `dte_throughput_threshold_mbps`, `losses`.
- **`monte_carlo`:** `enabled`, `n_samples`, `random_seed`, five `prob_*_failure` keys, and an optional nested `dust: {enabled, storm_multiplier, percentile}`.
- **`spacecraft`:** a list of `{id, bus?, proximity_comms, crosslink_comms, crosslink_terminals, dte_comms, pnt_payload}`. The comms and payload fields are preset names.
- **Shells:** `shells` for manual and sweep, or `variants` plus an optional `spacecraft_sweep`.
- **Strict loaders.** `CoverageConfig.from_yaml` and `DteSettings` raise on missing keys.

### 3.4 `plot/` and other items

- **`plot/`.** Pandas, plotly and matplotlib post-processors that take `results/main_runs` CSVs: tradespace and Pareto plots, archetype classification keyed on 17,031 km "areostationary", and ID-string regex parsers.
  - `plot/merger.py` writes a hard-coded `results/main_runs/run1_mc.csv`.
- **`.cache/coverage_states/7f34bee….npz` and `.json`.** Committed, but **no code references them**, and what produced them is unknown. TODOS §3 item 11 says to purge them.
- **Runtime.** About 4.4e-4 s per (constellation × sample × timestep × satellite). The DTE propagation is uncached and repeats every MC sample; see TODOS "Runtime".

---

## 4. What has been done on the fork (`b7ac7ac..ba45d41`)

### 4.1 Commit log, oldest first

| Commit | Change |
|---|---|
| `f5f99f3` | README edits; added `prelim_recs.md` |
| `bbac7c7` | Deleted 227 files: Mars results (`results/main_runs/*.csv`, relay subsets, convergence/MC CSVs), `for_teammate_tradespace/`, about 150 generated plot images and HTML files under `plot/`, and, by mistake, `prelim_recs.md` |
| `a7a6228` | Moved all original configs to `configurations/meliora-reference/` (pure renames) |
| `e8f56cb` | Restored `prelim_recs.md` after it was deleted by mistake |
| `ddd422f` | `.gitignore`: added `*.DS_Store` |
| `184ae56` | Added `configurations/simple_lunar_config.yaml` |
| `b6ddf61` | Renamed `src/coverage.py` to `src/roi_coverage.py` and updated imports, because a module named `coverage` shadowed the package numba probes for |
| `61ce64f` | Versioned the coverage and ISL cache dirs and keys for the lunar two-body model |
| `b741459` | Added the `ka_lunar_dte` DTE preset |
| `6a33a59` | Moon as the central body; lunar days as the time unit (details in §4.2 and §4.3) |
| `9f32032` | Tuned `simple_lunar_config.yaml` for the validation run |
| `5132ff1` | Replaced the upstream `.gitignore` run-output block (later commits re-added some entries); tracked `results/basic_conversion.png` (the validation table) |
| `ce79d88` | README lunar-refactor notes; status update in prelim_recs |
| `1b188c4` | Removed a summary table from prelim_recs |
| `07d1252` | Rewrote `requirements.txt` and added README "Key Packages" |
| `999cdc2` | `run_awake.py` docstring: Windows-only note and a TODO |
| `d84511e` | `.gitignore` additions; trimmed prelim_recs |
| `a9f109d` | Tracked the sanity-check CSV `results/main_runs/trade_study_results_simple_lunar_config_20261229_013430.csv` |
| `674b1b7` | `.gitignore`: added `results/isl_runs` |
| `2921c27` | Reverted the ISL NPZ dir to `results/isl_runs` (an earlier commit had made it `results/isl_runs_moon_2body_v2`) |
| `44ad17b` | Renamed `prelim_recs.md` to **`TODOS.md`**; cleaned up and checked off finished items |
| `ba45d41` | Removed the `.code-workspace` file |

### 4.2 Code changes in `src/`

- **`constants.py`.** `MARS_*` was replaced by three constants:
  - `MOON_RADIUS_KM = 1737.4`, which matches poliastro `Moon.R` and SPICE `bodvrd`.
  - `LUNAR_DAY_SECONDS = 2_360_591.5`, one sidereal day of 27.321661 d.
  - `MOON_ROT_RATE_RAD_S = 2π / LUNAR_DAY_SECONDS`.

  The hard-coded sol literals in `dte_performance.py` and `main.py` now use `LUNAR_DAY_SECONDS`.
- **`orbit_utils.py`.** `poliastro.bodies.Mars` became `Moon`.
- **`dte_performance.py`.**
  - `bodvrd("MOON", "RADII", 3)`.
  - The `spkezr("EARTH", …, "J2000", "LT+S", "MOON")` observer was `MARS BARYCENTER`.
  - Function renames: `_moon_mean_radius_km`, `_earth_direction_and_range_from_moon`, and the `body_R_km` argument.
  - The kernels are unchanged.
- **`roi_coverage.py` / `isl_performance.py`.**
  - Moon constants throughout.
  - Cache dirs: `$TMPDIR/moon_2body_ephem_cache_roi_v2` and `moon_2body_isl_ephem_cache_v2`.
  - Key versions: `ephem-roi-moon-2body-v2` and `isl-moon-2body-v2`.
  - Function rename: `_segment_clear_of_moon`.
- **`network_performance.py`.** The ISL NPZ suffix changed from `…sol_…` to `…ld_…` (`:139`).
- **`pnt_performance.py`.** Function rename: `_build_H_R_moon`. `widest_path_dte.py` (imports, docstring, `:398`) and `plot/plot_lagrange_geometry.py` (import and the `:60` call site) were updated only to follow the renames; they are still Mars logic.
- **`presets.py:251` `ka_lunar_dte`.**
  - Settings: 26 GHz, 5 W, a 0.5 m spacecraft dish and an 18 m ground dish, 100 K, Eb/N0 3 dB.
  - It gives about 455 Mbps at 406,000 km. The inherited presets give Tbps at lunar range because they were sized for Mars.
  - There is still no rate cap.

### 4.3 YAML time keys

- `duration_sols` / `steps_sols` became **`duration_lunar_days` / `steps_lunar_days`**, measured in lunar sidereal days.
- There is **no alias**, and the loaders are strict.
- `sim_settings.step_s` is still in seconds.

### 4.4 Configs

- **`configurations/simple_lunar_config.yaml`.** The validation config:
  - `mode: manual`, with Monte Carlo and dust off.
  - Site at −85° latitude, 0°E, ROI 500 km, emin 15°, 1 lunar day at 200 s.
  - DTE: epoch 2024-01-01, 1 lunar day at 0.0005-lunar-day steps (about 1,180 s), `best_link`.
  - Spacecraft `SAT_1`: bus `XL` (lowercased by the loader), prox `ka_band`, crosslink `optical` × 1, DTE `ka_lunar_dte`, PNT `gnss_10m`.
  - One shell: 500 km, e 0.001, i 85°, Walker 3×5 F=1, 15 satellites.
- **`configurations/meliora-reference/`.** The original 116 Mars configs, left **deliberately unmodified** at the user's request. They use the old sols keys, so they **will not load** on the current code.

### 4.5 Validation and sanity check

- **`results/basic_conversion.png`.** The bare-bones validation table: 15 pass, 3 check, 1 fail. The fail is PNT under 10 m, which is a config limit, not a bug.
- **Tracked sanity-check CSV:**

  | Metric | Value |
  |---|---|
  | Launches | 0.41 |
  | DTE | P50 503.5 Mbps, 100 % above threshold |
  | u2u | P50 about 38 Gbps, 89.7 % above threshold |
  | u2d | P50 about 55 Gbps, 94.8 % above threshold |
  | PNT | P50 56.9 m, 0 % ≤ 10 m |

  The very high u2u and u2d rates are expected. The inherited prox and ISL presets have no rate cap (TODOS §4 item 5).

### 4.6 Repo hygiene

- **`.gitignore` run outputs:** `results/{bare-bones-lunar,dte_runs,network_runs,pnt_runs,isl_runs,prox_runs}` and `plot/images/`. Upstream also ignored `power_runs`, `cost_runs`, `monte_carlo_runs` and `old_main_runs`; they are no longer ignored, but no code writes to them.
  - `results/isl_runs/` is a regenerable cache. Locally it holds stale `*sol_*` NPZs next to the `*ld_*` ones.
  - `.cache/` is **not** ignored.
- **Removed:** `for_teammate_tradespace/`, all Mars result CSVs, generated plot outputs, and the workspace file.
- **README.** New "Revisions from forked Repo" and "Key Packages" sections at the top. The old Mars README follows below a "PREVIOUS README" header, kept as reference; its run examples now use `configurations/simple_lunar_config.yaml`.

---

### 4.7 Refactor of 2026-12-30: the code as it is now

| Module | Now |
|---|---|
| `ephemeris.py` (new) | The only source of satellite states: `get_states(sats, times_et, epoch_et)` returns (T, N, 3) position and velocity, Moon-centred J2000, km and km/s. Vectorized two-body Kepler; SPK reading will go here. Also holds the SPICE loader, the time grid, the `IAU_MOON` rotation and `GEOMETRY_VERSION`. |
| `roi_coverage.py` | Sites fixed in `IAU_MOON`. `CoverageConfig` carries the epoch and the shared time grid. |
| `isl_performance.py`, `network_performance.py` | ISL files are named by a hash of their inputs. Links use the receiver's hardware, are capped by `max_rate_bps`, and are limited to `crosslink_terminals` per satellite, chosen by `_select_isl_links` (connect-first with repair; see `TODOS.md`). A satellite is an Earth relay only while its DTE payload works and it can see Earth. |
| `dte_performance.py` | Per-satellite Earth range, direction and occultation. `earth_visibility_mask` returns (T, N) in the order of `sats`. DTE duty factors are computed per constellation. |
| `pnt_performance.py` | East/north/up per user and timestep. Singular geometry reports no fix, and sigma is capped at 1e6 m. |
| `main.py` | A network, DTE, PNT or cost error stops the run and keeps finished rows, instead of scoring 0%. |
| Removed | `orbit_utils.py`, `migrate_isl_cache.py`, `plot/dust_comparison.py`, the dust model, both `$TMPDIR` caches, `MOON_ROT_RATE_RAD_S` |

**Config changes**
- `sim_settings.epoch` (UTC) is required. `dte_settings` no longer takes an epoch, duration or step; leftovers raise an error.
- Inclination and RAAN are measured in the Moon's axes (`IAU_MOON`) at the epoch, not Earth's equator.
- `crosslink_terminals` now affects routing as well as power. It is 3 in the lunar config; leaving it out means 1.
- Enabling `dust` raises an error.

**Baseline for `simple_lunar_config.yaml`**

| Metric | Before | Now | Main cause |
|---|---|---|---|
| u2u P50 / % ≥ 10 Mbps | 37.8 Gbps / 89.7 % | 1 Gbps / 89.6 % | placeholder proximity cap |
| u2d P50 / % ≥ 10 Mbps | 55.2 Gbps / 94.8 % | 1 Gbps / 94.8 % | placeholder proximity cap |
| DTE P50 | 503.5 Mbps | 508.6 Mbps | per-satellite range |
| PNT P50 | 56.9 m | 51.1 m | per-user, per-step axes |
| Wet mass / launches | 4,365 kg / 0.41 | 4,711 kg / 0.43 | 3 ISL terminals instead of 1 |

The tracked sanity-check CSV (§4.5) predates this refactor and shows the "Before" values.

**Verification.** Two independent verifiers recomputed the results with separate code and found no wrong numbers. This covered orbit states, sites, DTE, PNT, link budgets, routing, link selection, Monte Carlo, and sweep and variants modes. It did not cover the cost and power formulas, `plot/`, Windows, or whether two-body orbits are good enough.

---

## 5. Current state and known loose ends

Open bugs, limitations and next steps are in `TODOS.md`: "Next up", "Known limitations that remain", then §4. Only small leftovers are listed here.

- **README.** The section under "PREVIOUS README" is historical; leave it alone.
- **Mars content still in the code:**
  - `widest_path_dte.py` and `plot/plot_lagrange_geometry.py`: Mars logic, to be retired. `widest_path_dte.py` passes the Moon's radius to Mars occultation checks, so its occultation results are wrong.
  - `presets.py`: the dry-mass regression, and a 5 dB "atmospheric" term in the `optical` proximity preset.
  - `cost.py`: orbit insertion and Mars-transfer launch limits.
- **Areostationary assumptions (17,031 km),** which `grep mars` misses: `plot/classify_archetypes.py`, `dte_trades.py`, `comms_trades.py`, `csv_to_variants.py`, `compare_deterministic_mc.py`.

---

## 6. How to use `TODOS.md`

| Section | Contents |
|---|---|
| Top | Clean-up items, the ISL link-selection rule, "Scrapped TODOs" (what not to work on), "Next up" (speed, sweep fixes, config checks) and "Known limitations" |
| §1 | Bottom line. Most important: everything is two-body; the downstream code consumes state vectors, so build the propagation seam (§4 item 7) |
| §2 | Module inventory and lunar reusability |
| §3 | Latent defects to fix before trusting results. Item 4 is resolved (struck through); numbers are kept so cross-references stay valid |
| §4 | 14 ranked work items, Tier 1 (mechanical) to Tier 4 (research). Most have **Change** and **Unknowns** bullets; the interest letters (H/F/G/C/I) are in each heading |
| §5 | Spec for an offline ephemeris-generation submodule (SPK + manifest) |
| §6 | Dependency map, including the §5 submodule, and a suggested sequence. Week 1: items 1–4 plus the §3 fixes. Week 2: 7, then 5 and 8. Weeks 3+, in parallel: 10a → 10a-H → 10b; 11a; 6 + 12; 9. Later: 11b, 13, 14(a–c); pull 13 forward if imaging is judged |
| §7 | Open decisions, mostly the user's to make |
| §8 | Reference values (verify before citing) |

**Suggested next step:** the speed work and sweep fixes under "Next up", then SPK reading in `ephemeris.get_states` (§4 item 7).

---

## 7. Working conventions with this user

- **No commits** unless explicitly asked. The user reviews diffs and commits themselves. When asked to prepare a commit, show the prospective commit first.
- **Leave `configurations/meliora-reference/` untouched.**
- `src/` may be edited for the refactor (approved 2026-12-29). Leave changes uncommitted for review.
- Leave the README section under "PREVIOUS README" unedited; record changes in "Revisions from forked Repo".
- When a question says "Don't write anything", answer only.
- Write only in the files the user names. Report suggested edits to other files rather than making them.
- For precise partial commits, the user prefers hunk-level staging. Interactive `git add -p` is unavailable to agents.
- Use the `Astro_SP` conda env. Prefer conda over pip and check before installing anything.
