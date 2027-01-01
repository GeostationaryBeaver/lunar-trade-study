# Decisions from the lunar refactor (2026-12-29 to 2026-12-31)

These cover commits `1c3bfc3..81a286e`. "User" means the user chose or approved it; don't change those without asking. "Agent" means an agent chose it during the refactor and the user has not ruled on it separately.

## Open: do not treat as decided

Under discussion with the user as of 2026-12-31. `TODOS.md` "Next up" has details on most of them.

- How a config should describe arbitrary orbits and initial positions
- What `constellation_id` should contain
- The crash with more than 5 spacecraft types
- Variants mode skipping designs that mix ISL types
- What counts as an invalid design, including studies with no designs
- Whether to set a minimum periapsis

## Orbits

| Decision | Reason | Evidence | Who, when |
|---|---|---|---|
| Halo, cycler and frozen orbits are generated offline as SPICE SPK files plus a manifest. The trade study only reads them, through `ephemeris.get_states` | One place to add an orbit source; no orbit design inside the sweep | `TODOS.md` "Scrapped TODOs" and §5 | User, 12-29 |
| Kepler stays as the backend for tests and simple orbits | It is easy to check independently | `check_geometry.py` agrees to about 1e-7 km | Agent proposed, user approved the plan, 12-29 |
| Three-body and lunar-gravity dynamics will live in a separate `orbit_gen/` directory that writes SPK files. `src/` only reads states. No `CentralBody` class | That class would only have held the Moon's constants. Multi-body motion needs Earth, Moon and often Sun gravity together, which is the generator's job. `src/` may still need Earth's position for geometry, e.g. Earth blocking a cycler's link | `TODOS.md` §5 | User, 12-31. `orbit_gen/` is not built yet |
| Moon GM is 4902.8001184575496 km³/s², `BODY301_GM` in NAIF's `gm_de440.tpc` | Matches the DE440 ephemeris that the generated orbits will use | Replaced poliastro's 4902.79981. Satellites move by at most 0.11 km over one lunar day. To change it, edit `ephemeris.py` and `oracle.py`, then run `geometry/make_reference.py --write`. Saved ISL files refresh themselves, because GM is part of their key | User, 12-31 |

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
| A missing `crosslink_terminals` means 1 | Matches `power.py` | `CROSSLINK_TERMINALS_DEFAULT` | Agent, 12-30 |
| Dust is removed, and a config that enables it stops with an error. A fixed loss margin will replace it | The Moon has no atmosphere to hold dust in the signal path | `93a0cb3`. Ka-band moved by less than 0.001 dB | User, 12-29 to 12-30 |

### Choosing ISLs: connect-first, 3 terminals (user, 12-29)

The rule is in `TODOS.md`, "ISL link selection". It is a modelling stand-in, not standard practice. A fixed +Grid pattern is the usual research baseline. Starlink's real method was not found in the sources checked. The user plans light optimizations later.

Share of timesteps in which the network splits, for the 15-satellite baseline with 200 failure draws, every 100th step:

| Rule | 3 terminals | 2 terminals | Mix of 1, 2 and 3 |
|---|---|---|---|
| Strongest-first | 8.12% | 99.63% | 83.79% |
| In-plane first (only roughly +Grid) | 0.39% | 97.48% | 73.83% |
| Connect-first without repair | 0% | 11.79% | 68.54% |
| **Connect-first with repair (in use)** | **0%** | **0.10%** | **22.43%** |
| Cannot be connected by any rule | 0% | 0% | 17.21% |

- **At 3 terminals, every rule gives the same throughput,** because of the 1 Gbps proximity cap. The choice matters for connectivity, and with fewer terminals.
- **Switching, with no failures and 3 terminals,** in new links per satellite per hour: 11.0 for the current rule, 9.1 strongest-first, 4.6 in-plane, 3.7 for the `sticky` prototype in `link_rules.py`, which keeps existing links first. `sticky` never split the network at 2 or 3 terminals without failures, so it is a good first optimization to try.
- **Limits:** one 3×5 constellation at 500 km. Don't apply these numbers to halo or mixed fleets. The mixed column depends on which random mix is drawn.

## Running and speed

| Decision | Reason | Evidence | Who, when |
|---|---|---|---|
| Evaluation errors stop the run; finished rows are kept | Errors used to score 0%, which looks like a bad design | `2855917` | Agent, 12-30 |
| NumPy by default; Numba for routing and link selection. Not yet implemented | NumPy is enough for most steps; those two loop over graphs | Timings in `README.md` | Agent recommendation, 12-30 |
| Reuse geometry across Monte Carlo samples. Not yet implemented | Failures don't move satellites | `perf/bench.py mc` | Agent recommendation, 12-30 |
| No maximum spanning tree for routing | It only finds the best routes if every link is equally fast both ways. Example, forward/backward: A–B 10/1, B–C 10/1, A–C 2/2. A→C is best through B (10), but C→A is best direct (2), and any tree drops one of the three links. Choosing *which links exist* is a separate step and may use a tree | 2,276 wrong values in a 15-satellite test | Agent, 12-30; explained to the user 12-31 |
| No GPU | PyTorch on the Mac GPU was slower than Numba | 267 ms against 36 ms, pre-refactor test | Agent, 12-30 |

## Traps

- **Orbits below the surface are accepted.** `altitude_km` is semi-major axis minus the Moon's radius, so 500 km with e = 0.7 has a perilune radius of 671 km, inside the Moon. `check_geometry.py` warns about this; `src/` does not. See `TODOS.md`, "Fix before running sweeps".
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

The shares above threshold barely moved: u2u 89.7% to 89.6%, u2d 94.8%, DTE 100%, PNT 0%.

## User preferences

`agent_summary.md` §7 has the main list. Also:

- Small commits that can each be made on their own.
- Show a plan before large edits.
