# Decisions from the lunar refactor (2026-12-29 to 2027-01-01)

These cover commits `1c3bfc3..f2c6802`. "User" means the user chose or approved it; don't change those without asking. "Agent" means an agent chose it during the refactor and the user has not ruled on it separately.

## Open: do not treat as decided

As of 2027-01-01. `TODOS.md` §7 lists the larger study decisions, such as figures of merit and sites.

- Specifications for the real ISL types, which the user will supply
- Whether and how to charge a setup delay when an ISL changes
- A better `fill` method, and how to space satellites on cyclers and other unusual orbits
- Whether a sweep should skip a rejected orbit instead of stopping
- Final numbers for the Earth terminals, and whether terminals are swept
- The preset satellite buses, each with its own solar array and Δv
- Which rockets to sweep over

## Orbits

| Decision | Reason | Evidence | Who, when |
|---|---|---|---|
| Halo, cycler and frozen orbits are generated offline as SPICE SPK files plus a manifest. The trade study only reads them, through `ephemeris.get_states` | One place to add an orbit source; no orbit design inside the sweep | `TODOS.md` "Scrapped TODOs" and §5 | User, 12-29 |
| Kepler stays as the backend for tests and simple orbits | It is easy to check independently | `check_geometry.py` agrees to about 1e-7 km | Agent proposed, user approved the plan, 12-29 |
| Orbit types are pluggable, through `ORBIT_TYPES` in `orbits.py` and `STATE_SOURCES` in `ephemeris.py`. A type that reads files must put a hash of their contents in `state_inputs` | The user wants multi-body orbits to fit without changes elsewhere. The hash stops saved ISL files and labels from being reused after a trajectory file changes | `tests/test_orbit_types.py` runs a made-up non-Kepler type end to end. A one-off check also ran a real SPK file; it is not in the repo | User's goal, agent's design, 12-31 |
| Frozen orbits are ordinary Kepler inputs, with no type of their own | The right elements are all the config needs | **The two-body model keeps every orbit fixed.** It can't show that a frozen orbit is better than an unstable one, or that a low orbit is sensitive to its plane. That needs `orbit_gen/` | User, 12-31 |
| Periapsis altitude below 12 km is rejected. From 12 to 20 km it is allowed, but flagged in the output and the CSV | The highest lunar peaks are about 11 km, and LRO flew as low as about 20 km | `MIN_PERIAPSIS_ALT_KM` and `WARN_PERIAPSIS_ALT_KM` in `orbits.py`. Altitude is above the mean radius, 1737.4 km | User, 12-31 |
| Three-body and lunar-gravity dynamics will live in a separate `orbit_gen/` directory that writes SPK files. `src/` only reads states. No `CentralBody` class | That class would only have held the Moon's constants. Multi-body motion needs Earth, Moon and often Sun gravity together, which is the generator's job. `src/` may still need Earth's position for geometry, e.g. Earth blocking a cycler's link | `TODOS.md` §5 | User, 12-31. `orbit_gen/` is not built yet |
| Moon GM is 4902.8001184575496 km³/s², `BODY301_GM` in NAIF's `gm_de440.tpc` | Matches the DE440 ephemeris that the generated orbits will use | Replaced poliastro's 4902.79981. Satellites move by at most 0.11 km over one lunar day. To change it, edit `ephemeris.py` and `oracle.py`, then run `geometry/make_reference.py --write`. Saved ISL files refresh themselves, because GM is part of their key | User, 12-31 |

## Constellations and configs

