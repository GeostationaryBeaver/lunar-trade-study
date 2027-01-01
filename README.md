# Lunar Trade Study Model

A comprehensive trade study tool for lunar satellite constellations and surface autonomy. Forked from the mars-satellite-model repo written by **Clayton Lieberman in supoprt of his 2026 SDM Thesis**.

# Revisions from forked Repo
- renamed constants across `src/` to reflect Moon as central body
- new preset added to `src/presets.py` to produce physically reasonable throughputs
- `src/coverage.py` renamed to avoid shadowing with `numba` library
- all old results created/stored for Mars constellation research have been removed
- results from before the refactor have been deleted. `results` now holds only the outputs of new runs, which git ignores
-  MELIORA config files have been moved to `configurations/meliora-reference` and remain unmodified
- `configurations/simple_lunar_config.yaml` created to hold bare-bones lunar constellation for validation
- SPICE lookups (body radius, Earth position) now query the Moon instead of Mars
- time keys `duration_sols` / `steps_sols` renamed to `duration_lunar_days` / `steps_lunar_days` (lunar sidereal days). `steps_lunar_days` was later replaced by `step_s`, in seconds
- removed the Mars `dust` settings from `configurations/simple_lunar_config.yaml`, since the Moon has no atmosphere to suspend dust in the signal path. A simple fixed loss margin will replace them in the future (e.g., for dust settling on surface terminals)
- propagation and link model refactored: `src/ephemeris.py` is now the single source of satellite states, using a built-in two-body solver, so `poliastro` was removed from the key packages and `requirements.txt`. All modules share one epoch and time grid, sites are fixed to the Moon, and ISLs and data rates are limited. See `agent_summary.md` §4.7 for details
- the Moon's gravitational parameter now uses NAIF's DE440 value
- configs now name their `orbits` and place satellites on them with `shells`, in any mix. This replaces the Walker-only shells format; a Walker layout is still available on request, above 150 km. See `agent_summary.md` §4.3
- added `src/orbits.py` (orbit types and altitude limits) and `src/fill.py` (ways to place satellites). New orbit types, such as multi-body trajectories, can be added there
- orbits with a periapsis below 12 km are rejected, and those from 12 to 20 km are flagged. Mistakes in a config now stop the run
- result files describe every shell, and `constellation_id` is now a label plus a hash of the design. Many `plot/` scripts still expect the old format and misread new results
- inter-satellite links are held until one is lost, instead of being chosen again at every timestep
- solar arrays are resized for sunlight at the Moon, and direct-to-Earth terminals for the Earth-Moon distance. Both are placeholders
- every satellite carries 150 m/s of delta-v. Mars orbit insertion was removed, and lunar orbit insertion is not modelled yet
- users in `configurations/simple_lunar_config.yaml` are now within 50 km of the site, instead of 500 km
- requirements moved from each config into `requirements/lunar.yaml`, and results now say whether a design passes each one. See "Adding Requirements" below

# Key Packages

Install with `pip install -r requirements.txt` (tested in Python 3.12.9).

- **Core model (`src/`):** `numpy`, `pyyaml`, `astropy`, `spiceypy`
- **Plotting and post-processing (`plot/`):** `matplotlib`, `mplcursors`, `pandas`, `plotly`, `scipy`

# Adding Requirements

Every design is scored against the requirements in [`requirements/lunar.yaml`](requirements/lunar.yaml). Each config names that file near the top, with a path from the repo root:

```yaml
requirements: requirements/lunar.yaml
```

The examples below only show the format. They are not agreed requirements. Please agree on a requirement with the team before adding it, and write other ideas in the file as comments.

## 1. If the model already calculates it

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

## 2. If the model can't calculate it yet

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

## Fields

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

## Rules and checks

- **Keep at least one requirement each on `u2u_mbps`, `u2d_mbps`, `dte_mbps` and `pnt_m`.** Other result columns need their limits.
- **Keep the main requirement on a metric first.** The first one in the file sets the limit for the older columns, such as `u2u_pct_threshold`.
- **Mistakes stop the run** with a message that names the entry. Examples are a repeated `id`, an unknown metric or the wrong unit.

To check a change, run the tests and then the baseline:

```
python -m pytest -q
python src/main.py configurations/simple_lunar_config.yaml
```

The run ends with each requirement's result: `PASS`, `FAIL` or `NOT EVALUATED`. The CSV in `results/main_runs/` has the same in `req_<id>_score` and `req_<id>_status`.

# PREVIOUS README FROM THE REPO THIS PROJECT WAS FORKED FROM
For now it acts as a useful reference. Credits to **Clayton Lieberman, MIT System Design and Management Thesis, 2026**.

## Overview

This model evaluates Mars satellite architectures using Monte Carlo simulation to account for:
- **Spacecraft failures** (bus, proximity links, ISLs, DTE payloads, PNT payloads)
- **Mars dust storms** (based on MSL weather data with configurable severity)
- **Link budget degradation** (RF and optical atmospheric losses)
- **Network routing** (user-to-user relay and user-to-DTE-sat paths via ISL mesh)
- **SPICE-based Earth visibility** (high-fidelity DTE link geometry)

