# Agent Summary: Lunar Trade Study

The entry point for coding agents. The code described here is `chore/invasive-refactor` at commit `f2c6802` (2027-01-01). If `git log f2c6802..HEAD -- src` shows newer commits, check them first.

## Start here

**Purpose.** This repo scores lunar satellite constellations for the RASC-AL competition. A YAML config describes one or more constellations, on any mix of orbits. `src/main.py` computes user-to-user and user-to-relay throughput, direct-to-Earth (DTE) links, positioning (PNT), mass and launches, and writes one CSV row per constellation. Orbits are two-body Kepler for now.

**Run and test,** from the repo root, in the conda env `Astro_SP`:

```
conda run -n Astro_SP python -m pytest -q                                              # 572 tests, about 30 s
conda run -n Astro_SP python src/main.py configurations/simple_lunar_config.yaml       # about 12 s, prints at the end
```

**Reading order**
1. This file: §4 for the code, §7 for how the user works.
2. [`TODOS.md`](TODOS.md), from the top through "Known limitations that remain": what to do next, and what not to.
3. [`for_agents/DECISIONS.md`](for_agents/DECISIONS.md), before changing any modelling choice. It starts with what is still open.
4. [`for_agents/README.md`](for_agents/README.md), before changing geometry, links or speed-critical code. It lists the checks and the timings.
5. The code: `src/main.py`, then `src/ephemeris.py`, then the module you need (§4.2).

**Working rules**
- Don't commit, stage or push unless asked. Leave changes for the user to review.
- Don't implement anything listed as open in `DECISIONS.md` until the user decides it.
- Run the tests after every change to `src/`. Also run the matching check:

  | Changed | Run, with `conda run -n Astro_SP python` |
  |---|---|
  | Propagation, frames, visibility or PNT | `for_agents/geometry/check_geometry.py --random 40` |
  | Link budgets, ISL selection or routing | `for_agents/links/link_oracle.py` |
  | The ISL selection rule itself | `for_agents/links/link_rules.py --terminals 3 2` as well |
  | Speed-critical code | `for_agents/perf/bench.py check` |

- Bump `GEOMETRY_VERSION` in `ephemeris.py` if the same inputs would now give different geometry. Otherwise old ISL files are reused.
- Don't touch `configurations/meliora-reference/`.

---

## 1. What this repo is

- **Origin.** A fork of Clayton Lieberman's `mars-satellite-model`, an MIT SDM 2026 thesis tool. Commit `b7ac7ac` is the unmodified fork.
- **The study's four interests:**
  1. CR3BP halo/NRHO orbits for communications, positioning, navigation and timing (CPNT)
  2. low-maintenance frozen orbits
  3. orbits that exploit or survive the uneven lunar gravity field
  4. comms (orbiter–orbiter, orbiter–base, orbiter–rover, orbiter–Earth) and imaging performance
- **Status.** The pipeline runs end to end for any mix of two-body orbits, with lunar frames, one shared time grid, limited ISLs and placeholder rate caps. New orbit types can be plugged in (§4.3), but Kepler is the only one built. Not built: multi-body and lunar-gravity dynamics, sourced comms hardware, a full lunar cost model and imaging.

---

## 2. Running it

- **Environment.** Python 3.12.9. `requirements.txt` lists the third-party imports, with tested versions as comments. `for_agents/perf/` also needs `numba`, which is in `Astro_SP` but not in that file. poliastro is still installed there, but nothing imports it.
- **`conda run` holds output until the command ends.** Add `--no-capture-output` to see progress. It also ignores a script piped to stdin, so put test code in a file.
- **Run from the repo root.** `spice/` and `results/` are relative paths.
- **Runtime estimate.** `main.py` prints one from an old calibration. It said 1.3 minutes for the 12 s baseline run.
- **Module CLIs.** `network_performance.py`, `dte_performance.py`, `pnt_performance.py` and `prox_performance.py` take a config and an optional `--save-csv`, which writes to `results/<network|dte|pnt|prox>_runs/`. `power.py` and `cost.py` take a config and only print.
- **Outputs.** `main.py` adds a CSV to `results/main_runs/`. That folder is gitignored. `results/isl_runs/` is a gitignored cache and safe to regenerate.
- **SPICE kernels.** `naif0012.tls`, `pck00011.tpc` and `de440s.bsp` live in `spice/`, gitignored. Missing ones download from NAIF.
- **Windows only.** `src/run_awake.py` and `run_meliora_phases.bat`. The `.bat` names a config that moved to `meliora-reference/` and no longer loads. Both are to be updated for the lunar study once the project is mature, like `plot/`; see `TODOS.md`, "Keep-awake launcher".

