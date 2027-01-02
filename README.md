# Lunar Trade Study Model

A trade study tool for lunar satellite constellations supporting communications, positioning, and Earth relay services. It is built for RASC-AL, NASA's student design competition.

Forked from `mars-satellite-model` by **Clayton Lieberman**, written for his 2026 MIT System Design and Management thesis.

## Overview

This model evaluates lunar satellite architectures. It can use Monte Carlo simulation to account for failures. It models:
- **Spacecraft failures** (whole spacecraft, proximity links, ISLs, DTE payloads, PNT payloads)
- **Link budgets** (RF and optical, with optional fixed losses in dB)
- **Network routing** (user-to-user relay and user-to-DTE-sat paths via ISL mesh)
- **SPICE-based Earth visibility** (the Moon blocks Earth for each satellite separately)
- **Requirements** (each design gets a pass or fail against one shared file)

Terms used below (more are in [`docs/reference.md`](docs/reference.md#terms)):

| Term | Meaning |
|---|---|
| Proximity link | Link between a surface user and a satellite |
| ISL | Inter-satellite link, also called a crosslink |
| DTE | Direct-to-Earth link, from a satellite to Earth |
| DTE-sat | A satellite with a working DTE payload that can see Earth at that moment |
| PNT | Positioning, navigation and timing |
| ROI | Region of interest: the landing site and the area around it |

### Performance Metrics
- **Network throughput**: User-to-user relay and user-to-DTE-sat access, through one satellite or several linked by ISL
- **DTE trunk capacity**: Satellite-to-Earth links with SPICE ephemerides
- **PNT accuracy**: Horizontal position error from satellite geometry
- **Cost**: Launch count based on power → mass → volume regressions. There is no cost in dollars

User-to-DTE-sat is not user-to-Earth. The path ends at the satellite and leaves out its rate to Earth.

### Key Features
- Two-body orbits (Keplerian elements) from a built-in solver, in any mix of shapes and planes
- Line-of-sight visibility with lunar occultation
- ISL geometry with caching, and a limited number of ISLs per satellite
- RF and optical link budgets (free-space path loss, fixed losses, and a data-rate cap on most presets)
- Configurable failure probabilities per subsystem
- Outputs P0, P50, P100 statistics across Monte Carlo samples
- Mistakes in a config stop the run with an error message

### Current Limits

Use results to compare designs, not as final numbers.

- **Two-body orbits only.** There are no halo or NRHO orbits. A frozen orbit can be entered, but so far every orbit stays fixed, so the model can't show its benefit.
- **Many numbers are placeholders,** including the requirements, data-rate caps, hardware sizes and launch limits. Some still come from the Mars study.
- **Data-rate caps hide differences.** Every user path in the example config hits the 1 Gbps cap. Compare the share of time that meets the limit, not the throughput.
- **Masses leave out propellant for lunar orbit insertion.**
- **There is no terrain or imaging model.** The elevation mask stands in for terrain.

[`TODOS.md`](TODOS.md) lists the open tasks, known bugs and known limitations.

---

## Repository Structure

```
src/
├── main.py                      # Main Monte Carlo orchestrator
├── constellation.py             # Config checks and Shell/Constellation data structures
├── orbits.py                    # Orbit types and altitude limits
├── fill.py                      # Ways to place satellites
├── ephemeris.py                 # Satellite positions, time grid, lunar frames, SPICE loading
├── requirements.py              # Loads the requirements and scores designs
├── yaml_loader.py               # Reads YAML and rejects repeated keys
├── roi_coverage.py              # Coverage simulation engine
├── network_performance.py       # User-to-user and user-to-DTE routing
├── dte_performance.py           # Direct-to-Earth with SPICE
├── pnt_performance.py           # Geometry-based positioning accuracy
├── prox_performance.py          # Standalone user-to-satellite rates (not used by main.py)
├── isl_performance.py           # ISL visibility and range primitives
├── throughput.py                # Link budget models
├── power.py                     # Power budgets with duty cycles
├── cost.py                      # Mass/volume/launch count
├── monte_carlo.py               # MC sampling and perturbation
├── presets.py                   # Hardware parameter library
├── constants.py                 # Physical constants
├── widest_path_dte.py           # Standalone best rate from each satellite to Earth, through relays (not used by main.py)
└── run_awake.py                 # Keeps Windows awake during a run. Not updated yet

configurations/
├── simple_lunar_config.yaml     # Example config (one constellation). Start here
└── meliora-reference/           # Original Mars configs (reference only; will not load)

requirements/
└── lunar.yaml                   # What every design is scored against

tests/                           # Automated tests
plot/                            # Mars plotting scripts. Don't use on new results yet
docs/                            # Tasks by area, decisions, orbit specification, reference values
for_agents/                      # Scratch work kept from earlier agents: checks, prototypes, measurements
results/                         # Run outputs (created by runs, ignored by git)
spice/                           # SPICE kernels (downloaded, ignored by git)
run_meliora_phases.bat           # Mars launcher for Windows. Does not work now
requirements.txt                 # Python packages
TODOS.md                         # Task index and known limitations. Start here to find work
AGENTS.md                        # Guide for coding agents: rules, code map and checks
CLAUDE.md                        # Points Claude Code to AGENTS.md
```

**Leave these alone for now:**
- **`plot/`** scripts expect the old result format. Many misread new results without an error.
- **`run_awake.py` and `run_meliora_phases.bat`** will be updated once the project is mature.

---

## Installation

```bash
git clone https://github.com/GeostationaryBeaver/lunar-trade-study.git
cd lunar-trade-study
pip install -r requirements.txt
python -m pytest -q
```

Tested in Python 3.12.9. Any environment works, such as conda or venv. If the tests pass, the setup works.

- **Core model (`src/`):** `numpy`, `pyyaml`, `astropy`, `spiceypy`
- **Plotting and post-processing (`plot/`):** `matplotlib`, `mplcursors`, `pandas`, `plotly`, `scipy`
- **Tests (`tests/`):** `pytest`

SPICE kernels auto-download to `spice/` the first time they are needed (about 31 MB; requires internet).

---

## Configuration

YAML configuration files define everything about a run. Copy [`simple_lunar_config.yaml`](configurations/simple_lunar_config.yaml) to start. Its comments explain the fields.

**Requirements File**: Path to the limits that designs are scored against. See [Adding Requirements](#adding-requirements)

**Simulation Settings**: Epoch (UTC), duration (lunar sidereal days, 27.32 Earth days each), timestep (seconds), elevation mask, ROI location/radius, optional proximity and ISL losses (dB). Every module uses the same epoch and timesteps

**DTE Settings**: Minimum angle between Earth and the Moon's edge as seen from the satellite, selection rule (`best_link` | `per_sat` | `sum`), optional losses (dB). `best_link` uses the fastest satellite. The other two both add up all satellites

**Monte Carlo**: On/off switch, failure probabilities, number of samples, random seed. It is off in the example config

**Spacecraft Templates**: Bus size, proximity/ISL/DTE/PNT payloads, number of ISL terminals. Write `none` for a payload the spacecraft doesn't have

**Orbits**: Named orbits with Keplerian elements (semi-major axis from the Moon's center, eccentricity, inclination, RAAN, argument of periapsis). Angles use the Moon's own axes, so inclination is from the lunar equator. The lowest altitude must be at least 12 km. Orbits that go below 20 km run, but are flagged

**Shells**: Satellites of one spacecraft type on one named orbit. Each shell uses exactly one way to place them:

| Placement | Meaning |
|---|---|
| `phases` | Fractions of one orbital period after periapsis, from 0 up to 1 |
| `true_anomalies_deg` | The same as angles |
| `fill` | Spreads a number of satellites evenly in time along one orbit |
| `planes` | Several planes that you choose, each using one of the three above |
| `walker` | Also spreads the planes around the Moon's pole. Needs a lowest altitude of at least 150 km |

**Config Modes**:
- `mode: manual` – Single constellation
- `mode: sweep` – Parameter grid expansion. Orbit elements, a shell's `orbit` or `spacecraft`, and values in `fill` or `walker` can be lists. Every combination runs
- `mode: variants` – Named constellations, each with its own shells

This sweep gives four designs: two inclinations times two relay counts. To try it, copy the example config and replace its `mode`, `orbits` and `shells`:

```yaml
mode: sweep
orbits:
  polar: {sma_km: 2237.4, ecc: 0, inc_deg: [85, 90]}
  south_ellipse: {sma_km: 6540, ecc: 0.6, inc_deg: 56.2, raan_deg: 30, argp_deg: 90}
shells:
  - {name: LOW, orbit: polar, spacecraft: SAT_1, phases: [0, 0.25, 0.5, 0.75]}
  - {name: RELAYS, orbit: south_ellipse, spacecraft: SAT_1, fill: {method: even, sats: [3, 4]}}
```

The top of `src/constellation.py` describes the full format.

---

## Usage

Run every command from the repo root.

### Complete Trade Study

```bash
python src/main.py configurations/simple_lunar_config.yaml
```

The example has 15 satellites and takes about 15 seconds. The runtime estimate printed at the start is much too high. With the current placeholder requirements, the design passes `COMM-01` and `COMM-02` and fails `PNT-01`.

Outputs CSV in `results/main_runs/` with one row per constellation:

| Columns | Meaning |
|---|---|
| `u2u_*`, `u2d_*`, `dte_*`, `pnt_*` | User-to-user, user-to-DTE-sat, DTE trunk and PNT results |
| `*_mbps_p5/p50/p95`, `pnt_m_p5/p50/p95` | Percentiles of the values. A position error of 1,000,000 m means no position fix |
| `*_pct_threshold` | Share of values that meet the limit, in % |
| `*_pct_p0/p50/p100` | Worst, median and best Monte Carlo sample's share that meets the limit. Only written with Monte Carlo on |
| `req_<id>_score`, `req_<id>_status` | Result for each requirement |
| `n_sats`, `launches`, `total_*` | Size, launch count, mass and volume |
| `spacecraft_<n>_*`, `shell_<n>_*` | What the design was made of |
| `constellation_id` | A label plus a code that identifies the design |

### Individual Modules

```bash
python src/network_performance.py configurations/simple_lunar_config.yaml
python src/dte_performance.py configurations/simple_lunar_config.yaml
python src/pnt_performance.py configurations/simple_lunar_config.yaml
python src/prox_performance.py configurations/simple_lunar_config.yaml
python src/cost.py configurations/simple_lunar_config.yaml
python src/power.py configurations/simple_lunar_config.yaml
```

Each prints its results, without Monte Carlo failures. Add `--save-csv` to the first four to also write a CSV to `results/network_runs/`, `dte_runs/`, `pnt_runs/` or `prox_runs/`.

```bash
python src/widest_path_dte.py configurations/simple_lunar_config.yaml
```

Finds each satellite's fastest route to Earth, directly or through other satellites, and always writes two CSVs to `results/widest_path_runs/`. The example takes about a minute.

- **Relay limit:** a route may use at most 6 relays. Change it with `--max-relays`. The limit is printed, and is in the file names and in the `max_relays` column.
- **Sun rule:** optical links stop within 5 degrees of the Sun. Change it with `--exclusion-deg`.
- **Failures:** with Monte Carlo on, failures are redrawn at every time step. `main.py` keeps one draw for a whole run, so don't compare the two. The example then takes a few minutes.

### Tests

```bash
python -m pytest -q
```

Takes about 30 seconds. Run it after any change to `src/` or `requirements/lunar.yaml`.

---

## Hardware Presets

Defined in `src/presets.py`:

**Proximity Links**: `uhf_electra`, `x_band`, `x_band_compact`, `ka_band`, `ka_band_compact`, `optical`

**ISL**: `ka_band`, `optical`

**DTE**: `ka_band`, `ka_lunar_dte`, `optical`, `optical_100`

**PNT**: `gnss_10m`, `gnss_5m`, `gnss_2m`, `gnss_1m`, `gnss_10m_dem10`

**Bus**: `small`, `medium`, `large`, `xl`, or `auto` to choose from payload power

Each link preset specifies wavelength, transmit power, apertures, derating factor and, for most, a data-rate cap. RF presets add noise temperature and required Eb/N0. Optical presets add photons per bit. Each PNT preset specifies ranging error, height error and power. Each bus specifies its payload power share and a payload power limit. Going over the limit only prints a warning.

Most of these values are placeholders. DTE links are sized for the Earth-Moon distance. Proximity links still use hardware from Mars relay studies. The comments in `presets.py` give sources and example data rates.

---

## Adding Requirements

Every design is scored against the requirements in [`requirements/lunar.yaml`](requirements/lunar.yaml). Each config names that file near the top, with a path from the repo root:

```yaml
requirements: requirements/lunar.yaml
```

The examples below only show the format. They are not agreed requirements. Please agree on a requirement with the team before adding it, and write other ideas in the file as comments.

### 1. If the model already calculates it

Add an entry at the end of `requirements/lunar.yaml`. No code changes are needed.

```yaml
  - id: COMM-03
    name: High-rate user link
    category: comms
    metrics: [u2u_mbps]
    at_least: 50
    unit: Mbps
    availability_pct: 90
    source: Example only
    placeholder: true
```

| Metric | Measures | Limit | Unit | `availability_pct` |
|---|---|---|---|---|
| `u2u_mbps` | User-to-user data rate | `at_least` | `Mbps` | Required |
| `u2d_mbps` | Data rate from a user to a satellite that can see Earth | `at_least` | `Mbps` | Required |
| `dte_mbps` | Satellite-to-Earth data rate | `at_least` | `Mbps` | Required |
| `pnt_m` | Horizontal position error | `at_most` | `m` | Required |
| `n_sats` | Number of satellites | `at_most` | `satellites` | Leave out |
| `launches` | Launches needed; can be a fraction | `at_most` | `launches` | Leave out |
| `total_dry_mass_kg`, `total_prop_mass_kg`, `total_wet_mass_kg` | Mass of the whole constellation | `at_most` | `kg` | Leave out |
| `total_volume_m3` | Stowed volume of the whole constellation | `at_most` | `m3` | Leave out |

### 2. If the model can't calculate it yet

This suits science and instrument requirements. Add the entry with `not_yet_modelled: true`, and choose a name for the new metric:

```yaml
  - id: SCI-01
    name: Surface image resolution
    category: science
    metrics: [image_resolution_m]
    at_most: 5
    unit: m
    source: Example only
    placeholder: true
    not_yet_modelled: true
```

Results show it as `not evaluated` until the model can calculate it. To connect it later:

1. Write the code that calculates the metric, and store the value in a result object, as the modules in `src/` do.
2. For a new kind of analysis, run it from `src/main.py` and add its result to `outputs` there.
3. Add one line for the metric to `METRICS` in `src/requirements.py`, saying where its value is stored.
4. Remove `not_yet_modelled: true`.
5. Add a test. If you added a new kind of analysis, also add it to `test_every_metric_names_a_real_output` in `tests/test_requirements.py`.

### Fields

| Field | Meaning |
|---|---|
| `id` | A unique name made of letters, digits and hyphens. Results use it in column names, so don't change or reuse one |
| `name`, `category` | A short description, and any word that groups related entries |
| `metrics` | One or more metrics. With several, the worst one decides |
| `at_least` or `at_most` | The limit. Give exactly one |
| `unit` | Must match the metric's unit |
| `availability_pct` | How often the limit must be met, as a percentage of all users, time steps and Monte Carlo samples together |
| `source` | Where the number comes from |
| `placeholder` | `true` until the number has a real source |
| `not_yet_modelled` | `true` if the model can't calculate the metric yet. Otherwise leave it out |
| `notes` | Optional |

### Rules and checks

- **Keep at least one requirement each on `u2u_mbps`, `u2d_mbps`, `dte_mbps` and `pnt_m`.** Other result columns need their limits.
- **Keep the main requirement on a metric first.** The first one in the file sets the limit for the older columns, such as `u2u_pct_threshold`.
- **Mistakes stop the run** with a message that names the entry. Examples are a repeated `id`, an unknown metric or the wrong unit.

To check a change, run the tests and then the baseline:

```bash
python -m pytest -q
python src/main.py configurations/simple_lunar_config.yaml
```

The run ends with each requirement's result: `PASS`, `FAIL` or `NOT EVALUATED`. The CSV in `results/main_runs/` has the same in `req_<id>_score` and `req_<id>_status`.

---

## Key Algorithms

**Users**: The landing site, plus three points evenly spaced around it at the ROI radius

**Network Routing**: Widest path (modified Dijkstra) through proximity + ISL graph with failure masks. A path's rate is the rate of its slowest link

**ISL Selection**: Each satellite has a limited number of ISL terminals. Links are held while they all work and the network is connected. Otherwise links are chosen again: connecting the network comes first, then keeping held links, then links that stay in view longest

**PNT**: Geometry matrix from visible satellites + known terrain height → horizontal position error (sigma_range, sigma_U). Needs at least two satellites in view, and assumes a perfect user clock

**Power**: Transmit power ÷ transmitter efficiency + PNT power → payload power → total power, using the bus's payload share

**Cost**: Total power → dry mass (linear regression) → wet mass (rocket equation: 150 m/s, Isp 220 s, no lunar orbit insertion) → volume → launches (limits: 16,800 kg, 120 m³). The regression was fitted to Mars orbiters, with the solar arrays resized for the Moon. The mass limit is a Falcon Heavy's payload to Mars, and the volume limit has no source

---

## Monte Carlo Workflow

For each constellation:
1. Calculate power, mass and launches once, without failures
2. Sample events (spacecraft/payload failures, which last the whole run)
3. Perturb constellation (disable failed components)
4. Evaluate performance (network, DTE, PNT)
5. Repeat steps 2 to 4 for each sample, then aggregate P0/P50/P100 statistics and score the requirements

With `enabled: false`, it runs once without failures.

---

## Example Workflow

1. Copy the example config to `configurations/my_config.yaml` and edit it
2. Run: `python src/main.py configurations/my_config.yaml`
3. Analyze results in `results/main_runs/trade_study_results_my_config_<timestamp>.csv`
4. Halve `step_s` and run again, to check that the results hold
5. Iterate on spacecraft payloads, shell architectures, or MC parameters

---

## Notes

- ISL geometry is cached in `results/isl_runs/`. It is safe to delete
- Coverage engine shared by network, PNT, proximity, power and cost modules
- Add new hardware presets in `src/presets.py`. The comment above `CROSSLINK_PRESETS` gives the steps for a new ISL type
- Add new orbit types by following the steps at the top of `src/orbits.py`
- Before changing a modelling choice, check [`docs/decisions.md`](docs/decisions.md) for why it was made

---

## Contributing

1. **Find something to do.** Start with a [bug](docs/tasks/bugs.md), then look at the larger tasks in the [task index](TODOS.md). It also explains how to take and finish a task.
2. **Work on a branch,** and keep commits small.
3. **Run the tests** after changing `src/`. [`AGENTS.md`](AGENTS.md#run-and-check) lists extra checks for some parts of the code.
4. **Don't invent requirements.** Agree on them with the team first.

**Using a coding agent?** Claude Code and several other tools read `AGENTS.md` or `CLAUDE.md` on their own. If yours doesn't, point it to [`AGENTS.md`](AGENTS.md). Agents will ask you a few questions at the start of each session. Make as many of the choices as you can yourself, and leave only busywork to the agent.

---

## Citation

If you use this model, please cite **Clayton Lieberman, MIT System Design and Management Thesis, 2026**.
