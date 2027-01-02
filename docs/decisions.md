# Decisions

[Task index](../TODOS.md) · [Reference](reference.md) · [Orbit generation](orbit_generation.md)

Why the model works the way it does. Read the relevant section before changing a modelling choice.

| Status | Meaning |
|---|---|
| **Settled** | The team chose or approved it. Ask before changing it |
| **Placeholder** | In use for now, and meant to be replaced. The link shows the task that replaces it, if there is one |
| **Open** | The code works this way, but the team hasn't ruled on it. Raise it if it matters to your work |

People make these choices, not agents. An agent should lay out the options and recommend one.

## Placeholders

| Placeholder | Value now | Replaced by |
|---|---|---|
| Data-rate caps | 1 Gbps for Ka-band and optical Earth links, 10 Gbps for optical crosslinks | [LINK-05](tasks/comms.md#link-05-lunar-radios-and-a-realistic-link-budget) |
| Surface link hardware | Sized in the Mars study | [LINK-05](tasks/comms.md#link-05-lunar-radios-and-a-realistic-link-budget) |
| Crosslinks per satellite | 3 | No task yet |
| Crosslink type | One type for every satellite. Mixing types is allowed | [LINK-01](tasks/comms.md#link-01-crosslink-selection-next-steps) |
| Earth terminals | Based on LRO and LLCD | [LINK-02](tasks/comms.md#link-02-earth-terminals-final-numbers-and-whether-to-sweep-them) |
| Solar arrays and dry mass | 30 W/kg arrays; the rest is a fit to Mars orbiters | [COST-01](tasks/spacecraft_and_cost.md#cost-01-satellite-buses-read-them-from-configs-and-sweep-them) |
| Δv | 150 m/s for every satellite, no orbit insertion | [COST-01](tasks/spacecraft_and_cost.md#cost-01-satellite-buses-read-them-from-configs-and-sweep-them), [COST-02](tasks/spacecraft_and_cost.md#cost-02-lunar-orbit-insertion-then-cost-calculations) |
| Launch limits | 16,800 kg (to Mars) and 120 m³ (no source) | [COST-03](tasks/spacecraft_and_cost.md#cost-03-deployment-rockets-sweep-them) |
| Ranging errors | From the Mars study | [POSITION-01](tasks/positioning.md#position-01-evaluate-navigation-from-halo-orbits) |
| Requirement values, and 95% availability (pooling all users and times is settled) | See `requirements/lunar.yaml` | [VALID-01](tasks/requirements_and_validation.md#valid-01-requirements-real-values) |
| User radius | 50 km around the site | No task yet |
| Satellite spacing along an orbit (`fill`) | Even in time | No task yet |

## Not decided yet

These are open questions on the tasks. The ones that affect the most work come first.

1. Which measures and limits matter: [VALID-01](tasks/requirements_and_validation.md#valid-01-requirements-real-values)
2. Which tool makes the trajectories: [ORBIT-01](tasks/orbits.md#orbit-01-read-orbits-from-files)
3. What the study means by CPNT, and how relays are navigated: [POSITION-01](tasks/positioning.md#position-01-evaluate-navigation-from-halo-orbits)
4. What "orbits that use the Moon's uneven gravity" means: [ORBIT-05](tasks/orbits.md#orbit-05-orbits-that-use-the-moons-uneven-gravity)
5. Frequency bands, LunaNet conformance, the Earth network, and store-and-forward: [LINK-05](tasks/comms.md#link-05-lunar-radios-and-a-realistic-link-budget), [LINK-06](tasks/comms.md#link-06-earth-link-ground-stations-and-earth-visibility)
6. Sites and users: [SURFACE-01](tasks/surface_and_terrain.md#surface-01-surface-users-bases-rovers-and-several-sites)
7. Imaging requirements: [IMAGE-01](tasks/science_and_imaging.md#image-01-imaging-and-remote-sensing)
8. What "cost" means: [COST-04](tasks/spacecraft_and_cost.md#cost-04-cost-power-and-mass-for-lunar-orbits)
9. Real crosslink types, and whether changing partners costs time: [LINK-01](tasks/comms.md#link-01-crosslink-selection-next-steps)
10. Earth terminal numbers, and whether to sweep them: [LINK-02](tasks/comms.md#link-02-earth-terminals-final-numbers-and-whether-to-sweep-them)
11. Satellite buses and rockets: [COST-01](tasks/spacecraft_and_cost.md#cost-01-satellite-buses-read-them-from-configs-and-sweep-them), [COST-03](tasks/spacecraft_and_cost.md#cost-03-deployment-rockets-sweep-them)
12. Whether a sweep skips a rejected orbit: [BUG-15](tasks/bugs.md#bug-15-one-rejected-orbit-stops-a-whole-sweep)

Also undecided, without a task: a better `fill` method, and how to space satellites on cyclers and other unusual orbits.

## Orbits

| Decision | Reason | Evidence | Status |
|---|---|---|---|
| Halo, cycler and frozen orbits are generated offline as SPICE SPK files plus a manifest. The trade study only reads them, through `ephemeris.get_states` | One place to add an orbit source; no orbit design inside the sweep | [Orbit generation](orbit_generation.md) | Settled |
| Kepler stays as the backend for tests and simple orbits | It is easy to check independently | `check_geometry.py` agrees to about 1e-7 km | Settled |
| Orbit types are pluggable, through `ORBIT_TYPES` in `orbits.py` and `STATE_SOURCES` in `ephemeris.py`. A type that reads files must put a hash of their contents in `state_inputs` | Multi-body orbits should fit without changes elsewhere. The hash stops saved ISL files and labels from being reused after a trajectory file changes | `tests/test_orbit_types.py` runs a made-up non-Kepler type end to end. A one-off check also ran a real SPK file; it is not in the repo | Settled |
| Frozen orbits are ordinary Kepler inputs, with no type of their own | The right elements are all the config needs | **The two-body model keeps every orbit fixed.** It can't show that a frozen orbit is better than an unstable one, or that a low orbit is sensitive to its plane. That needs `orbit_gen/` | Settled |
| Periapsis altitude below 12 km is rejected. From 12 to 20 km it is allowed, but flagged in the output and the CSV | The highest lunar peaks are about 11 km, and LRO flew as low as about 20 km | `MIN_PERIAPSIS_ALT_KM` and `WARN_PERIAPSIS_ALT_KM` in `orbits.py`. Altitude is above the mean radius, 1737.4 km | Settled |
| Three-body and lunar-gravity dynamics will live in a separate `orbit_gen/` directory that writes SPK files. `src/` only reads states. No `CentralBody` class | That class would only have held the Moon's constants. Multi-body motion needs Earth, Moon and often Sun gravity together, which is the generator's job. `src/` may still need Earth's position for geometry, e.g. Earth blocking a cycler's link | [Orbit generation](orbit_generation.md). `orbit_gen/` is not built yet | Settled |
| Moon GM is 4902.8001184575496 km³/s², `BODY301_GM` in NAIF's `gm_de440.tpc` | Matches the DE440 ephemeris that the generated orbits will use | Replaced poliastro's 4902.79981. Satellites move by at most 0.11 km over one lunar day. To change it, edit `ephemeris.py` and `oracle.py`, then run `for_agents/geometry/make_reference.py --write`. Saved ISL files refresh themselves, because GM is part of their key | Settled |

## Constellations and configs

| Decision | Reason | Evidence | Status |
|---|---|---|---|
| Configs name `orbits` and place satellites on them with `shells`. The Walker-style shells format is removed | The study must handle arbitrary orbits, including non-Keplerian ones | The README's Configuration section | Settled |
| Planes are never spread in RAAN unless the config asks for `walker`, which is refused below 150 km periapsis | Low orbits are sensitive to the plane they are in. The sites are near the south pole, and a sweep may contain no Walker shells at all | `WALKER_MIN_PERIAPSIS_ALT_KM` in `fill.py` | Settled |
| A position is a phase: a fraction of one period | It also works for halos and cyclers, which have no true anomaly | `orbits.py` | Open |
| `fill` spaces satellites evenly in time within one plane. **Tentative** | Each satellite passes every point of the orbit at equal intervals, and satellites on an ellipse don't bunch near periapsis. It is a sensible start, not an optimum | To swap it, add a function to `FILL_METHODS` in `fill.py` | Placeholder |
| `walker` spreads planes over 360° of RAAN, or 180° when 360° would put planes nearly on top of each other | On a polar orbit, planes 180° apart coincide | `fill.walker_layout` | Open |
| A shell with any eccentricity above 0 is called non-spherical, in docstrings, output and CSV | It has no single altitude, which matters when reading results | `Shell.is_spherical`. The baseline, at e = 0.001, is non-spherical | Settled |
| `constellation_id` is a readable label plus a hash of the design. The CSV has columns for every shell and as many spacecraft types as needed | Designs that differed only in argument of periapsis or position used to share a label, and more than 5 types crashed the writer | `Constellation.identifier` in `constellation.py` | Open |
| Config mistakes, studies with no designs, and two satellites in one place stop the run | They used to score 0%, or finish with an empty CSV | `tests/test_constellation.py` | Open |
| Nothing about a design is guessed: every spacecraft states its bus and all four payloads, losses are 0 dB or more, and one study may not hold the same design twice. Two differently named variants may | Each of these used to change the scores, or repeat a row, without an error | `tests/test_fix_*.py` | Settled |

## Time and frames

| Decision | Reason | Evidence | Status |
|---|---|---|---|
| One grid for all modules: n = ceil(duration / step), t = `arange(n) * step` | `np.arange(0, n*step, step)` can return the wrong length | Wrong in 888 of 20,000 random cases. Use `ephemeris.time_grid` | Open |
| The element epoch is explicit | Otherwise a slice of the times would restart the orbits at its first instant | Pass `epoch_et` whenever `times_et` may be a slice | Open |
| Elements are measured in `IAU_MOON` axes frozen at the epoch | Orbits need non-rotating axes | Velocity gets the same constant rotation, with no ω × r term. The Moon's pole moves 0.04° in 1 lunar day and 0.49° in 12. That is real motion, not a bug: the axis, tilted about 1.5° from the ecliptic pole, circles it every 18.6 years. Sites follow the moving pole; only the element axes are frozen | Open |
| Site velocity comes from SPICE `sxform` | Includes the full rotation of the Moon-fixed frame | Range rate matches the oracle | Open |
| Earth's direction uses `LT+S` | Gives Earth's apparent position | Same in `for_agents/geometry/oracle.py` | Open |

**Why the Moon-frame fix barely moved the results.** The old code tilted orbits and sites together by the same 22.0°, so they still agreed with each other. Only Earth's direction was inconsistent. Site visibility changed in 0.017% of cells and Earth visibility in 9.9%. Rotating only orbits or only sites would be a real error.

## Visibility and positioning

| Decision | Reason | Evidence | Status |
|---|---|---|---|
| A DTE margin equal to `emin_deg` counts as visible, and a negative `emin_deg` counts as 0 | Earth cannot be used from behind the Moon | `dte_performance._earth_visibility` | Open |
| DTE `emin_deg` is Earth's angle above the Moon's limb, seen from the satellite | The link starts at the satellite | It is not ground elevation, and can exceed 90° | Open |
| Singular PNT geometry reports no fix, and sigma is capped at 1e6 m | Coplanar or co-located satellites could report a false fix of 10 m or even 0 m | `b8035f1`. A PNT value of 1,000,000 m means "no fix" | Open |
| A satellite is an Earth relay only while it can see Earth | A hidden relay cannot pass data on | `2e0e6c9`. Does not change the baseline | Open |

## Links

| Decision | Reason | Evidence | Status |
|---|---|---|---|
| Transmitter supplies power, transmit aperture, wavelength and derating. Receiver supplies aperture, noise temperature, Eb/N0 and photons per bit | The old code used the transmitter's hardware for both ends. Derating is one lumped loss, so taking both would count it twice | `throughput.combine_link_params` | Open |
| The cap is the lower of the two ends, applied after losses | A cap limits the hardware, not the link budget | `throughput.py` | Open |
| Bands must match within 5%, and both directions must work | Different bands cannot talk; a link uses a terminal at each end | `BAND_TOLERANCE` | Open |
| Caps: 1 Gbps for Ka-band and optical DTE, 10 Gbps for optical ISLs | Stop short lunar links from returning Tbps | **Placeholders with no source.** They flatten throughput percentiles | Placeholder → [LINK-05](tasks/comms.md#link-05-lunar-radios-and-a-realistic-link-budget) |
| All satellites use one ISL type for now, and more can be added. Designs that mix types are allowed | The team will supply specifications later. Variants mode used to drop mixed designs without saying so | The recipe is above `CROSSLINK_PRESETS` in `presets.py` | Placeholder → [LINK-01](tasks/comms.md#link-01-crosslink-selection-next-steps) |
| A missing `crosslink_terminals` means 1 | Matches `power.py` | `CROSSLINK_TERMINALS_DEFAULT` | Open |
| Dust is removed, and a config that enables it stops with an error. A fixed loss margin will replace it | The Moon has no atmosphere to hold dust in the signal path | `93a0cb3`. Ka-band moved by less than 0.001 dB | Settled. The margin is still to be chosen → [LINK-04](tasks/comms.md#link-04-fixed-loss-margin-for-surface-terminals) |

### Choosing crosslinks

**Status: settled,** except where noted. Each satellite has at most `crosslink_terminals` crosslinks, 3 for now. The rule is `_update_isl_links` in `network_performance.py`:

1. Hold the current links until one is lost, or until the satellites with working terminals are not all connected.
2. Then choose again, with held links first and the rest in order of how long they will stay in view.
3. Accept links that join separate groups, and swap links if that joins more. Then fill the spare terminals.

A held link that still works is given up only if that leaves fewer separate groups. A connected network matters more than avoiding a switch. **This exception is open.**

**Why:** of three similar rules, it changes links least, and it doesn't need regular orbital planes, so it suits mixed fleets. It is a stand-in, not standard practice. The alternatives and measurements are in [`for_agents/links/choosing_isls.md`](../for_agents/links/choosing_isls.md).

## Hardware, mass and cost

| Decision | Reason | Evidence | Status |
|---|---|---|---|
| The `optical` surface link has no atmospheric loss | It was 5 dB, inherited from Mars. The Moon has no atmosphere | `PROXIMITY_PRESETS` in `presets.py` | Settled |
| Solar arrays are resized for sunlight at the Moon. Only the array share of the dry-mass slope changes | A stand-in until preset buses exist. The inherited fit has arrays sized for Mars, where sunlight is about 2.3 times weaker | 30 W/kg at 1 AU, from NASA's small-spacecraft report. The slope goes from 547 to about 503 kg per kW. The rest of the fit is still to Mars orbiters | Placeholder → [COST-01](tasks/spacecraft_and_cost.md#cost-01-satellite-buses-read-them-from-configs-and-sweep-them) |
| Every satellite carries 150 m/s, and lunar orbit insertion is not modelled | Insertion and cost calculations are later work. Buses will have their own Δv | `DELTA_V_M_S` in `cost.py`. Masses are too low for a satellite that performs its own insertion | Placeholder → [COST-01](tasks/spacecraft_and_cost.md#cost-01-satellite-buses-read-them-from-configs-and-sweep-them), [COST-02](tasks/spacecraft_and_cost.md#cost-02-lunar-orbit-insertion-then-cost-calculations) |
| Earth terminals are sized for the Earth–Moon distance. **Placeholders** | The old ones were sized for Mars, and gave Tbps at the Moon without the cap | `ka_band` is LRO-class: 40 W is from eoPortal, the 0.75 m dish and 18 m ground antenna are not. `optical` is LLCD-class, with losses set to match its 622 Mbps | Placeholder → [LINK-02](tasks/comms.md#link-02-earth-terminals-final-numbers-and-whether-to-sweep-them) |
| Deployment rockets will be swept. Not yet implemented | Several may be available | | Settled → [COST-03](tasks/spacecraft_and_cost.md#cost-03-deployment-rockets-sweep-them) |
| The baseline's users are within 50 km of the site, was 500 km | The team's choice | `ROI` in `simple_lunar_config.yaml` | Placeholder |

## Requirements

| Decision | Reason | Evidence | Status |
|---|---|---|---|
| All requirements live in one YAML file that each config points to | New ones, such as science or instruments, can be added without disturbing the others | `requirements/lunar.yaml`, `src/requirements.py` | Settled |
| It holds only the three inherited requirements. Don't invent others | The values must come from real sources | | Settled. The values are placeholders → [VALID-01](tasks/requirements_and_validation.md#valid-01-requirements-real-values) |
| Each must be met 95% of the time, pooled over all users, time steps and Monte Carlo samples | Pooling matches the older scores, but can hide one badly served user | `score` in `requirements.py` | Placeholder → [VALID-01](tasks/requirements_and_validation.md#valid-01-requirements-real-values) |
| A requirement the model can't evaluate yet is allowed if flagged `not_yet_modelled`, and is reported as "not evaluated" | It can be written down early without being mistaken for a pass | `tests/test_requirements.py` | Settled |
| Benchmarks cover one week of simulated time, and check correctness rather than speed | They should catch code errors and wrong physics. Comparing designs comes later | [VALID-02](tasks/requirements_and_validation.md#valid-02-benchmarks-catch-code-errors-and-check-the-physics) | Settled |

## Inherited code

| Decision | Reason | Evidence | Status |
|---|---|---|---|
| `widest_path_dte.py` is refactored for the Moon, not retired or deleted | It can grow to cover many kinds of satellites that talk to Earth | `tests/test_relay_to_earth.py` | Settled |
| It keeps its own path search, with at most 6 relays, was 4. `--max-relays` changes it, and every result shows it | Avoids needlessly long routes. At 3 terminals, 6 relays missed the best rate in 0.07% of searches with failures, against 2.6% for 4 | `tests/test_widest_path.py`. Slower duplicate routes are dropped, which never changes the answer | Settled |
| It redraws failures at every time step. `main.py` keeps one draw per sample | It shows the chance of a rate at one moment. Links are chosen before failures, which usually understates rates | `run_mc_timestep` | Settled |
| It reports results per satellite. Dedicated relays come later | There are no halo orbits yet. Across a whole fleet, relays can never beat the best direct link, so one number would hide them | [LINK-03](tasks/comms.md#link-03-relay-paths-to-earth-next-steps) | Settled |
| Its 5 degree Sun rule applies to optical hops only | Sunlight swamps an optical receiver. Radio is affected far less. Not sourced | `HopRates` in `widest_path_dte.py` | Settled |
| The unused Sun–Mars relay functions and `_los_mask_spherical` are deleted | Nothing used them, and git keeps them | `git show f9aa19d:src/widest_path_dte.py` and `git show f9aa19d:src/dte_performance.py` | Settled |
| Update `run_meliora_phases.bat` and `run_awake.py` for the lunar study, but not until the project is mature, like `plot/` | `run_awake.py` should detect Mac or Windows and run the matching version | [TOOL-03](tasks/tooling_and_plots.md#tool-03-keep-awake-launcher) | Settled |
| Leave `plot/` alone until near the end, and leave the unused `wrap_phase` import | `plot/` gets one refactor; the import may be used later | [TOOL-02](tasks/tooling_and_plots.md#tool-02-refactor-plot), [TOOL-01](tasks/tooling_and_plots.md#tool-01-code-tidying) | Settled |

## Running and speed

| Decision | Reason | Evidence | Status |
|---|---|---|---|
| Evaluation errors stop the run; finished rows are kept | Errors used to score 0%, which looks like a bad design | `2855917` | Open |
| NumPy by default; Numba for routing and link selection. Not yet implemented | NumPy is enough for most steps; those two loop over graphs | Timings in [`for_agents/perf/`](../for_agents/perf/README.md) | Open |
| Reuse geometry across Monte Carlo samples. Not yet implemented | Failures don't move satellites | `for_agents/perf/bench.py mc` | Open |
| No maximum spanning tree for routing | It only finds the best routes if every link is equally fast both ways. Example, forward/backward: A–B 10/1, B–C 10/1, A–C 2/2. A→C is best through B (10), but C→A is best direct (2), and any tree drops one of the three links. Choosing *which links exist* is a separate step and may use a tree | 2,276 wrong values in a 15-satellite test | Open |
| No GPU | PyTorch on the Mac GPU was slower than Numba | 267 ms against 36 ms, pre-refactor test | Open |