---

## 3. Repo layout

| Path | Contents |
|---|---|
| `src/` | The model (§4.2) |
| `tests/` | pytest suite (§4.5) |
| `for_agents/` | Settled decisions, independent checks and benchmarks |
| `configurations/simple_lunar_config.yaml` | The baseline, and the only config in `configurations/` that runs |
| `requirements/lunar.yaml` | What every design is scored against. Explains its own fields |
| `configurations/meliora-reference/` | 116 original Mars configs. They use old time keys and will not load |
| `plot/` | CSV plotting scripts from the Mars study. **Many misread current results without an error** (§5) |
| `results/` | Run outputs, created as needed. Nothing in it is tracked |

---

## 4. The code as it is now

### 4.1 Control flow in `main.py`

1. Load the config: `MonteCarloSettings`, `CoverageConfig`, `DteSettings`, then `constellation.load_from_yaml_auto`, which checks the config, builds every design and prints a banner for low orbits.
2. For each constellation, compute how often each satellite sees Earth, then power, mass and launches. These don't depend on failures.
3. For each Monte Carlo sample, draw failures and pass them on as `satellite_overrides` in a copy of the config. Then run network, DTE and PNT. Geometry is recomputed every sample, except the ISL line-of-sight file. ISLs are held from one timestep to the next, so the steps must run in order.
4. Append one CSV row. An evaluation error stops the run and keeps the finished rows.

With `monte_carlo.enabled: false`, it runs one sample without failures.

### 4.2 Modules in `src/`

| Module | Role |
|---|---|
| `ephemeris.py` | The only source of satellite states. `STATE_SOURCES` holds one function per orbit type. `get_states(sats, times_et, epoch_et)` returns position and velocity, each (T, N, 3), Moon-centred J2000, in km and km/s. Also the SPICE loader, `time_grid`, the `IAU_MOON` rotation, the Moon's GM and `GEOMETRY_VERSION` |
| `constants.py` | Moon radius, lunar day, physical constants |
| `orbits.py` | `Orbit`, `KeplerOrbit`, `ORBIT_TYPES`, phase conversions and the periapsis limits. The only place that interprets an orbit's config |
| `requirements.py` | Loads and checks the requirements file, and scores designs against it. `METRICS` lists what can be required and which result holds it |
| `yaml_loader.py` | Reads YAML, and rejects repeated keys |
| `fill.py` | Places satellites: `even_phases` and `FILL_METHODS` within one plane, `walker_layout` across planes |
| `constellation.py` | `Plane`, `Shell`, `Spacecraft`, `Constellation`, the config checks, modes, `constellation_id` and preset lookup |
| `roi_coverage.py` | `CoverageConfig`. Four users: the site, plus three points at the ROI radius. `simulate_visible_ephemerides_roi` returns a list of dicts per user and timestep |
| `isl_performance.py` | Satellite-to-satellite line of sight past a spherical Moon, with range and light time |
| `network_performance.py` | The ISL cache, ISL selection (`_update_isl_links`, which calls `_select_isl_links`) and widest-path routing |
| `dte_performance.py` | Earth range, Earth visibility (`earth_visibility_mask`) and DTE rates |
| `pnt_performance.py` | Horizontal position error from weighted least squares, with a terrain height prior and no clock state |
| `throughput.py` | RF and optical link budgets. `combine_link_params` merges the two ends of an ISL |
| `presets.py` | Link, PNT and bus presets, the recipe for adding an ISL type (`CROSSLINK_PRESETS`), rate caps and the dry-mass regression. Earth terminals are sized for the Moon's distance; surface links are not yet |
| `power.py`, `cost.py` | Payload power, then mass, volume and a fractional launch count. Every satellite carries 150 m/s; lunar orbit insertion is not modelled. The launch mass limit and most of the dry-mass fit are still from Mars, and the launch volume limit has no source |
| `monte_carlo.py` | Failure draws per satellite and per payload |
| `prox_performance.py` | Standalone user-to-satellite rates; `main.py` does not use it |
| `widest_path_dte.py` | Standalone; `main.py` does not use it. Each satellite's best rate to Earth, directly or through at most 6 relays (`--max-relays`). Uses the main model's links, plus a Sun rule for optical hops. Redraws failures at every time step, unlike `main.py`. Old Sun–Mars functions are commented out at the end |