| Decision | Reason | Evidence | Who, when |
|---|---|---|---|
| Configs name `orbits` and place satellites on them with `shells`. The Walker-style shells format is removed | The study must handle arbitrary orbits, including non-Keplerian ones | `agent_summary.md` §4.3 | User, 12-31 |
| Planes are never spread in RAAN unless the config asks for `walker`, which is refused below 150 km periapsis | Low orbits are sensitive to the plane they are in. The user's sites are near the south pole, and a sweep may contain no Walker shells at all | `WALKER_MIN_PERIAPSIS_ALT_KM` in `fill.py` | User, 12-31 |
| A position is a phase: a fraction of one period | It also works for halos and cyclers, which have no true anomaly | `orbits.py` | Agent, 12-31 |
| `fill` spaces satellites evenly in time within one plane. **Tentative** | Each satellite passes every point of the orbit at equal intervals, and satellites on an ellipse don't bunch near periapsis. It is a sensible start, not an optimum | To swap it, add a function to `FILL_METHODS` in `fill.py` | User asked for a tentative method; agent chose this one, 12-31 |
| `walker` spreads planes over 360° of RAAN, or 180° when 360° would put planes nearly on top of each other | On a polar orbit, planes 180° apart coincide | `fill.walker_layout` | Agent, 12-31 |
| A shell with any eccentricity above 0 is called non-spherical, in docstrings, output and CSV | It has no single altitude, which matters when reading results | `Shell.is_spherical`. The baseline, at e = 0.001, is non-spherical | User, 12-31 |
| `constellation_id` is a readable label plus a hash of the design. The CSV has columns for every shell and as many spacecraft types as needed | Designs that differed only in argument of periapsis or position used to share a label, and more than 5 types crashed the writer | `agent_summary.md` §4.4 | Agent, 12-31 |
| Config mistakes, studies with no designs, and two satellites in one place stop the run | They used to score 0%, or finish with an empty CSV | `tests/test_constellation.py` | Agent, 12-31 |
| Nothing about a design is guessed: every spacecraft states its bus and all four payloads, losses are 0 dB or more, and one study may not hold the same design twice. Two differently named variants may | Each of these used to change the scores, or repeat a row, without an error | `tests/test_fix_*.py` | User asked for the fixes; agent set the rules, 12-31 |

## Time and frames

| Decision | Reason | Evidence | Who, when |
|---|---|---|---|
| One grid for all modules: n = ceil(duration / step), t = `arange(n) * step` | `np.arange(0, n*step, step)` can return the wrong length | Wrong in 888 of 20,000 random cases. Use `ephemeris.time_grid` | Agent, 12-30 |
| The element epoch is explicit | Otherwise a slice of the times would restart the orbits at its first instant | Pass `epoch_et` whenever `times_et` may be a slice | Agent, 12-30 |
| Elements are measured in `IAU_MOON` axes frozen at the epoch | Orbits need non-rotating axes | Velocity gets the same constant rotation, with no ω × r term. The Moon's pole moves 0.04° in 1 lunar day and 0.49° in 12. That is real motion, not a bug: the axis, tilted about 1.5° from the ecliptic pole, circles it every 18.6 years. Sites follow the moving pole; only the element axes are frozen | Agent, 12-30; explained to the user 12-31 |
| Site velocity comes from SPICE `sxform` | Includes the full rotation of the Moon-fixed frame | Range rate matches the oracle | Agent, 12-30 |
| Earth's direction uses `LT+S` | Gives Earth's apparent position | Same in `geometry/oracle.py` | Agent, 12-30 |

**Why the Moon-frame fix barely moved the results.** The old code tilted orbits and sites together by the same 22.0°, so they still agreed with each other. Only Earth's direction was inconsistent. Site visibility changed in 0.017% of cells and Earth visibility in 9.9%. Rotating only orbits or only sites would be a real error.

## Visibility and positioning

| Decision | Reason | Evidence | Who, when |
|---|---|---|---|
| A DTE margin equal to `emin_deg` counts as visible, and a negative `emin_deg` counts as 0 | Earth cannot be used from behind the Moon | `dte_performance._earth_visibility` | Agent, 12-30 |
| DTE `emin_deg` is Earth's angle above the Moon's limb, seen from the satellite | The link starts at the satellite | It is not ground elevation, and can exceed 90° | Agent, 12-30 |
| Singular PNT geometry reports no fix, and sigma is capped at 1e6 m | Coplanar or co-located satellites could report a false fix of 10 m or even 0 m | `b8035f1`. A PNT value of 1,000,000 m means "no fix" | Agent, 12-30 |
| A satellite is an Earth relay only while it can see Earth | A hidden relay cannot pass data on | `2e0e6c9`. Does not change the baseline | Agent, 12-30 |

## Links