### Performance Metrics
- **Network throughput**: User-to-user relay and user-to-DTE-sat access via ISL
- **DTE trunk capacity**: Direct-to-Earth links with SPICE ephemerides
- **PNT accuracy**: GDOP-based positioning error estimates
- **Cost**: Launch count based on power → mass → volume regressions

### Key Features
- Orbital propagation with `poliastro` (Keplerian elements)
- Line-of-sight visibility with Mars occultation
- ISL link feasibility with range/visibility caching
- Atmospheric dust effects (tau_670, r_bar lognormal distributions)
- RF and optical link budgets (FSPL + atmospheric losses)
- Configurable failure probabilities per subsystem
- Outputs P0, P50, P100 statistics across Monte Carlo samples

---

## Repository Structure

```
src/
├── main.py                      # Main Monte Carlo orchestrator
├── constellation.py             # Shell/Constellation data structures
├── roi_coverage.py              # Coverage simulation engine
├── network_performance.py       # User-to-user and user-to-DTE routing
├── dte_performance.py           # Direct-to-Earth with SPICE
├── pnt_performance.py           # GDOP-based positioning accuracy
├── isl_performance.py           # ISL visibility and range primitives
├── throughput.py                # Link budget models
├── power.py                     # Power budgets with duty cycles
├── cost.py                      # Mass/volume/launch count
├── monte_carlo.py               # MC sampling and perturbation
├── presets.py                   # Hardware parameter library
└── constants.py                 # Physical constants

configurations/
├── simple_lunar_config.yaml     # Lunar validation config (single constellation)
└── meliora-reference/           # Original Mars configs (reference only; will not load)
```

---

## Configuration

YAML configuration files define:

**Simulation Settings**: Elevation mask, duration, timestep, ROI location/radius, thresholds

**DTE Settings**: Epoch, duration, selection rule (`best_link` | `per_sat` | `sum`), thresholds

**Monte Carlo**: Failure probabilities, dust storm settings, number of samples, random seed

**spacecraft templates**: Bus size, proximity/ISL/DTE/PNT payloads

**Orbital Shells**: Keplerian elements (altitude, eccentricity, inclination, RAAN, argp, true anomaly), Walker constellation parameters (planes, sats/plane, F), spacecraft assignment

**Config Modes**:
- `mode: manual` – Single constellation
- `mode: sweep` – Parameter grid expansion (provide lists for any parameter)

---

## Usage

### Complete Trade Study

```bash
python src/main.py configurations/simple_lunar_config.yaml
```

Outputs CSV in `results/main_runs/` with P0/P50/P100 statistics for user-to-user, user-to-DTE, DTE trunk, PNT, and launch count.

### Individual Modules

```bash
python src/network_performance.py configurations/simple_lunar_config.yaml
python src/dte_performance.py configurations/simple_lunar_config.yaml
python src/pnt_performance.py configurations/simple_lunar_config.yaml
python src/cost.py configurations/simple_lunar_config.yaml
python src/power.py configurations/simple_lunar_config.yaml
```

Each writes detailed results to `results/<module_name>/`.

---

## Hardware Presets

Defined in `presets.py`:

**Proximity Links**: `x_band_phased_array`, `ka_band_phased_array`

**ISL**: `ka_phased_array`, `optical`

**DTE**: `ka_dte`, `optical_dte`

**PNT**: `gnss_10m`, `gnss_5m`

Each specifies wavelength, transmit power, apertures, noise temp, required Eb/N0, derating factors.

---

## Mars Dust Modeling

Uses MSL weather station data:
- Dust bins in `presets.py` (`MARS_DUST_BINS`) for P25–P99.7
- Lognormal r_eff to r_bar conversion (variance 0.3 for P0-P95, 0.5 for P95-P100)
- Atmospheric losses via Mie scattering for RF and optical proximity links
- No dust effects on ISL or DTE (above atmosphere)

---

## Key Algorithms

**Network Routing**: Widest path (modified Dijkstra) through proximity + ISL graph with dust losses and failure masks

**PNT**: Geometry matrix from visible satellites → GDOP → position error (sigma_range, sigma_U)

**Power**: Peak transmit power × per-payload power + housekeeping

**Cost**: Power → dry mass (linear regression) → wet mass (rocket equation: 1.0 km/s MOI + 0.15 km/s stationkeeping) → volume → launches (Falcon Heavy TMI limits: 16,800 kg, 120 m³)

---

## Monte Carlo Workflow

For each constellation:
1. Sample events (spacecraft/payload failures, dust conditions per timestep)
2. Perturb constellation (disable failed components)
3. Evaluate performance (network, DTE, PNT, cost)
4. Aggregate P0/P50/P100 statistics across samples

---

## Requirements

See [Key Packages](#key-packages) above for installation.

SPICE kernels auto-download on first DTE run (requires internet).

---

## Example Workflow

1. Create config in `configurations/my_config.yaml`
2. Run: `python src/main.py configurations/my_config.yaml`
3. Analyze results in `results/main_runs/trade_study_results_my_config_<timestamp>.csv`
4. Iterate on spacecraft payloads, shell architectures, or MC parameters

---

## Notes

- ISL calculations use multiprocessing and caching (`/tmp/isl_ephem_cache_v1/`)
- Coverage engine shared by network, PNT, and cost modules
- Add new hardware presets in `presets.py`

---

## Citation

If you use this model, please cite **Clayton Lieberman, MIT System Design and Management Thesis, 2026**.