### 4.3 Config schema

The top of `src/constellation.py` describes the format, and `simple_lunar_config.yaml` is the commented example. This one sweeps two inclinations and two relay counts, so it gives four designs. To run it, copy the baseline config and replace its `mode`, `orbits` and `shells`:

```yaml
mode: sweep
orbits:
  polar: {sma_km: 2237.4, ecc: 0, inc_deg: [85, 90]}
  south_ellipse: {sma_km: 6540, ecc: 0.6, inc_deg: 56.2, raan_deg: 30, argp_deg: 90}
shells:
  - {name: LOW, orbit: polar, spacecraft: SAT_1, phases: [0, 0.25, 0.5, 0.75]}
  - {name: RELAYS, orbit: south_ellipse, spacecraft: SAT_1, fill: {method: even, sats: [3, 4]}}
```

**Orbits**
- `sma_km` is measured from the Moon's centre. Angles use the Moon's axes at the epoch. `type` defaults to `kepler`, the only type so far.
- Frozen orbits are entered as ordinary Kepler elements. The two-body model keeps every orbit fixed, so it can't show that a frozen orbit is better than an unstable one.
- Periapsis altitude below 12 km is rejected. From 12 to 20 km the design runs, but is flagged in the output and the CSV.
- **To add an orbit type,** follow the steps at the top of `src/orbits.py`.

**Shells.** Each has a `name`, an `orbit`, a `spacecraft` and exactly one placement:

| Placement | Meaning |
|---|---|
| `phases` | Fractions of a period since periapsis, from 0 up to 1. Works for any orbit that repeats |
| `true_anomalies_deg` | The same as angles. Kepler orbits only |
| `fill` | Spaces `sats` satellites evenly in time in one plane |
| `planes` | A list of planes you choose, each with a `raan_offset_deg` and one of the three above |
| `walker` | Also spreads the planes around the Moon's pole. Refused below 150 km periapsis |

Planes are never spread unless the config asks for `walker`. A shell is spherical only if `ecc` is exactly 0; the output and the CSV say which.

**Modes**
- `manual`: one design. Lists of options raise an error.
- `sweep`: orbit elements, `orbit`, `spacecraft`, and values in `fill` or `walker` may be lists. Every combination runs. An orbit shared by two shells varies once. Values inside `planes` can't be swept.
- `variants`: named designs, each with its own `shells`. Lists expand as in a sweep. `spacecraft_sweep` puts each listed type on every shell.