| Decision | Reason | Evidence | Who, when |
|---|---|---|---|
| Transmitter supplies power, transmit aperture, wavelength and derating. Receiver supplies aperture, noise temperature, Eb/N0 and photons per bit | The old code used the transmitter's hardware for both ends. Derating is one lumped loss, so taking both would count it twice | `throughput.combine_link_params` | Agent, 12-30 |
| The cap is the lower of the two ends, applied after losses | A cap limits the hardware, not the link budget | `throughput.py` | Agent, 12-30 |
| Bands must match within 5%, and both directions must work | Different bands cannot talk; a link uses a terminal at each end | `BAND_TOLERANCE` | Agent, 12-30 |
| Caps: 1 Gbps for Ka-band and optical DTE, 10 Gbps for optical ISLs | Stop short lunar links from returning Tbps | **Placeholders with no source.** They flatten throughput percentiles; see `TODOS.md` | User approved, by 12-30 |
| All satellites use one ISL type for now, and more can be added. Designs that mix types are allowed | The user will supply specifications later. Variants mode used to drop mixed designs without saying so | The recipe is above `CROSSLINK_PRESETS` in `presets.py` | User, 12-31 |
| A missing `crosslink_terminals` means 1 | Matches `power.py` | `CROSSLINK_TERMINALS_DEFAULT` | Agent, 12-30 |
| Dust is removed, and a config that enables it stops with an error. A fixed loss margin will replace it | The Moon has no atmosphere to hold dust in the signal path | `93a0cb3`. Ka-band moved by less than 0.001 dB | User, 12-29 to 12-30 |

### Choosing ISLs: keep until break, longest-lasting first (user, 12-31)

Each satellite has at most `crosslink_terminals` ISLs, 3 for now (user, 12-29). The rule is `_update_isl_links` in `network_performance.py`:

1. Hold the current links until one is lost, or until the satellites with working terminals are not all connected.
2. Then choose again, with held links first and the rest in order of how long they will stay in view.
3. Accept links that join separate groups, and swap links if that joins more. Then fill the spare terminals.

A held link that still works is given up only if that leaves fewer separate groups. This exception is an agent's choice (12-31), made because a connected network matters more than avoiding a switch. The user has been told but has not ruled on it.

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

