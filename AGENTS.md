# Guide for agents

For coding agents working on this repo. People should start with the [README](README.md).

**Purpose.** This repo scores lunar satellite constellations for the RASC-AL competition. A YAML config describes one or more constellations. `src/main.py` computes communications, positioning, mass and launches, and writes one CSV row per constellation. The study's interests are halo and NRHO orbits for communications and navigation, low-maintenance frozen orbits, orbits that use the Moon's uneven gravity, and communications and imaging performance. Communications cover links between orbiters, bases, rovers and Earth.

It is a fork of Clayton Lieberman's `mars-satellite-model`; commit `b7ac7ac` is the unmodified fork.

## Ask at the start of every session

Ask the person you're working with these questions once. The answers last for this session only. Don't save them to a file.

1. May I commit, and may I push? **Do neither until they answer.**
2. Should other agents adversarially check my work by default?
3. Should I point out which choices were yours and which were mine?

## People make the choices

Encourage the person to make as many choices as possible. Lay out the options, the trade-offs and your recommendation, then let them decide.

- **Theirs:** anything that affects results, assumptions, requirements, file formats or scope.
- **Yours:** only menial details, such as variable names, formatting and test layout.
- **Not sure which it is?** Ask.

## Rules

- **Don't invent requirements,** even reasonable ones. `requirements/lunar.yaml` holds only what the team agreed.
- **Don't settle open questions yourself.** They are listed on each task and in [`docs/decisions.md`](docs/decisions.md).
- **Check whether someone has claimed the area.** The [task index](TODOS.md) and the top of each task file say so.
- **Show a plan before large edits.**
- **Keep commits small.** Each one should work on its own.
- **Ask before deleting unused code.** Say what it does and whether any of it could be reused.
- **Leave alone:** `configurations/meliora-reference/`, and `plot/`, `src/run_awake.py` and `run_meliora_phases.bat` until their [deferred tasks](docs/tasks/tooling_and_plots.md) start.
- **Don't keep a change list in the README.** Git has the history.

## Where to look

| For | Read |
|---|---|
| Running the model, configs, results, adding requirements | [README](README.md) |
| What to work on | [Task index](TODOS.md), then the file for that area |
| Why something works the way it does | [`docs/decisions.md`](docs/decisions.md), before changing a modelling choice |
| The exact config format | The top of `src/constellation.py` |
| Adding an orbit type | The top of `src/orbits.py` |
| Adding a crosslink type | The comment above `CROSSLINK_PRESETS` in `src/presets.py` |
| The planned orbit generator | [`docs/orbit_generation.md`](docs/orbit_generation.md) |
| Lunar values, source documents and terms | [`docs/reference.md`](docs/reference.md) |
| Earlier checks, prototypes and measurements | [`for_agents/`](for_agents/README.md) |

## Run and check

Run everything from the repo root. `spice/` and `results/` are relative paths.

```bash
python -m pytest -q                                             # 572 tests, about 30 s
python src/main.py configurations/simple_lunar_config.yaml      # about 15 s
```

Run the tests after every change to `src/`. Also run the matching check:

| Changed | Run |
|---|---|
| Propagation, frames, visibility or PNT | `python for_agents/geometry/check_geometry.py --random 40` |
| Link budgets, crosslink selection or routing | `python for_agents/links/link_oracle.py` |
| The crosslink selection rule itself | `python for_agents/links/link_rules.py --terminals 3 2` as well |
| Speed-critical code | `python for_agents/perf/bench.py check`, which needs `numba` |

## The code

### Control flow in `main.py`

1. Load the config: `MonteCarloSettings`, `CoverageConfig`, then `constellation.load_from_yaml_auto`, which checks the config, builds every design and prints a banner for low orbits. Then `DteSettings` and the requirements.
2. For each constellation, compute how often each satellite sees Earth, then power, mass and launches. These don't depend on failures.
3. For each Monte Carlo sample, draw failures and pass them on as `satellite_overrides` in a copy of the config. Then run network, DTE and PNT. Geometry is recomputed every sample, except the ISL line-of-sight file. ISLs are held from one timestep to the next, so the steps must run in order.
4. Append one CSV row. An evaluation error stops the run and keeps the finished rows.

With `monte_carlo.enabled: false`, it runs one sample without failures.

### Modules in `src/`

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
| `widest_path_dte.py` | Standalone; `main.py` does not use it. Each satellite's best rate to Earth, directly or through at most 6 relays (`--max-relays`). Uses the main model's links, plus a Sun rule for optical hops. Redraws failures at every time step, unlike `main.py` |

### Tests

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

### Baseline to compare against

`simple_lunar_config.yaml`: 15 satellites in 3 planes at about 500 km (e = 0.001), 85° inclination, 1 lunar day at 200 s, no Monte Carlo. The four users are the site at 85° S and three points 50 km away.

| Metric | P50 | Share meeting threshold |
|---|---|---|
| u2u | 1,000 Mbps, set by the placeholder cap | 100.0% |
| u2d | 1,000 Mbps, set by the placeholder cap | 100.0% |
| DTE | 508.61 Mbps | 100.0% |
| PNT | 67.44 m | 0.0% |

Dry mass is 3,092 kg, wet mass 3,315 kg and launches 0.34, limited by volume. Wet mass leaves out insertion propellant. [`for_agents/baseline_history.md`](for_agents/baseline_history.md) shows what changed these numbers before.

## Traps

- **Bump `GEOMETRY_VERSION`** in `ephemeris.py` if the same inputs would now give different geometry. Otherwise old crosslink files are reused.
- **Periapsis limits apply to configs only.** `ephemeris.get_states` accepts any bound orbit, even one below the surface.
- **`altitude_km` in satellite dicts is the semi-major axis minus the Moon's radius.** It is the real altitude only for a circular orbit.
- **Old and new results can't be matched by `constellation_id`,** because its format changed.
- **Duty factors change average power only,** not mass or launches.
- **`constellation_id` covers orbits, positions and each spacecraft's settings.** It leaves out `sim_settings` and the numbers inside presets, so those can change without changing the id.
- **`u2d` is user to a satellite that can see Earth,** not user to Earth.
- **Read the CSV's `shell_<n>_*` columns, not `constellation_id` text.** They hold each shell's orbit, altitudes and layout. `low_periapsis` is True if any orbit goes below 20 km.
- **`req_<id>_score` is the value itself** for things like mass, and a percentage for everything that changes with time.
- **Every `monte_carlo` key is required,** even when it is disabled. `dte_settings` must be there too, but its keys are optional.
- **Don't name a module `coverage.py`.** It hides a package that numba looks for.
- **In a sweep, an orbit shared by two shells varies once,** not once per shell.
- **Leaving out `crosslink_terminals` means 1.**
- **Steps must run in order.** Crosslinks are held from one time step to the next.
- **`conda run` holds output until the command ends.** Add `--no-capture-output` to see progress. It also ignores a script piped to stdin.