**Other sections**
- **`sim_settings`:** `epoch` (UTC), `duration_lunar_days`, `step_s`, `site_lat_deg`, `site_lon_deg_e`, `ROI` and `emin_deg` are required. `step_s` must be shorter than the run. Losses are optional. They are lists of dB values, 0 or more.
- **`requirements`:** the path of the requirements file, from the repo root. Required. The old `*_threshold_*` settings raise an error that points here.
- **`dte_settings`:** the section must be there, but every key in it is optional. Time keys here raise an error.
- **`monte_carlo`:** every key in the example is required, even when it is disabled. An enabled `dust` block raises an error.
- **`spacecraft`:** each entry needs an `id`, a `bus` and all four payloads: `proximity_comms`, `crosslink_comms`, `dte_comms` and `pnt_payload`. Write `none` for a payload it does not have, and `bus: auto` to pick a bus from payload power. `crosslink_terminals` limits ISLs as well as setting power; leaving it out means 1.

**Errors at load.** Unknown, missing or repeated keys, unknown payload or bus names, settings out of range, studies with no designs, the same design twice, and two satellites that start in the same place all stop the run. Two differently named variants may describe the same design.

### 4.4 Output and units

- **With Monte Carlo on,** `*_pct_p0/p50/p100` are the worst, median and best sample's share of time above threshold. `*_mbps_p5/p50/p95`, `pnt_m_*` and `*_pct_threshold` pool all samples.
- **With it off,** only the pooled columns are written.
- **`u2u`** is user to user. **`u2d`** is user to a satellite that can see Earth; it is not user to Earth.
- A PNT value of 1,000,000 m means no fix.
- **`constellation_id`** is a readable label plus a hash, e.g. `low_polar_15xSAT_1-5ef28f22`. The hash covers orbits, positions and each spacecraft's settings. It leaves out `sim_settings` and the numbers inside presets. The order of shells and satellites changes it.
- **`req_<id>_score`** and **`req_<id>_status`** are written for every requirement. The score is the share of all users, time steps and Monte Carlo samples that meet the limit, and `pass` means it reaches `availability_pct`. With several metrics, the worst counts. For values that don't change with time, such as mass, the score is the value itself. Requirements flagged `not_yet_modelled` read `not evaluated`.
- **Limits for the older columns** (`*_pct_threshold`, `*_pct_p*`) come from the first requirement on each metric.
- **`low_periapsis`** is True if any shell's orbit is below 20 km.
- **`shell_<n>_*`** columns describe each shell: orbit elements, periapsis and apoapsis altitude, `spherical`, and `layout`, which lists each plane's RAAN offset and phases. **Read these instead of parsing `constellation_id`.**
- **`spacecraft_<n>_*`** columns cover as many spacecraft types as the largest design uses.

### 4.5 Tests

| File | Covers |
|---|---|
| `test_constellation.py` | Config format, sweeps, variants, labels, periapsis limits and rejected mistakes |
| `test_fill.py` | Even filling and `walker` |
| `test_orbit_types.py` | A made-up non-Kepler type, run end to end |
| `test_isl_hold.py` | When ISLs change, and to what |
| `test_ephemeris.py` | Kepler states, time grid, ISL cache |
| `test_geometry.py` | Frames, sites, Earth visibility, PNT geometry |
| `test_links.py` | Link budgets, connect-first selection, terminal limits, dust guard |
| `test_earth_relays.py` | Relays count only while they see Earth |
| `test_widest_path.py`, `test_relay_to_earth.py` | The relay route search, and the relay study on lunar geometry |
| `test_requirements.py` | The requirements file's format, its mistakes, and scoring |
| `test_reference.py` | Geometry against values computed without this repo |
| `test_main.py` | `main.py` end to end, and the CSV columns |
| `test_fix_*.py` | The five mistakes that now stop at load: time step, losses, bus, payloads and repeated designs |

### 4.6 Baseline to compare against

`simple_lunar_config.yaml`: 15 satellites in 3 planes at about 500 km (e = 0.001), 85° inclination, 1 lunar day at 200 s, no Monte Carlo. The four users are the site at 85° S and three points 50 km away. Rerun on 2027-01-01 at `3a5c6ed`.