- **Scores don't change yet.** Repointing is still instant and free, and the 1 Gbps proximity cap hides speed differences at 3 terminals. A setup delay is the natural next step.
- **Trade-off of A with scarce terminals:** it gives slightly less user-to-user availability than B or C: 84.9% against 85.5% with 1 terminal each and no failures, and 85.55% against 85.63% with a random mix of 1 to 3 and 200 failure draws. With 2 or 3 each, all are equal. Those were measured with users 500 km from the site. At 50 km, A, B and C tie in every case.
- **No scheme guarantees connectivity.** A swap can also separate two satellites that were joined, if that leaves fewer groups overall.
- **Limits:** the baseline is one 3×5 constellation. Rules that hold links are only approximate when sampled every 100th step. The mixed-terminal column depends on the random mix. Nothing here was tested on halos.
- **Standing:** this is a modelling stand-in, not standard practice. A fixed +Grid is the usual research baseline. Starlink's real method was not found.
- **Sources.** No paper tests exactly A.
  - [2503.18340](https://arxiv.org/abs/2503.18340): planned link schedules for cislunar networks.
  - [2501.13280](https://arxiv.org/abs/2501.13280): trades capacity and latency against link changes.
  - [2604.15528](https://arxiv.org/abs/2604.15528): mainly about the number of hops, but compares links that stay feasible for longer.
  - [2511.16063](https://arxiv.org/abs/2511.16063): acquisition delays, modelled at 30–60 s in low Earth orbit.

## Hardware, mass and cost

| Decision | Reason | Evidence | Who, when |
|---|---|---|---|
| The `optical` surface link has no atmospheric loss | It was 5 dB, inherited from Mars. The Moon has no atmosphere | `PROXIMITY_PRESETS` in `presets.py` | User, 2027-01-01 |
| Solar arrays are resized for sunlight at the Moon. Only the array share of the dry-mass slope changes | A stand-in until preset buses exist. The inherited fit has arrays sized for Mars, where sunlight is about 2.3 times weaker | 30 W/kg at 1 AU, from NASA's small-spacecraft report. The slope goes from 547 to about 503 kg per kW. The rest of the fit is still to Mars orbiters | User asked for it; agent chose the method and 30 W/kg, 2027-01-01 |
| Every satellite carries 150 m/s, and lunar orbit insertion is not modelled | Insertion and cost calculations are later work. Buses will have their own Δv | `DELTA_V_M_S` in `cost.py`. Masses are too low for a satellite that performs its own insertion | User, 2027-01-01 |
| Earth terminals are sized for the Earth–Moon distance. **Placeholders** | The old ones were sized for Mars, and gave Tbps at the Moon without the cap | `ka_band` is LRO-class: 40 W is from eoPortal, the 0.75 m dish and 18 m ground antenna are not. `optical` is LLCD-class, with losses set to match its 622 Mbps | User asked for it; agent chose the numbers, 2027-01-01 |
| Deployment rockets will be swept. Not yet implemented | Several may be available | `TODOS.md` "Deployment rockets" | User, 2027-01-01 |
| The baseline's users are within 50 km of the site, was 500 km | The user's choice | `ROI` in `simple_lunar_config.yaml` | User, 2027-01-01 |

## Requirements

| Decision | Reason | Evidence | Who, when |
|---|---|---|---|
| All requirements live in one YAML file that each config points to | New ones, such as science or instruments, can be added without disturbing the others | `requirements/lunar.yaml`, `src/requirements.py` | User, 12-31; plan approved 2027-01-01 |
| It holds only the three inherited requirements. Don't invent others | The user's rule. All values are placeholders until sourced | `TODOS.md` "Requirements" | User, 12-31 |
| Each must be met 95% of the time, pooled over all users, time steps and Monte Carlo samples | 95% is the user's placeholder. Pooling matches the older scores, but can hide one badly served user | `score` in `requirements.py` | User, 12-31 and 2027-01-01 |
| A requirement the model can't evaluate yet is allowed if flagged `not_yet_modelled`, and is reported as "not evaluated" | It can be written down early without being mistaken for a pass | `tests/test_requirements.py` | Plan approved by the user, 2027-01-01 |

## Inherited code

| Decision | Reason | Evidence | Who, when |
|---|---|---|---|
| `widest_path_dte.py` is refactored for the Moon, not retired or deleted | It can grow to cover many kinds of satellites that talk to Earth | `tests/test_relay_to_earth.py` | User, 2027-01-01. Replaces an earlier plan to retire it |
| It keeps its own path search, with at most 6 relays, was 4. `--max-relays` changes it, and every result shows it | Avoids needlessly long routes. At 3 terminals, 6 relays missed the best rate in 0.07% of searches with failures, against 2.6% for 4 | `tests/test_widest_path.py`. Slower duplicate routes are dropped, which never changes the answer | User, 2027-01-01 |
| It redraws failures at every time step. `main.py` keeps one draw per sample | It shows the chance of a rate at one moment. Links are chosen before failures, which usually understates rates | `run_mc_timestep` | User, 2027-01-01 |
| It reports results per satellite. Dedicated relays come later | There are no halo orbits yet. Across a whole fleet, relays can never beat the best direct link, so one number would hide them | `TODOS.md` "Relay paths to Earth" | User, 2027-01-01 |
| Its 5 degree Sun rule applies to optical hops only | Sunlight swamps an optical receiver. Radio is affected far less. Not sourced | `HopRates` in `widest_path_dte.py` | Plan approved by the user, 2027-01-01 |
| The unused Sun–Mars relay functions and `_los_mask_spherical` are deleted | Nothing used them, and git keeps them | `git show f9aa19d:src/widest_path_dte.py` and `git show f9aa19d:src/dte_performance.py` | User, 2027-01-01 |
| Update `run_meliora_phases.bat` and `run_awake.py` for the lunar study, but not until the project is mature, like `plot/` | `run_awake.py` should detect Mac or Windows and run the matching version | `TODOS.md` "Keep-awake launcher" | User, 2027-01-01 |
| Leave `plot/` alone until near the end, and leave the unused `wrap_phase` import | `plot/` gets one refactor; the import may be used later | `TODOS.md` "Fix before running sweeps" and "Known bugs" | User, 12-31 and 2027-01-01 |

## Running and speed

| Decision | Reason | Evidence | Who, when |
|---|---|---|---|
| Evaluation errors stop the run; finished rows are kept | Errors used to score 0%, which looks like a bad design | `2855917` | Agent, 12-30 |
| NumPy by default; Numba for routing and link selection. Not yet implemented | NumPy is enough for most steps; those two loop over graphs | Timings in `README.md` | Agent recommendation, 12-30 |
| Reuse geometry across Monte Carlo samples. Not yet implemented | Failures don't move satellites | `perf/bench.py mc` | Agent recommendation, 12-30 |
| No maximum spanning tree for routing | It only finds the best routes if every link is equally fast both ways. Example, forward/backward: A–B 10/1, B–C 10/1, A–C 2/2. A→C is best through B (10), but C→A is best direct (2), and any tree drops one of the three links. Choosing *which links exist* is a separate step and may use a tree | 2,276 wrong values in a 15-satellite test | Agent, 12-30; explained to the user 12-31 |
| No GPU | PyTorch on the Mac GPU was slower than Numba | 267 ms against 36 ms, pre-refactor test | Agent, 12-30 |

## Traps

- **Periapsis limits apply to configs only.** `ephemeris.get_states` accepts any bound orbit, even one below the surface.
- **`altitude_km` in satellite dicts is the semi-major axis minus the Moon's radius.** It is the real altitude only for a circular orbit.
- **Old and new results can't be matched by `constellation_id`,** because its format changed.
- **Duty factors change average power only,** not mass or launches.

## How the baseline moved

`simple_lunar_config.yaml` at each commit: 15 satellites, 1 lunar day, 200 s steps, no Monte Carlo. Commits not listed changed none of these values.

| Commit | u2u P50 (Mbps) | u2d P50 (Mbps) | DTE P50 (Mbps) | PNT P50 (m) | Wet mass (kg) | Launches |
|---|---|---|---|---|---|---|
| `1c3bfc3` start | 37,780.72 | 55,150.43 | 503.50 | 56.85 | 4,365 | 0.41 |
| `93a0cb3` dust removed | 37,784.22 | 55,154.06 | 503.50 | 56.85 | 4,365 | 0.41 |
| `87089f7` shared epoch and grid | 37,784.22 | 55,154.06 | 503.52 | 56.85 | 4,365 | 0.41 |
| `8b7a200` lunar axes | 37,756.36 | 55,126.23 | 503.52 | 55.84 | 4,365 | 0.41 |
| `8f58a45` PNT axes per user and step | 37,756.36 | 55,126.23 | 503.52 | 51.11 | 4,365 | 0.41 |
| `e1407b4` DTE range per satellite | 37,756.36 | 55,126.23 | 508.61 | 51.11 | 4,365 | 0.41 |
| `765a88b` rate caps | 1,000 | 1,000 | 508.61 | 51.11 | 4,365 | 0.41 |
| `018e384` 1 to 3 ISL terminals | 1,000 | 1,000 | 508.61 | 51.11 | 4,711 | 0.43 |
| NAIF's Moon GM (12-31) | 1,000 | 1,000 | 508.61 | 51.09 | 4,711 | 0.43 |
| `22a617b` new config format, held ISLs | 1,000 | 1,000 | 508.61 | 51.09 | 4,711 | 0.43 |
| `1fd0004` solar arrays resized | 1,000 | 1,000 | 508.61 | 51.09 | 4,559 | 0.42 |
| `1876655` 150 m/s, no insertion | 1,000 | 1,000 | 508.61 | 51.09 | 3,315 | 0.34 |
| `74ee85a` Earth terminals resized | 1,000 | 1,000 | 508.61 | 51.09 | 3,315 | 0.34 |
| `d174c94` users within 50 km | 1,000 | 1,000 | 508.61 | 67.44 | 3,315 | 0.34 |

The shares above threshold barely moved up to `22a617b`: u2u 89.7% to 89.6%, u2d 94.8%, DTE 100%, PNT 0%. Moving the users to within 50 km raised u2u and u2d to 100%; the other changes of 2027-01-01 did not affect them. Taken alone, dropping insertion gives 3,425 kg and 0.35 launches.

## User preferences

`agent_summary.md` §7 has the main list. Also:

- Small commits that can each be made on their own.
- Show a plan before large edits.