| Metric | P50 | Share meeting threshold |
|---|---|---|
| u2u | 1,000 Mbps, set by the placeholder cap | 100.0% |
| u2d | 1,000 Mbps, set by the placeholder cap | 100.0% |
| DTE | 508.61 Mbps | 100.0% |
| PNT | 67.44 m | 0.0% |

Dry mass is 3,092 kg, wet mass 3,315 kg and launches 0.34, limited by volume. Wet mass leaves out insertion propellant. At `ebf9840`, before the changes in §4.8, the values are 89.6%, 94.8%, 51.09 m, 4,711 kg and 0.43. `DECISIONS.md` "How the baseline moved" shows what caused each move.

### 4.7 What the December refactor changed

**Arbitrary orbits and held ISLs,** `c9795ad..22a617b`:

- **Config format.** Named `orbits`, and `shells` that place satellites on them. The Walker-style shells format is gone.
- **Orbit types** can be added without changing the rest of `src/`.
- **Low orbits** are rejected or flagged, and bad configs stop at load.
- **Output.** `constellation_id` covers the whole design, and the CSV describes every shell.
- **ISLs** are held until one is lost, instead of being chosen again at every step.

**Geometry and link model,** `1c3bfc3..81a286e`. Reasons and evidence for both are in `DECISIONS.md`.

- **One propagator.** `ephemeris.get_states` replaced three poliastro loops, `orbit_utils.py` and both temporary state caches.
- **One epoch and time grid,** set in `sim_settings`.
- **Lunar axes.** Sites are fixed to the Moon, and orbits are measured from its equator.
- **DTE per satellite:** range, direction and occultation.
- **PNT axes per user and timestep.** Singular geometry reports no fix.
- **ISLs** use the receiver's hardware and are limited by `crosslink_terminals`. Cache files are named by a hash of their inputs.
- **Rates** are capped by placeholder values.
- **Errors stop the run** instead of scoring 0%.
- **Removed:** the Mars dust model, `migrate_isl_cache.py` and `plot/dust_comparison.py`.

Independent checks found no wrong numbers in orbit states, sites, DTE, PNT, links, routing or Monte Carlo. The checks in `for_agents/` also pass on the current code. They did not cover the cost and power formulas, `plot/`, Windows, or whether two-body orbits are good enough.

### 4.8 Changes on 2027-01-01

Commits `9cbf44a..3a5c6ed`:

- **`TODOS.md`** reorganized (`ebf9840`).
- **Solar arrays** (`1fd0004`) resized for sunlight at the Moon, at 30 W/kg. Only the array share of the dry-mass slope changed: 547 to about 503 kg per kW.
- **Δv** (`1876655`) is 150 m/s for every satellite, in `cost.py`. Mars orbit insertion is gone.
- **Earth terminals** (`DTE_PRESETS`, `74ee85a`) resized: `ka_band` is LRO-class, and `optical` and `optical_100` are LLCD-class. `ka_lunar_dte`, used by the baseline, did not change.
- **`ROI`** in `simple_lunar_config.yaml` (`d174c94`) is 50 km, was 500. `tests/test_main.py` now sets its own 500 km scene, because its reference geometry was computed there. `test_constellation.py`, `test_fix_bus.py` and `test_fix_step.py` also set values they used to take from the config, and `test_geometry.py` checks that the radius comes from the config. `for_agents/perf/config40.yaml` still uses 500 km.
- **Comments** (`6d78013`) about Mars in `presets.py`, `throughput.py`, `cost.py` and `constellation.py` replaced with lunar equivalents, except where they record where a value came from. Old results deleted (`3a5c6ed`).

**Requirements file,** `065c625..46c3a58`. All limits moved from the configs to `requirements/lunar.yaml`, with their values unchanged. Baseline results did not change. The baseline passes COMM-01 and COMM-02 and fails PNT-01.

---

## 5. Leftovers from the Mars version

The full list is in `TODOS.md`, "Left from the Mars version". Bugs and limitations are under "Known bugs" and "Known limitations that remain". These are easy to miss:

- **`presets.py`:** surface links sized from Mars relay studies, inherited PNT errors, and a dry-mass fit to Mars orbiters with only its arrays resized.
- **`cost.py`:** the launch mass limit, which is for a Mars transfer. The baseline is limited by the volume limit, which has no source. Rockets are to be swept instead.
- **`plot/`:** orbit classes keyed on 17,031 km in `classify_archetypes.py`, `dte_trades.py` and `compare_deterministic_mc.py`. These and several others also parse the old `constellation_id` text, so they misread new results; see `TODOS.md`, "Fix before running sweeps". `plot_lagrange_geometry.py` draws the old Sun–Mars relay geometry and no longer runs. **Leave `plot/` alone until its refactor** near the end.

---

## 6. How to use `TODOS.md`

| Section | Contents |
|---|---|
| Top | What is left from the Mars version, **"Next up"**, known bugs and known limitations |
| §1 | Main conclusions of the original assessment |
| §2 | What each layer still needs |
| §4 | 14 ranked work items, with unknowns. Letters in the headings are interests: H halo, F frozen, G gravity, C comms, I imaging |
| §5 | Specification for generating ephemeris files offline |
| §6 | Dependencies and order |
| §7 | Decisions the user still has to make |
| §8 | Reference values, to verify before citing |
| Bottom | "Completed and scrapped": finished work, scrapped work, §3 (defects in the original code, nearly all fixed) and §4 item 1. To be trimmed once the refactor is done |

Other files cite these section and item numbers, so don't renumber them.

**Suggested next step:** ask the user. The main candidates are an SPK orbit type with the first `orbit_gen/` trajectory (§4 item 7, §5), the planned benchmarks, real requirement values, satellite buses, "Known bugs", and the speed work. The `plot/` refactor is saved for near the end.

---

## 7. Working conventions with this user

- **No commits** unless asked. Show the planned commits first. The user prefers small ones that each stand alone.
- Show a plan before large edits.
- Edits to `src/` for the refactor were approved on 2026-12-29. Open questions still need an answer first.
- Write only in the files the user names, and report suggested edits to others.
- If a question says "Don't write anything", answer only.
- Don't keep a change list in the README. Git has the history.
- For partial commits, stage by hunk. `git add -p` is interactive, so agents can't use it.
- Prefer conda over pip, and check before installing anything.
- Comment out unused helper functions instead of deleting them. The user decides later whether to delete them.
- Before proposing to delete inherited code, say what could be reused. *(Inferred: the user chose to refactor `widest_path_dte.py` and the launchers for the Moon instead.)*
- When agents do work, have others check it adversarially. *(Inferred: the user has asked for this several times.)*

---

## 8. History

**This section describes the past, not the current code.** For detail, use `git log b7ac7ac..HEAD`. To read the original Mars code, use `git show b7ac7ac:src/<file>`.

- **2026-12-22 to 12-29, bare-bones conversion** (`b7ac7ac..1c3bfc3`). Mars constants, SPICE lookups and time keys became lunar. `coverage.py` became `roi_coverage.py`, because its name shadowed a package numba looks for. The `ka_lunar_dte` preset and the lunar config were added. Mars results and generated plots were deleted, and the original configs moved to `meliora-reference/`.
- **2026-12-30 to 12-31, refactor** (`1c3bfc3..81a286e`). See §4.7.
- **2026-12-31, `for_agents/` added** (`a66c904`), documents reorganized (`da3faa9`), and the Moon's GM switched to NAIF's value (`3ad20d6`).
- **2026-12-31, arbitrary orbits and held ISLs** (`c9795ad..22a617b`). See §4.7.
- **2026-12-31, stricter configs** (`ee8469a..9cbf44a`). Five config mistakes now stop at load.
- **2027-01-01, lunar sizing.** See §4.8.

**Old results are gone.** The December 29 CSV and `results/basic_conversion.png` were deleted on 2027-01-01, along with untracked December results. They predated the refactor. The two tracked files remain in git history.
