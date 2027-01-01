# TODOs: Adapting `mars-satellite-model` for a Lunar Trade Study

**Open work comes first. Finished and scrapped work is at the bottom,** under "Completed and scrapped", to be trimmed once the refactor is done.

Read [`agent_summary.md`](agent_summary.md) first for the current code. Settled choices and open questions are in [`for_agents/DECISIONS.md`](for_agents/DECISIONS.md). Other files cite section and item numbers here, so don't renumber them. §3 and §4 item 1 are finished, so they are at the bottom under their old numbers.

## Left from the Mars version

What still has to change before the repo is fully lunar (audited 2027-01-01, then updated the same day). New lunar features, such as halo orbits, terrain and imaging, are in §4.

**These change results:**

| What | Where | Used by the baseline? | What to do |
|---|---|---|---|
| Dry mass is still fitted to Mars orbiters. The solar-array share was resized for sunlight at the Moon on 2027-01-01, as a stand-in | `DRY_MASS_*` in `presets.py` | Yes | Real buses, each with its own array; see "Satellite buses" |
| The launch limits of 16,800 kg and 120 m³ are for one rocket, and the mass limit is for a Mars transfer | `LV_*` in `cost.py` | Yes, the volume limit. It sets the launch count (0.34, against 0.20 by mass) | Sweep over rockets; see "Deployment rockets" |
| `ka_band` proximity link is sized from Mars relay studies at 19,500 km | `PROXIMITY_PRESETS` in `presets.py` | Yes | Lunar terminals with sourced rate caps (§4 item 5) |
| PNT error values come from the Mars study | `PNT_PRESETS` in `presets.py` | Yes | Lunar error budget (§4 item 10b) |
| Requirement values are inherited | `requirements/lunar.yaml` | Yes | See "Requirements" below |
| `optical` proximity link has a laser sized for 17,000 km | `presets.py` | No | Resize (§4 item 5) |
| No replacement for the removed dust model. A simple fixed loss margin is wanted, e.g. for dust settling on surface terminals. `prox_losses` already accepts a fixed dB value | The config | No | Choose a value |

**These don't change results, but are still Mars code:**

| What | Where | What to do |
|---|---|---|
| Sun–Mars relay study. Its results are wrong today: its occultation checks use the Moon's radius | `src/widest_path_dte.py`, `plot/plot_lagrange_geometry.py` | **Refactor for lunar use; do not retire or delete** (user's choice). See "Relay paths to Earth". The plot script waits for the `plot/` refactor |
| Orbit classes, labels and axes from the Mars study | `plot/` | Refactor near the end; see "Fix before running sweeps" |
| Windows launcher for a MELIORA run. Its config moved to `meliora-reference/` and no longer loads | `run_meliora_phases.bat` | **Update it to run the lunar trade study, once the project is mature** (user's choice) |
| Keeps the computer awake during a run, but only on Windows | `src/run_awake.py` | Refactor for the lunar trade study, once the project is mature; see "Keep-awake launcher" |
| Check that rejects configs with dust enabled | `reject_enabled_dust` in `constellation.py`, used in `monte_carlo.py` | Optional: remove at the end, with its tests |
| The original README and the MELIORA configs | `README.md` below "PREVIOUS README", `configurations/meliora-reference/` | **Leave alone** (user's choice). The README gets an overhaul at the end |

### Next up

#### Satellite buses: read from configs and sweep (C)
*(Requested by the user 2027-01-01. Not started.)* The user expects to have a set of preset buses, each with its own solar array and Δv.

- **Describe each real bus** in `presets.py`: solar array size, available Δv, and dry mass. Today's buses (`BUS_SPECS`) hold only a payload power share and a power limit.
- **Change how config files are read,** in `constellation.py`, so a study can sweep over buses. `bus` takes one name per spacecraft today. The workaround is one spacecraft entry per bus, listed in a shell's `spacecraft` (sweep mode) or in `spacecraft_sweep` (variants mode).
- **Use those values in `power.py` and `cost.py`,** in place of the dry-mass fit and the flat Δv. Check that each bus can power its payloads. `bus: auto` needs a new rule.
- **Until then:** arrays are resized for sunlight at the Moon, assuming 30 W/kg, and every satellite has 150 m/s. Dry mass is the same for every bus with the same total power.

#### Lunar orbit insertion and costs (C)
*(Requested by the user 2027-01-01. Not for this branch.)*

- **Model insertion into lunar orbit.** It is left out today, so masses are too low for any satellite that performs its own insertion.
- **Then set up the cost calculations.** The approach and open questions are in §4 item 9.

#### Deployment rockets: sweep (C)
*(Requested by the user 2027-01-01. Not started.)*

- **Sweep over the rockets available for deployment,** in place of the single Falcon-Heavy-class limit in `cost.py`. Each needs a sourced mass capacity to the Moon and a fairing volume.
- **Unknowns:** which rockets; whether one delivers to a transfer orbit or to the final orbit; whether planes can share a launch.

#### Earth terminals: final numbers, and whether to sweep (C)
*(Requested by the user 2027-01-01.)* The presets in `DTE_PRESETS` are now sized for the Earth–Moon distance, but they are placeholders. The user still has to decide:

- **(a) Which finer numbers to use:** power, dish or telescope size, ground station, losses and rate caps.
  - `ka_band` is LRO-class. Its 40 W is from eoPortal, but its 0.75 m dish and 18 m ground antenna are not checked.
  - `optical` is LLCD-class, with its losses set so that it gives LLCD's 622 Mbps.
  - `optical_100` is the same terminal at 0.113 W, for 125 Mbps at the greatest distance.
  - `ka_lunar_dte`, used by the baseline, was already sized for the Moon and did not change.
- **(b) Whether terminals are themselves swept.** They can be today only by defining one spacecraft per terminal, then listing them in a shell's `spacecraft` (sweep mode) or in `spacecraft_sweep` (variants mode).

#### Relay paths to Earth: refactor the Sun–Mars code (C H)
*(User's direction, 2027-01-01. Not started.)* Refactor `widest_path_dte.py` for lunar use, rather than retiring or deleting it. It should cover many kinds of satellites that may communicate with Earth.

- **Reuse:** the best-path search over relay hops, Sun-exclusion checks, blockage checks on each hop, and node failures.
- **Replace:** the fixed list of eight nodes, the Mars hubs, the Sun–Mars timing, the 76 cm / 63 W terminals, and the L4/L5 placement, which has no L1 or L2.
- **Read positions from `ephemeris.get_states`,** so any orbit type works, including halos once they exist.
- **Fixes needed:** blockage uses the Moon's radius around Mars's position. It should test the Moon around the Moon's own position, and Earth too.
- **This would supply the missing user-to-Earth result.** The main model stops at a relay that can see Earth. Decide whether to share the routing in `network_performance.py` or keep a separate tool.

#### Keep-awake launcher (C)
*(Requested by the user 2027-01-01. **Wait until the project is mature, like `plot/`.**)* `src/run_awake.py` stops the computer from sleeping while `main.py` runs, but it only works on Windows.

- **Refactor it for the lunar trade study.**
- **Detect whether the user is on a Mac or Windows,** then run that platform's equivalent. The Windows part exists (`SetThreadExecutionState`). On a Mac, the built-in `caffeinate` command is the likely choice.
- **Then update `run_meliora_phases.bat`,** which calls it, to run the lunar trade study.

#### Speed: arrays, geometry reuse, then Numba
Timings, prototypes and the equivalence check are in [`for_agents/README.md`](for_agents/README.md). A prototype cuts a 15-satellite Monte Carlo sample from 6.29 s to 17 ms, including link selection, once geometry is computed.

Share of a 3-sample Monte Carlo run at 15 satellites, with the ISL file already saved: visibility 40%, ISL capacity 19%, PNT 12%, routing 6.6%, link selection 6.2%, DTE rates 5%. Work in this order:

1. **Visibility.** Return arrays instead of a dict per visible satellite. The rest depends on this. Network and PNT each compute it again in every sample.
2. **Geometry reuse.** Compute geometry once per constellation and reuse it for every sample, because failures don't move satellites. Link selection must still rerun.
3. **ISL capacity, then PNT, then DTE rates,** in chunked NumPy. A full (T, S, S) float64 array is 1 GB at 80k steps and 40 satellites. Convert the ISL pair check too: it is slow on the first run, before the ISL file exists.
4. **Link selection, then routing,** in Numba. Links are held from step to step, so the steps of one sample must run in order. Routing is one array-based Dijkstra per source user. Do not use a maximum spanning tree for routing: it needs symmetric capacities. Add `numba` to `requirements.txt`.
5. **Processes across constellations,** only if sweeps are still slow.

Run `for_agents/perf/bench.py check` after each step.

#### Requirements: real values (C H)
*(The single file exists: `requirements/lunar.yaml`. It explains how to add a requirement.)*

- **Replace the placeholder requirements with real, sourced ones.** Every current value is a placeholder. Keep them as they are until real ones exist (sources to check: §7 item 1).

  | Requirement | Now | MELIORA configs |
  |---|---|---|
  | `COMM-01` User data rate | 10 Mbps | 10 Mbps |
  | `COMM-02` Direct-to-Earth rate | 10 Mbps | 100 Mbps |
  | `PNT-01` Position accuracy | 10 m | 10 m |

  - Each must be met 95% of the time. That is the user's placeholder; MELIORA set none.
  - **Don't invent requirements.** Other ideas may be added to the file as comments.
- **Optional: score the worst-served user.** The 95% pools all users, so it can hide one who is badly served.
- **Later, if useful:** save the time-by-time results, so designs can be scored against new targets without a full rerun.

#### Benchmarks: catch code errors and check the physics
*(Planned with the user 2026-12-31. Not started.)* The goal is physical correctness and not breaking the code, not performance. Comparing designs comes later. Runs cover one week of simulated time.

The current baseline only shows whether a code change altered the results. It assumes a point-mass Moon, so higher-fidelity propagators will change its results for good reasons.

1. **Software check.** Keep the current 15-satellite Kepler design, shortened to a week. Its expected results will need resetting once. Halve the time step once, to show that the results hold.
2. **Physics checks,** for each new propagator, in this order:
   - *Extra forces off,* against the exact Kepler solution. This catches mistakes in the integrator, units, axes and time steps.
   - *All forces on,* against a trusted trajectory. This catches mistakes in the forces. LRO's SPICE files are a good candidate, because they come from tracking the real spacecraft. Use a stretch without engine burns, and agree an error limit first.
3. **Reference designs,** to catch unexpected changes: a small elliptical relay constellation, an NRHO relay, and a mix of low and elliptical orbits. The NRHO needs the orbit generator (§5).

**A week is too short** to show that an orbit stays stable, or to compare designs fairly: it covers about one NRHO period and a quarter turn of the Moon. Use a month or more for those.

#### ISL link selection: next steps (C)
The rule in use, the schemes compared and the measurements are in [`for_agents/DECISIONS.md`](for_agents/DECISIONS.md), "Choosing ISLs".

- **Charge a setup delay** when a satellite changes partners. This is the natural next step: repointing is instant and free today, so holding links doesn't change scores yet.
- **Add the real ISL types** once the user supplies specifications. The recipe is above `CROSSLINK_PRESETS` in `presets.py`.
- **Compare with planned link schedules** (contact plan design) for mixed halo and low-orbit fleets, and with a fixed +Grid for regular low planes.
- **Speed:** with 1 terminal per satellite, selection is slow at 40 or more satellites: about 13 ms per timestep at 40, or 2.5 minutes per lunar day at 200 s steps. With 2 or 3 terminals it took under 0.1 ms.
- **Unknowns:** slew and acquisition times for the chosen terminals; whether all terminals should be powered continuously, as `power.py` assumes.

#### Fix before running sweeps
Problems that were fixed are under "Completed and scrapped". Still open:

- **`plot/` must be refactored to read new results correctly. Saved for near the end of this repo's development (user's choice; §6, step 5).** Until then, don't use these scripts on new results: they misread them without an error. They parse the old `constellation_id` text. For example, `classify_archetypes.py` calls the baseline "Sync Only". `csv_to_variants.py` also writes the old config format. They should read the CSV's `shell_<n>_*` columns. Affected: `classify_archetypes.py`, `comms_trades.py`, `compare_deterministic_mc.py`, `csv_to_variants.py`, `dte_trades.py`, `mc_analysis.py`, and `pnt_trades.py`, which needs the classes `classify_archetypes.py` adds. Several also label cost as "% of Falcon Heavy Capacity", which rests on the launch limits in `cost.py`. Delete `fix_constellation_ids.py`, which only repairs old IDs.
- **One rejected orbit stops a whole sweep** before anything runs.
- **Order matters.** Reordering shells or satellites changes the label and the Monte Carlo failure draws, so the same design can score slightly differently.
- **The same-place check covers only the epoch.** Satellites whose orbits cross later are not checked.
- **`fill` inside `planes` can't be swept.** Use one config per count, or `variants`.
- **In variants mode, designs from an orbit sweep share one `config_name`.** Tell them apart by `constellation_id` or the shell columns.

#### Known bugs
Each was reproduced on 2026-12-31 unless marked. None changes the baseline. `plot/` problems are under "Fix before running sweeps", and modelling gaps under "Known limitations that remain".

**These give misleading results without an error:**
- **`uhf_electra` antenna size and label disagree** (`presets.py`). The size, 0.045 m², gives about 0 dBi, but the label said 10 dBi. If 10 dBi was meant, its rates are 10 times too low. The user decides; the baseline doesn't use it.
- **Some identical designs still count as different,** so a sweep can run them twice under different `constellation_id`s. Scores are not affected. Causes:
  - the same satellites listed in another order
  - circular orbits that split the same position differently between `argp_deg`, RAAN and phase
  - `XL` against `xl`, `bus: auto` against the bus it picks, and a blank `crosslink_comms` against `none`
- **Two designs in one variant can share a `config_name`** if spacecraft ids contain underscores, e.g. `A_B` with `C`, and `A` with `B_C`. Their `constellation_id`s differ. (Reported by a reviewer; not rerun.)

**These fail or read badly:**
- **Some malformed configs give a raw Python error.** A missing `prob_isl_failure` gives only `KeyError: 'prob_isl_failure'`. Also reported by reviewers, not rerun: `step_s: [200]`, an orbit name given as a list inside a list, and absurdly large or small numbers.
- **Extreme eccentricity can stop a run.** At e = 0.999999, Kepler's equation may not converge. Tests up to e = 0.9999 had no failures.
- **Rounding at the periapsis limits.** Altitude is rounded to 1 mm on purpose, so 11.9999999 km is accepted. At 11.999999 km the orbit is rejected, but the message shows "12.0 km".
- **Only the `main.py` and `prox_performance.py` CSVs flag a low periapsis.** The network, DTE and PNT CSVs don't. All of them print the warning.
- **`main.py`'s runtime estimate is far too high:** 1.3 minutes for a 12 s run.

**Slow, but correct:**
- **ISL types that can't link to each other** never form one network, so links are chosen again at every step.
- **One ISL terminal per satellite** makes link selection slow at 40 or more satellites (see "ISL link selection").

**Code tidying:** `wrap_phase` is an unused import in `constellation.py`. **Leave it for now;** it may be used later (user's choice). The `Orbit.summary()` docstring says it feeds design labels, but they use `state_inputs`.

### Known limitations that remain (tracked elsewhere)

- **Nothing checks that the time step is fine enough.** Loading only requires it to be shorter than the run. On the baseline with its earlier 500 km user radius, steps from 200 to 2,000 s agree (u2u 89.6%, PNT 51.1 m), 20,000 s gives 90.3% and 52.6 m, and 500,000 s gives 100% and 33.2 m. For a new design, halve the step and check that the results hold. Orbits with a fast, low periapsis may need a finer step, and a coarse step can miss short outages.
- **Two-body orbits only.** No Earth third-body pull and no lunar gravity harmonics, so there are no halos, NRHOs or cyclers until SPKs can be read (§4 item 7, §5). Frozen orbits can be entered, but every two-body orbit stays fixed, so the model can't show their benefit or how sensitive low orbits are to their plane.
- **Simplified cost model (§4 item 9).** One Δv of 150 m/s for every satellite, no lunar orbit insertion, one Mars-transfer rocket, and a Mars-orbiter dry-mass fit with resized arrays. "Launches" is relative only, and wet mass leaves out insertion propellant.
- **Placeholder rate caps (§4 item 5).** 1 Gbps for Ka-band and optical DTE, 10 Gbps for optical ISLs, all without a source. In the baseline config every working path hits the 1 Gbps proximity cap, so throughput percentiles cannot rank designs; the percentages above threshold can, but only if some design has outages. The baseline now reaches 100% for users and Earth links. `uhf_electra`, `x_band`, `x_band_compact` and `optical` proximity have no cap.
- **User-to-DTE is not user-to-Earth.** It ends at a relay that can see Earth and leaves out that relay's own rate to Earth.
- **No capacity sharing** between users on one relay or link (§4 item 5).
- **ISLs have no range, pointing or slew limits** (§3 item 6).
- **All ISL terminals are powered all the time** in `power.py`.
- **`GEOMETRY_VERSION` in `ephemeris.py` must be bumped by hand** whenever the geometry changes, or old ISL files will be reused.
- **PNT (§4 item 10b).** No clock state, and near-singular geometry can still give very large finite errors.

---

**Repo assessed:** `R3/lunar-trade-study/` (fork of C. Lieberman's `mars-satellite-model`, commit `b7ac7ac`)
**Date:** 2026-12-22 (last updated 2027-01-01)
**Scope:** What has to change for the tool to survey (1) CR3BP halo/NRHO orbits for CPNT, (2) low-maintenance frozen lunar orbits, (3) orbits that use the irregular lunar gravity field, and (4) the comms (orbiter–orbiter, orbiter–base, orbiter–rover, orbiter–Earth) and imaging performance of each architecture.

File references are relative to `lunar-trade-study/`, except the notes (`Asael__Earth-Moon_Comms_Claude.md`, `esc-fy24-report-lunar-architecture-notes.md`, `tradespace.md`), which are one folder up in `R3/`.

---

## 1. Bottom line

1. **The "Lagrange relay" cannot be reused for halo orbits.** `src/widest_path_dte.py` (`lagrange_l4_pos_km`, `lagrange_l5_pos_km`) places Sun–Mars and Sun–Earth **L4/L5** relays by rotating each planet's SPICE position ±60° about the ecliptic pole. There are no dynamics, no L1/L2, and no Earth–Moon system. It is a standalone heliocentric trunk analysis, and `main.py` never imports it (`configurations/meliora-reference/legrange.yaml` is an ordinary Keplerian shell at 17,031 km). Refactor it for lunar use; do not retire or delete it (user's choice, 2027-01-01); see "Relay paths to Earth".
2. **Every orbit in the pipeline is two-body Keplerian.** `ephemeris.get_states` has only a Kepler backend: no J2, no third body, and no higher-degree gravity. Three of your four interests (halo, frozen, and mascon-exploiting orbits) therefore cannot be represented at all today.
3. **The downstream physics is mostly reusable.** Visibility, ISL feasibility, widest-path routing, link budgets, PNT covariance, and the Monte Carlo failure model consume **state vectors** (`r_sat`, `v_sat`, shape `(T, N, 3)`, km, body-centred inertial), not orbital elements. If states arrive from an outside source, most of the evaluation stack keeps working. That one propagation "seam" now exists as `ephemeris.get_states`. **The most valuable next change is making it accept precomputed ephemerides** (§4, item 7). Almost every hard item below depends on it.
4. **Comms needs real work, but it is incremental.**
   - The link-budget core (`throughput.py`) is generic.
   - What is missing:
     - lunar-appropriate presets
     - separate surface terminals for bases vs. rovers
     - an Earth ground-station model
     - a terrain mask
     - sourced rate caps (the current ones are placeholders)
5. **Imaging does not exist anywhere in the repo.** A repo-wide search for `imag|camera|GSD|swath|resolution` hits only plot filenames and docstrings. It has to be written from scratch, but `simulate_visible_ephemerides_roi` in `roi_coverage.py` already computes off-nadir angle, which is the main geometric input.
6. **Your interest #3 is the least defined, and how hard it is depends entirely on what it means.** Settle the definition before writing any code (§4, item 14). One reading, "unstable but locked to the Moon", describes libration-point orbits almost exactly. Under that reading it folds into item 10 and is no longer research-grade.
7. **There is no Keplerian lunar-stationary orbit.** The synchronous radius (≈ 88,450 km) lies outside the Moon's Hill sphere (≈ 61,500 km). Its functional replacement is **Earth–Moon L1/L2 libration-point orbits**. The Moon is tidally locked, so these hover roughly over the nearside or farside; this is why Queqiao and Queqiao-2 use them as farside relays. The `plot/` archetype classifiers keyed on 17,031 km must be replaced by orbit-family classes (LLO, ELFO, frozen, NRHO, L1/L2 halo, DRO), not just retuned.

---

## 2. What each layer still needs

What each module does today is in `agent_summary.md` §4.2.

| Layer | Module(s) | Still needed for the lunar study |
|---|---|---|
| Config / design vector | `constellation.py`, `orbits.py`, `fill.py` | Takes any mix of orbits. Needs non-Kepler orbit types (§4, item 7) and a better fill method than even spacing. |
| Propagation | `ephemeris.py` | Add a `STATE_SOURCES` entry that reads SPK files (§4, item 7). |
| Users | `roi_coverage.py` | Replace the four fixed points with multi-site/class users (§4, item 6) and a terrain mask (item 12). |
| Link budget | `throughput.py`, `presets.py` | Core reusable. Needs sourced presets and caps, and adaptive modcod (§4, item 5). |
| Network | `network_performance.py` | Needs latency, capacity sharing and user classes (§4, items 4–6). |
| ISL | `isl_performance.py` | Reusable with any orbit source. No range or slew limits. |
| DTE | `dte_performance.py` | Earth is a point, with no ground stations (§4, item 8). |
| PNT | `pnt_performance.py` | Needs significant upgrades for halo CPNT (§4, item 10). |
| Monte Carlo | `monte_carlo.py` | Keep failures. Optional lunar outage models (§4, item 2). |
| Cost | `cost.py`, `power.py`, `presets.py` | One flat Δv, a Mars-transfer launch limit and a dry-mass fit to Mars orbiters; no insertion or eclipse model. Rework (§4, item 9). |
| Anchors | `configurations/meliora-reference/lit_*.yaml` | Mars architectures from 9 papers. Pattern to copy for lunar anchors (§4, item 3). |
| Plots | `plot/*.py` | Mars orbit classes, and parsers for the old `constellation_id`. Read the shell columns instead. |

---

## 4. Ranked changes (easiest → hardest)

Difficulty is relative. Tiers are ordered easiest to hardest, and so are the items within each tier. Item 7 is the exception: it is moderate in effort but is the **critical path**, so build it early in Tier 2 (see §6). Sub-items 10a/10b, 11a/11b, and the readings of 14 are tagged with their own tier where it differs from the parent. **"Unknowns"** are the questions to resolve *before* starting each item. **"Unlocks"** names which of your four interests the item serves: H = halo/CPNT, F = frozen, G = gravity-exploiting, C = comms, I = imaging.

### Tier 1: Mechanical (hours to a couple of days each)

#### 2. Optional lunar outage models (C)
*(Was "Remove the Mars atmosphere and dust model". The removal is done.)*

- **Optional lunar replacements in the Monte Carlo:**
  - an Earth-weather outage model for optical DTE (O2O used only two optical ground stations, White Sands and Table Mountain; LLCD also used ESA's Tenerife station)
  - eclipse-driven outages
  - surface plume or regolith contamination on terminals
- **Unknowns:** whether any surface-environment degradation is worth modelling at RASC-AL fidelity. It is probably not, beyond Earth weather.

#### 3. Lunar anchor configs that the current schema can already express (C)
- **Change:** add `lit_*.yaml` anchors that two-body Kepler represents adequately for *geometry*:
  - LRO-like polar LLO
  - an ESA Moonlight-style ELFO constellation
  - a Queqiao-2-like 24 h elliptical frozen orbit
  - a simple polar Walker
- **Caveat:** these anchors will show *coverage* correctly but say nothing about *orbit maintenance*. Until item 11 exists, flag them as "geometry only".
- **Unknowns:**
  - Which anchors your audience (RASC-AL judges) recognises.
  - The orbital elements of each. The obvious sources are the LCRNS reference constellation (your notes call it "Reference Constellation 3.1"; confirm the exact document), the Moonlight public papers, and JPL's three-body periodic-orbit database (for halo anchors once item 7 exists). Neither is in `R3/` yet; your notes in `Asael__Earth-Moon_Comms_Claude.md:119-127` list them as documents to pull.

#### 4. Output and metric plumbing (C H)
- **Change:**
  - **Latency.** The ISL NPZ already stores light-time `tau_s`, but `_load_isl_npz` in `network_performance.py` never loads it. Add end-to-end latency and hop count to the widest path.
  - **Per-user and per-class stats.** Today all (user, t) samples are pooled.
  - **Outage-gap statistics.** Add the maximum gap and the gap distribution for every link class. These matter more than mean throughput for the polar and far-side cases that motivate LunaNet.
  - Adding a CSV column, other than a requirement's, touches four places in `main.py`: `ConstellationResult`, its two constructor calls in `run_monte_carlo_for_constellation`, `_get_fieldnames`, and `_result_to_row`.
- **Unknowns:**
  - Figures of merit and thresholds. **No numeric link-rate, latency, coverage, or PNT requirement exists in any of the R3 notes**. They must come from the RASC-AL theme document, the LCRNS SRD, or LNIS V4.
  - Course method (`tradespace.md:7-9, 58`): fix stakeholders → goals → metrics first, then decide which outputs to build.

### Tier 2: Moderate (days to about a week each)

#### 5. Lunar comms presets and a link-budget realism pass (C)
*(Partly done. Sourced caps, new presets, adaptive modcod and capacity sharing remain.)*

- **Change:**
  - **Add presets:**
    - S-band proximity (LunaNet/LNIS baseline)
    - Ka-band proximity and trunk at LNIS-like frequencies
    - lunar-sized X-band DTE. Ka-band exists as the placeholder `ka_lunar_dte`
    - optical DTE patterned on O2O (≤ 260 Mbps). LLCD-class exists as the placeholder `optical`
    - surface terminals at both ends of the class spectrum (see item 6)
  - **Source the `max_rate_bps` caps.** They are placeholders, and four proximity presets have none (see "Known limitations that remain"). Real lunar terminals are modem-limited at tens of Mbps to about 1 Gbps. The caps still set the rate on short surface links and on the `ka_band` Earth link, which would otherwise give about 9 Gbps at 384,400 km. **Until they are sourced, don't rank designs by throughput.** Use the share of time above threshold instead.
  - **Adaptive modcod is required, not optional.** The free-space path loss swing between an LLO-to-surface link (≈ 100 km) and an NRHO-to-surface link (≈ 70,000 km) is about 57 dB. A single fixed Eb/N0 threshold cannot represent both, so use a rate-vs-margin table with the cap above.
  - **Add capacity sharing.** `network_performance.py` gives every user the full widest-path bottleneck. Nothing divides a relay's or edge's capacity among the users sharing it. With a base plus several rovers on one relay, the reported throughput is optimistic. A per-satellite TDMA/FDMA share is the simple fix; a max-flow over all users is the better one.
  - **Low priority, and may never be needed: Earth's atmosphere.** The `optical` surface link's 5 dB atmospheric loss was removed on 2027-01-01, because that link never leaves the Moon. If the study ever models Earth's atmosphere, e.g. on optical links to ground stations, a loss could be added back there.
- **Unknowns:**
  - Baseline band(s). Your notes leave "which redundant RF band?" open (`Asael__Earth-Moon_Comms_Claude.md:173-176`; Ka was suggested because S and X are congested).
  - The realistic lunar optical ceiling. This is also an open question in your notes.
  - Whether the study must conform to LNIS frequencies and waveforms. Conforming strongly constrains the presets, and the ESC notes say proposals should be framed as interoperable commercial services (`esc-fy24…:65, 180`). Confirm the current LNIS version: your notes cite V4, but a newer revision may exist.
  - The frequency plan. Use LNIS/SFCG allocations as a starting point (S-band proximity near 2.0/2.2 GHz, Ka-band near 23/27 GHz, and the Augmented Forward Signal near 2492 MHz). Verify these against the current LNIS document before using them.

#### 6. Surface user model: bases vs. rovers vs. multiple sites (C I)
- **Change:**
  - Replace the four-point ROI (`roi_user_points` in `roi_coverage.py`) with a **user list**. Each entry gets a class (`base` | `rover` | `orbiter-user`), its own terminal preset (gain, power, G/T), and either a fixed location or a **time-tagged trajectory** (rovers).
  - Split proximity links into forward and return, since a rover-class transmitter is the bottleneck on return.
  - Today the surface end is baked into the *satellite's* proximity preset (`PROXIMITY_PRESETS` in `presets.py`). Decouple it.
- **Unknowns:**
  - Candidate sites (south-pole ridge, Shackleton rim, far side?).
  - Rover traverse envelope and terminal class (omni or low-gain vs. a steerable dish).
  - Base terminal size and power.
  - Whether orbital users (e.g. Gateway, landers in descent) are in scope for comms or PNT.

#### 7. The propagation seam: precomputed ephemeris ingestion (H F G, **critical path**)
*(Mostly done. Only an SPK type is missing.)*

- **Change:**
  - Add an **`ephemeris_file`** orbit type that reads SPICE SPK files via `spkezr`. Follow the steps at the top of `src/orbits.py`, and put a hash of the file's contents in `state_inputs`. Nothing else in `src/` should need to change.
  - It must raise if a file doesn't cover the run (§5.4).
  - Give `for_agents/geometry/oracle.py` its own source for the new states. It already has an SPK writer, `write_spk`.
  - Vectorizing the downstream loops is under "Next up", "Speed".
- **Why this first:**
  - It decouples **trajectory generation** (hard, specialist, often done once offline in a tool such as GMAT, tudatpy, or a custom CR3BP script) from **architecture evaluation**, which is what this repo is good at.
  - Every halo, frozen, and mascon study then becomes "generate ephemeris → drop the file in → run the existing pipeline."
- **Unknowns:**
  - **The propagation backend choice.** The candidates are tudatpy, GMAT batch, orekit, or custom scipy. This choice also governs items 10–14.
  - The frame convention for ephemeris files. `get_states` returns Moon-centred J2000 today, and §5.3 specifies J2000.
  - How a phase maps to a stored trajectory: shift it in time, or correct each phase separately (§5.4). Configs already give positions as phases.
  - **Time step and compute budget.**
    - The step has to resolve the fastest dynamics in the fleet: LLO periods are about 2 h, and an NRHO perilune passage takes only hours.
    - A mixed fleet on one fixed grid therefore needs roughly 30–60 s steps over 27+ days, about 40–80k steps.
    - ISL feasibility costs O(S²) per step in pure Python, until the speed work is done.
    - Decide between per-orbit adaptive output with interpolation onto a common grid, and a coarse grid with dense windows.

#### 8. Orbiter–Earth link: Earth visibility, ground stations, Moon-fixed frame (C)
*(Partly done. The list below is what's open.)*

- **Change:**
  - **Add an Earth ground-station set** (DSN, NSN/commercial, optical sites). This needs Earth rotation via the high-precision Earth PCK, per-station elevation masks, and, for optical, weather.
  - **Make the Earth a second occulter** for L2-side geometry.
  - **Load the Moon PA/ME frame kernels** (`moon_pa_de440_*.bpc` + `moon_de440_*.tf`). The site, libration, and Earth-elevation-from-surface calculations need them, and so do items 11–13.
  - **Add direct-to-Earth from surface users** as a separate link class. Visibility depends on where the site sits:
    - The central nearside always sees Earth.
    - The far side never does.
    - Near-limb sites, including the south-pole region, see Earth only intermittently. Libration (about ±7.9° in longitude and ±6.7° in latitude) and terrain decide when, so these sites need item 12.
  - **Give L1/L2 halo relays a size parameter.** Halo amplitude decides whether the Moon blocks the relay from Earth's view; this is the design driver behind Queqiao's large L2 halo. Make it an explicit design parameter.
  - Add a Sun-exclusion check. Today it exists only in `widest_path_dte.py`.
- **Unknowns:**
  - Which Earth network is assumed (DSN, NSN commercial, or LunaNet providers).
  - Whether surface DTE is allowed or the architecture is relay-only.
  - Whether DTN (store-and-forward) should be credited. If so, the metric changes from instantaneous throughput to data delivered per day.

#### 9. Cost, power and mass for lunar orbits (H F G C I)
*(Flat Δv figures are scrapped, not retuned: see "Scrapped TODOs" at the bottom.)*

- **Change:**
  - **Orbit-dependent Δv.** Replace the flat 150 m/s (`DELTA_V_M_S` in `cost.py`) with insertion Δv per orbit family plus **stationkeeping Δv/yr × mission life**.
    - Typical published magnitudes:
      - NRHO insertion is a few hundred m/s on a fast direct transfer, but only tens of m/s on a 3–4-month ballistic lunar transfer like CAPSTONE's. Transfer time vs. Δv is a real trade axis.
      - LLO insertion is roughly 0.8–1 km/s.
      - NRHO stationkeeping is about 1 m/s/yr or less deterministic (a budget of up to ≈ 10 m/s/yr).
    - An unfrozen LLO can need tens to hundreds of m/s/yr.
    - Verify each figure against sources before use.
  - **Launch vehicle.** Sweep over rockets, using each one's capacity to the Moon; see "Deployment rockets".
  - **Dry-mass regression.** Replace the Mars-orbiter regression (`DRY_MASS_*` in `presets.py`) with a lunar or smallsat set (LRO, LADEE, CAPSTONE, Lunar Pathfinder, …). Its solar-array share is already resized for 1 AU, as a stand-in until real buses are available (see "Satellite buses").
  - **Eclipse model.** Add one; none exists (grepping for `eclipse` or `battery` finds nothing). It should cover Moon shadow (about 48 min per orbit in LLO, depending on β angle) and the multi-hour Earth-shadow events during lunar eclipses, which drive battery sizing. It also matters for the trade itself, because NRHOs can be phased to largely avoid eclipses.
  - The stationkeeping metric is deterministic per orbit, so compute it once next to `run_cost_for_constellation` in `main.py`, outside the Monte Carlo loop.
- **Unknowns:**
  - Is "cost" launch count (as now), mass, or dollars? Check the RASC-AL theme document for what the judges score.
  - Whether to model radiation. NRHO and halo orbits sit mostly outside the magnetosphere, so radiation shows up mainly as shielding mass and lifetime. This is low priority.
  - Where the stationkeeping Δv/yr per family comes from: literature lookup tables (fast) or computed from items 10–13 (slow, but self-consistent).
  - Mission lifetime.

### Tier 3: Hard (one to several weeks each)

#### 10. Halo / NRHO orbits and CPNT evaluation (**H**, interest #1)
Item 7 is a prerequisite. The two sub-problems differ a lot in difficulty.

**10a. Trajectory generation: Tier 2 (moderate) if you use published initial conditions.**
- **Shortcut:** JPL's Three-Body Periodic Orbits database (`ssd.jpl.nasa.gov/tools/periodic_orbits.html`) publishes Earth–Moon L1/L2 halo, NRHO, DRO, and Lyapunov initial conditions and periods. Propagating those in a small scipy CR3BP integrator is about a day's work.
- **Custom family members** need your own differential corrector (single shooting from Richardson third-order guesses, then continuation). This adds a few days.
- **Rotating → Moon-centred-inertial conversion belongs in the item 7 seam,** using the actual Earth–Moon geometry at the epoch. Don't put it in each generator.
- **Fidelity:**
  - Pure CR3BP is fine for coverage geometry over a few periods.
  - Long-duration realism needs an ephemeris-model correction: multiple shooting in an n-body model with SPICE Earth/Sun/Moon, which is genuinely Tier 3. The alternative is importing published NRHO ephemerides such as Gateway's 9:2.
- **Phasing:** use the config's `phases` or `fill`. The family member is the named orbit.
- **New outputs:**
  - **South-pole visibility and dwell fraction.** A southern 9:2 NRHO is visible from the south pole for most of its ≈ 6.5-day period. That is the main argument for NRHO relay and CPNT, so name it as an output, with a terrain caveat (item 12).

**10a-H. Halo orbit handling in sweeps: required, do not propagate halos inside the sweep.**

Running a three-body integration for every architecture in a sweep would be slow. It would also be wrong for multi-month runs, because a halo is unstable and diverges unless it is stationkept. Handle halos as a **precomputed catalogue of periodic reference orbits** that the sweep looks up. In the sweep, a halo satellite should then cost about the same as a Keplerian one.

*Quick check* (scipy DOP853, rtol/atol 1e-12, southern L2 9:2 NRHO). The starting state was an approximate literature value, not corrected, so the orbit closes only to ≈ 135 km.

| Test | Result |
|---|---|
| One full period (≈ 6.5 d) | ≈ 26 ms, 109 adaptive steps |
| A 1 km starting offset after 1 / 3 / 5 / 10 periods | 2 / 7 / 34 / 3,746 km |

Propagating a single period is cheap. The instability only matters in long open-loop propagation, which a stationkept spacecraft (≈ 1 m/s/yr for an NRHO) never flies. Other L1/L2 halos are more unstable than the NRHO, which strengthens the case.

What to build:
1. **Store one corrected period per family member, then tile it.**
   - Over the run, repeat that period in the rotating frame and convert to Moon-centred inertial at each step using the actual Moon ephemeris (in the item 7 seam).
   - This builds "the spacecraft is stationkept on its reference" into the model. The cost of that stationkeeping is handled separately, as a catalogue value (step 4).
2. **Build the catalogue offline, once.**
   - Families: L1/L2 halo north and south, NRHO resonances (9:2, 4:1, …), DRO, and optionally Lyapunov.
   - Keep 20–50 members per family, spanning the range of amplitude or perilune radius.
   - Seed from JPL's three-body periodic-orbit database. Run one differential correction per member, which also removes closure error like the ≈ 135 km above.
   - Store dense output: interpolation coefficients, or a SPICE SPK (type 13 Hermite) so the existing `spkezr` path can read it.
3. **Make phasing free.**
   - Satellites sharing one orbit are the same trajectory shifted in time.
   - An "N satellites at phase offsets φ₁…φₙ" architecture indexes a single stored orbit N times, with no new propagation.
   - The design variables become family, member, satellite count, and phase offsets, replacing Walker P/S/F.
4. **Store per-orbit constants as catalogue columns.** Each member gets:
   - its period;
   - its stability index, from the eigenvalues of the one-period monodromy matrix, computed once;
   - its stationkeeping Δv/yr, from the literature or a one-time study per member;
   - its eclipse and Earth-visibility character.

   Item 9's cost model reads these values instead of re-deriving them for every architecture.
5. **Use a fidelity ladder.**

   | Stage | Model | Used for |
   |---|---|---|
   | Sweep (thousands of architectures) | Tiled CR3BP periodic orbit, rotated to inertial with real ephemerides | Coverage, link, and PNT geometry; ranking |
   | Shortlist (about 5–10) | Ephemeris-model orbit (multiple shooting with SPICE Earth/Moon/Sun), or published NRHO ephemerides | Confirm the ranking holds; real Δv and eclipses |
   | Validation | Both models on 2–3 cases | Report how far CPNT, dwell, and link metrics differ between the two models (e.g. a few percent), so judges can see the sweep fidelity is justified |

   - Prefer NRHO resonances that are nearly resonant with the lunar synodic month, as the 9:2 is. A tiled period then stays roughly in step with Sun and Earth geometry, which matters for the eclipse and Earth-link metrics.
6. **Cache geometry per orbit, not per architecture.** After propagation, the sweep's real cost is downstream evaluation: per-step Python loops, an O(S²) ISL check, up to ≈ 80k steps for mixed LLO + NRHO fleets, all multiplied by the Monte Carlo samples.
   - Compute surface↔satellite visibility, range, and elevation once per (catalogue orbit, phase bin) and per user.
   - Compute satellite↔satellite feasibility and range once per pair of (orbit, phase bin).
   - Assemble each architecture as a union of these cached arrays.
   - Bin phases, e.g. 10° bins (≈ 4 h of NRHO period), so the cache is reused across architectures.
   - Key the cache on family, member, phase bin, epoch, step, and frame version. The current ISL cache is keyed per constellation, not per orbit.
7. **Compute geometry once per architecture, outside the Monte Carlo.** Failures change which satellites work, not where they are, so each sample only masks the cached arrays. Today only the ISL geometry is reused, through its cache file (see "Next up", "Speed"). Vectorize the cache build with numpy across satellites and steps.

Unknowns for this sub-item:
- Which families and how many members (driven by 10b's CPNT needs and the south-pole focus).
- Phase-bin size versus statistic accuracy. Converge it on one case.
- The acceptable disagreement between the CR3BP sweep and ephemeris-model checks, which is the validation criterion.
- Whether stationkeeping Δv/yr per member comes from the literature or from your own simulation.

**10b. CPNT evaluation: Tier 3.** This is the bigger gap. Today's PNT model misrepresents halo/NRHO navigation:
- **No clock state, so minimum fixes are too easy.** The DEM vertical prior plus the missing clock bias let a fix succeed with only 2 satellites (`_covariance_ENU` in `pnt_performance.py`). A real one-way-ranging fix needs 3 satellites plus a DEM, or 4 without one. The geometry itself is not hidden: two nearly parallel halo lines of sight produce a large, ill-conditioned σ2D. The optimism comes from the missing unknown.
- **The worst-case-σ rule penalises the good satellites.** It takes the maximum σ over all visible satellites (`_compute_pnt_timeseries`), so a single distant halo signal degrades every LLO measurement in a mixed fix.
- **No range-dependent UERE.** Real signal-in-space error grows with relay ephemeris error, which is itself a function of orbit and of how the relay is navigated.
- **No clock state.** This hides the 4-satellite requirement and the timing service, which is literally the "T" in CPNT.
- **Only surface users.** Orbital users are not modelled.
- **No single-satellite or Doppler positioning,** even though `roi_coverage.py` already computes range-rate (`rho_dot_km_s`) and never uses it. Single-satellite Doppler + ranging over a pass is one of the few things a sparse halo constellation does well.
- **No Earth-GNSS sidelobe measurements** (LuGRE-type) as extra rows in the H matrix.

Upgrades:
- per-satellite σ (UERE budget)
- an optional clock state
- elevation weighting
- a Doppler / batch-over-pass mode
- an Earth-GNSS augmentation option
- orbital users
- a timing-accuracy metric

**Unknowns:**
- **What "CPNT" means for this proposal:** LANS/AFS-style one-way broadcast ranging (GNSS-like), two-way ranging, or timing only? The answer changes the model substantially.
- The accuracy target (σ2D, σ3D, timing) and the user classes (surface vs. orbital).
- **How the relays themselves are navigated** (ODTS: orbit determination and time synchronisation). The options are DSN two-way tracking, weak Earth-GNSS (your notes cite LuGRE fixes of roughly 1.5 km at about 63 Earth radii, `Asael__…Claude.md:249`), ISL crosslink ranging, or a combination. This sets the relay ephemeris error, the largest term in the user range error, so it must be an explicit assumption.
- **Onboard clock class** (USO vs. CSAC vs. space atomic clock) and the lunar time reference. Coordinated Lunar Time (LTC) runs about 56 µs/day fast relative to Earth clocks; verify the value before citing. These set the timing accuracy that CPNT promises.
- Which halo families to sweep: L1 vs. L2, NRHO resonance (9:2, 4:1 …), north vs. south (the south-pole focus favours southern NRHO apolune).
- CR3BP vs. ephemeris fidelity, as noted under 10a.

#### 11. Frozen lunar orbits (**F**, interest #2)
This item splits into two halves of very different difficulty.

**Until one of them exists, don't compare frozen with unfrozen orbits.** The two-body model keeps every orbit fixed, so a frozen orbit scores no better than an unstable one. The comparison needs trajectories from the orbit generator (§5), plus their stationkeeping cost (item 9).

**11a. High-altitude elliptical frozen orbits (ELFO, Moonlight / Queqiao-2-like): Tier 2 once item 7 exists.**
- These are frozen mainly by **Earth's third-body effect** (Kozai-like e–ω coupling), not by mascons.
- **Force model:** a low-degree lunar field (J2, C22, a few zonals) plus Earth/Sun point masses captures them. Any Cowell integrator, even custom scipy, can do this.
- **Design:** the frozen (e, ω) families with ω ≈ 90° or 270° park apolune over a pole. For a south-pole focus, ω ≈ 90° is the "locked over the pole" geometry.

**11b. Low-altitude frozen orbits with high-degree gravity: Tier 3.**
- **Change:**
  - A Cowell propagator with a spherical-harmonic acceleration evaluated in the **Moon PA frame**, using a GRAIL field (GRGM900C, GRGM1200A, or GL0660B).
  - The truncation degree depends strongly on altitude. About 50–100 suffices near 100 km, but 20–50 km orbits typically need degree 100–200 or more. Run a convergence study.
  - Earth and Sun third-body perturbations; solar radiation pressure is optional.
  - Years-long propagation for lifetime and drift.
  - Practical options: tudatpy, which ships spherical-harmonic lunar gravity models (confirm which fields it bundles); orekit with an ICGEM-format field; GMAT batch runs exported as ephemerides into item 7's `ephemeris_file`; or a custom Pines/Cunningham routine (slowest to build).
- **Design-space work:**
  - Frozen-orbit design needs **mean-element** (e, ω) frozen pairs, which the osculating elements in `KeplerOrbit` cannot express.
  - The literature identifies a small set of "special" low-orbit inclinations (commonly cited near 27°, 50°, 76° and 86°) where mascon perturbations largely cancel. Verify these against Ramanan & Adimurthy and Folta & Quinn before relying on them.
- **New metrics:**
  - periselene altitude history and minimum periselene
  - time to impact without manoeuvres
  - e–ω drift
  - stationkeeping Δv/yr (feeding item 9)
- **Unknowns:**
  - Altitude regime of interest: low (roughly 20–100 km, mascon-dominated) or elliptical/high (Earth-dominated)?
  - Required gravity degree: a convergence study is needed, since lower orbits need much higher degree.
  - Acceptable compute cost per design point. Years-long, degree-100 propagation inside a parameter sweep may be too slow, which argues for an offline precomputed catalogue.
  - Lifetime and stationkeeping tolerance (the controlled-periselene floor).

#### 12. Terrain / horizon masking from LOLA DEMs (C I, essential at the south pole)
- **Change:** replace the spherical elevation-only mask (in `simulate_visible_ephemerides_roi`) with a per-site **horizon profile** (azimuth → minimum elevation) precomputed from LOLA south-pole DEMs. Use it for orbiter visibility, surface DTE, illumination (for imaging and power), and surface-to-surface paths if rover–base direct links are in scope.
- A per-site precomputed horizon mask is cheap at runtime; full ray-casting per timestep is not.
- **Unknowns:**
  - DEM resolution and extent (polar 5–20 m/px products are large).
  - Whether rovers need a mask along their whole traverse or only at waypoints.
  - Whether site selection is part of the trade or a fixed input.

#### 13. Imaging and remote-sensing module (I, interest #4b)
Nothing exists, so this is a new module. It is "hard" because of the scope, not the physics.
- **Sensor model:** focal length, aperture, pixel pitch, and detector size give GSD as a function of range and off-nadir angle. `roi_coverage.py` already provides off-nadir per user–satellite pair.
- **Swath and FOV footprint** on the sphere (or the DEM).
- **Illumination:** solar incidence angle and phase from SPICE. At the poles, permanently shadowed regions (PSRs) need low-light, active, or thermal sensing.
- **Revisit and coverage maps** over targets, which needs a target-grid concept separate from comms users.
- **Data volume**, fed into the comms model. This couples imaging to downlink capacity and is where the trade becomes interesting: an imaging satellite in a frozen LLO competes with relay satellites for the trunk.
- **Unknowns:**
  - Imaging requirements: GSD, revisit, target set (sites, traverses, PSRs), stereo or change detection? The ESC notes only mention "Artemis imagery requirements" (`esc-fy24…:80-81`).
  - Whether imaging runs on dedicated satellites or as a hosted payload on relays. A hosted payload makes it a power, pointing, and data-volume conflict inside the same spacecraft.
  - Whether surface situational awareness (e.g. imaging rovers and bases for operations) counts, which pushes toward low orbits.

### Tier 4: Research-grade (scope before you build)

#### 14. "Unstable orbits that remain locked to the Moon" (**G**, interest #3)
This is the least defined item. Its tier depends entirely on which reading you mean: **Tier 4 only for readings (a)–(c); Tier 2–3 for (d)–(f).**
- **Candidate interpretations:**
  - **Readings where the uneven lunar gravity field is the main mechanism.** These matter mainly below a few hundred km.
    - (a) **Low orbits that are not frozen but have long natural lifetimes.** Eccentricity oscillates under mascon forcing without reaching impact, so the orbit is "unstable" in e but bounded in lifetime. *Research-grade.*
    - (b) **Repeat-ground-track orbits tied to specific mascon longitudes,** for repeated low passes over a target such as the south pole. The Moon rotates in 27.3 d, so this is close to a standard repeat-orbit design problem layered on 11b. *Tier 3.*
  - **Readings where Earth's gravity, not the uneven lunar field, is the governing effect.**
    - (c) **High-altitude chaotic or weakly captured orbits** near the edge of the Moon's Hill sphere (≈ 61,500 km), where Earth governs capture. *Research-grade.*
    - (d) **Distant retrograde orbits (DROs).** They are stable and bound well beyond where prograde orbits survive, a 3-body effect. *Tier 2–3 via item 10a.*
    - (e) **Libration-point orbits (L1/L2 halo, Lyapunov, NRHO).** They are **dynamically unstable** (NRHOs only weakly so), yet stay co-rotating with the Moon. *"Unstable but locked to the Moon" is nearly a textbook description of these.* If this is what you meant, interest #3 merges into item 10 plus stationkeeping Δv (item 9). *Tier 2–3.*
    - (f) **Frozen ELFOs whose apsidal line is locked** (ω ≈ 90°/270°). Apolune stays over a pole through Earth third-body plus field effects. This merges into item 11a. *Tier 2.*
  - **Ask yourself (e) or (f) first;** either one removes most of the research risk.
- **What it needs:**
  - items 7, 11 and 9, plus Monte Carlo over initial conditions;
  - a **lifetime / capture-duration distribution** as a first-class metric;
  - possibly chaos indicators (FLI/MEGNO) to map stable regions.
  - The repo's Monte Carlo framework (`monte_carlo.py`) is built for subsystem failures, not initial-condition dispersion, so this is a new MC dimension.
- For (a)–(c), these requirements apply; (d)–(f) reuse items 10a/11a.
- **Unknowns:**
  - **Which interpretation you mean.** This must be decided first.
  - What "remain locked" means operationally: no impact for N years, staying over a hemisphere, or staying within a ground-track band?
  - Whether low-thrust or zero-Δv operation is the constraint.
  - Whether existing literature (frozen-orbit and lunar-orbit-lifetime studies, DRO stability maps) already answers it well enough to use as a lookup table instead of simulating.

---

## 5. Ephemeris-generation submodule (specification)

Three-body and high-fidelity orbits take a lot of separate work to characterise, so generating them should live in its **own submodule** inside this repo. The trade study then only reads its outputs. This section specifies that submodule. It implements the `ephemeris_file` path of §4 item 7. It also replaces the CR3BP-only catalogue of §4 item 10a-H wherever ephemeris fidelity is wanted; 10a-H's per-orbit geometry caching still applies to these files.

### 5.1 What it replaces in the current repo

Today an orbit influences results in exactly two ways:

1. **Geometry.** A two-body Kepler state history around the Moon (`ephemeris.py`) feeds coverage/visibility, ISL feasibility and range, DTE line of sight, and PNT geometry. "Better orbit" means only "better geometry".
2. **One fixed propellant number.** `cost.py` applies a flat 150 m/s to every satellite, feeding a rocket-equation propellant mass and then launch count. Insertion is not modelled.

A grep of `src/` for lifetime, decay, perturbation, stability, eclipse, and stationkeeping finds no model of any of them. There is no per-orbit stability, maintenance cost, lifetime, eclipse, or insertion cost. The submodule therefore has **two jobs**:
- supply the geometry, as SPK files;
- supply the orbit-performance numbers that replace the flat constants, as the manifest.

### 5.2 Pipeline

1. **Seed.** Pull seeds through a pluggable seed-source interface:

   | Source | Families |
   |---|---|
   | JPL Three-Body Periodic Orbits database | L1/L2 halo, NRHO, DRO, Lyapunov; selectable by family, period and stability index |
   | Averaged-dynamics / literature frozen (e, ω) solutions | Low frozen orbits (§4 item 11b), ELFOs (§4 item 11a) |
   | Kepler elements | Simple orbits, anchors |

   The JPL database covers three-body families only; frozen orbits and ELFOs need the other sources.
2. **Correct in the ephemeris model** (DE440 Earth/Moon/Sun) using **multiple shooting**. Propagating a CR3BP state directly drifts, quickly for unstable halos (see the divergence check in §4 item 10a-H).
   - **Long horizons:** correct many revolutions at once, with position/velocity continuity constraints at each patch point. This is how Gateway's long-horizon NRHO references are built. A single ballistic arc over months will not converge for unstable families.
   - **Optional:** allow small Δv at patch points and record them as stationkeeping. The manifest then says whether the SPK is **ballistic** or **maneuver-including**.
3. **Force model, chosen per regime:**

   | Regime | Lunar gravity | Third bodies | SRP |
   |---|---|---|---|
   | NRHO / halo (perilune ≈ 1,500–3,000 km altitude or higher) | Low degree (J2, C22, a few zonals); a small correction | Earth and Sun point masses (dominant) | Yes |
   | ELFO (§4 item 11a) | Low degree | Earth (dominant, Kozai-like), Sun | Yes |
   | Low frozen / LLO (§4 item 11b) | GRAIL field (GRGM900C / GRGM1200A / GL0660B), degree set by convergence study (≈ 50–100 at 100 km; 100–200+ at 20–50 km) | Earth, Sun | Optional |

   SRP needs an assumed area-to-mass ratio. That ties the ephemeris to a spacecraft design, so record the A/m used.
4. **Characterise.** Compute the orbit-performance fields (§5.3) once per orbit:
   - **Stability index** from the monodromy-matrix eigenvalues of the seed or corrected orbit.
   - **Eclipse statistics** from SPICE Moon/Earth shadow geometry.
   - **Stationkeeping Δv/yr** from a separate Monte Carlo simulation. It needs navigation-error and maneuver-execution-error models and a control policy (for NRHOs, typically maneuvers near apolune). The correction residual from step 2 is **not** a stationkeeping cost, so record the two separately. Where simulation isn't done, take the value from the literature and say so.
5. **Write** each result to an SPK file (spiceypy `spkw13` Hermite or `spkw09` Lagrange segments). Then **read it back** and check:
   - continuity at segment boundaries;
   - interpolation error against the integrator output.
6. **Record** everything in a manifest (§5.3).
7. **Trade study reads only the SPK files and the manifest.** It never imports the generator's code.

### 5.3 Manifest schema

One entry per orbit (and per phase, if phases are corrected separately; see §5.4). Store it as JSON or YAML next to the SPKs.

| Group | Fields |
|---|---|
| Identity | `orbit_id`, `family`, `member`, `seed_source`, `seed_id`, `phase` |
| Validity | `epoch_start`, `epoch_end` (TDB), `central_body` (301), `frame` (J2000), `spk_file`, `naif_id`, `segment_ids` |
| Force model | gravity field and degree/order, third bodies, `srp` (on/off, `area_to_mass_m2_kg`, Cr), kernel versions (DE440, `moon_pa_de440_*`, frame kernel), integrator and tolerances |
| Correction | method (multiple shooting), revolutions corrected, patch-point spacing, max position and velocity discontinuity, `ballistic` or `maneuver_including`, total patch Δv if any |
| Orbit performance | period, perilune and apolune (radius **and** altitude, stated explicitly), stability index, `sk_dv_m_s_per_yr` with `sk_source` (`simulated` or `literature`, plus citation), the SK policy and error assumptions, insertion Δv estimate with transfer type (direct vs. ballistic lunar transfer), eclipse statistics (max duration, fraction of time, events per year) |
| Provenance | content hash of the SPK, generator code version or commit, creation date |

How the trade study uses it:
- **Orbit-performance fields** replace the Δv constant in `cost.py`: per-orbit insertion and stationkeeping Δv feed the propellant mass, and eclipse statistics feed the battery/power model (§4 item 9).
- **Content hash** goes in the orbit type's `state_inputs`, which feeds the geometry cache key and `constellation_id`.
- **Stability index and SK Δv** become sweep outputs and filters (e.g. "drop orbits above X m/s/yr").

### 5.4 Interface contract with the trade study

- **One seam.** The trade study calls only `ephemeris.get_states(sats, times_et, epoch_et) -> r, v`, each (T, N, 3) (§4 item 7), in Moon-centred J2000, km and km/s.
  - SPK-backed orbits are read with `spkezr`.
  - Plain Kepler orbits keep a **fast path** that never goes through SPK. Routing them through files adds cost and no fidelity.
- **Epoch validity is enforced.** An ephemeris-model orbit is valid only around the epoch it was corrected for.
  - The trade study runs on a single shared epoch (§3 items 3, 9).
  - It must **reject** any orbit whose `[epoch_start, epoch_end]` does not cover the run window.
- **Phasing is no longer free in the ephemeris model.** Satellite B at phase φ is only approximately satellite A shifted by Δt, because Earth, Moon and Sun have moved in between. There are two options:

  | Option | How | Cost | Accuracy |
  |---|---|---|---|
  | Time-shift (recommended for sweeps) | Store a span of run duration plus one period. Derive each phase by time-shifting in the rotating frame and converting to inertial at the true time. | One correction per orbit | Approximate. Validate by directly correcting 2–3 phases and comparing metrics. |
  | Per-phase correction | Correct each phase as its own orbit | × number of phases | Exact |

- **A/m consistency.** The trade study warns when a spacecraft's actual area-to-mass ratio is far from the manifest's assumed `area_to_mass_m2_kg`.
- **No back-door imports.** The trade study never imports generator code. That keeps the heavy dependencies (tudatpy/GMAT, gravity fields) out of the trade-study environment and lets the two evolve independently.

### 5.5 Validation

1. **External check.** Compare one corrected 9:2 NRHO against a published NASA Gateway NRHO reference ephemeris; one is believed to be public, but confirm availability.
2. **Round-trip check.** Integrator output vs. the SPK read back, checked at segment boundaries and mid-segment.
3. **Fidelity check.** Run 2–3 shortlisted architectures with the CR3BP catalogue (§4 item 10a-H) and with these ephemeris orbits. Report the metric deltas for CPNT, dwell, and links. This justifies using the cheaper model for sweeps.
4. **Force-model convergence** for low orbits: perilune history vs. gravity degree, to pick the truncation degree.

### 5.6 Tooling

- **Environment:** this repo uses `Astro_SP`, which now has `spiceypy` 8.4.0. `tudatpy` is not installed; it's on conda-forge, so install per the conda-first policy.
- **Integration:** `tudatpy` supports DE440 bodies, lunar spherical-harmonic gravity, and SRP. Confirm which lunar fields it bundles.
- **Corrector:** write the multiple-shooting corrector yourself (scipy least-squares over patch-point states), using tudatpy or a custom integrator for the arcs.
- **Alternative:** GMAT, if you'd rather use a tested differential corrector and only export the ephemerides.
- **SPK writing:** `spiceypy.spkw13` (Hermite) or `spkw09` (Lagrange).

### 5.7 Unknowns to resolve before building

- **Run epoch(s) and duration.** These set every orbit's correction window; the submodule can't start without them.
- **Families and member counts,** driven by §4 item 10b's CPNT needs and the south-pole focus.
- **Stationkeeping:** simulated vs. literature values per family, and the error and policy assumptions if simulated.
- **SRP A/m baseline,** and whether SPKs are regenerated per spacecraft class.
- **Phasing approach** (time-shift vs. per-phase) and the acceptable validation error.
- **Backend:** tudatpy vs. GMAT vs. custom.
- **Storage:** SPK size for multi-year, many-member catalogues, and whether SPKs are committed to git or regenerated (they probably belong in `.gitignore` with the manifest committed).

### 5.8 Where it sits in the ranking

- **Overall difficulty:** Tier 3. The corrector, force models, and stationkeeping simulation are each real work.
- **What it depends on:** the §4 item 7 seam, which still needs SPK reading. The §3 frame and epoch fixes are done. Halo and frozen sweeps can start earlier on the CR3BP catalogue (10a-H), with this submodule replacing it for the shortlist and the final results.
- **What it unlocks:**
  - per-orbit Δv and eclipse data for §4 item 9;
  - ephemeris-fidelity results for items 10, 11, and 14.

---

## 6. Dependency map

*Status: item 2 and the §3 fixes this map depends on are done. Items 5, 7 and 8 are partly done. Item 1's constants are done.*

| Item | Hard prerequisites | Feeds |
|---|---|---|
| 1 Central body + §3 fixes | none | everything |
| 2 Strip dust | 1 | 5 |
| 3 Kepler anchors | 1 | validation of all later items |
| 4 Metric plumbing | 1 | 5, 6, 10b, 13 |
| 5 Comms presets / realism | 1, 2 | 6, 8 |
| 6 User model | 1, 5 | 12, 13 |
| **7 Propagation seam** | 1 | 8 (Earth occulter, frames), 10, 11, 14 |
| 8 Earth link | 1 (+ Moon PA kernels), 5 | — |
| 9 Δv / power / cost | 1; per-orbit values come from 10a, 11 (or literature) | final tradespace |
| 10a Halo/NRHO generation | 7 | 10a-H, 10b, 9, 14(d,e) |
| 10a-H Halo catalogue + geometry cache | 7, 10a | every sweep containing halos; 9 (Δv column) |
| §5 Ephemeris submodule | 7, §3 frame/epoch fixes; seeds from 10a / 11 | shortlist + final results for 10, 11, 14; per-orbit Δv and eclipse data for 9 |
| 10b CPNT evaluation | 10a, 4 | — |
| 11a ELFO frozen | 7 | 9, 14(f) |
| 11b Low frozen + SH gravity | 7, 11a's integrator | 9, 14(a,b) |
| 12 Terrain mask | 6 | 8, 10a dwell, 13 |
| 13 Imaging | 6, 12, (4) | — |
| 14 Gravity-exploiting | depends on reading: 10a, 11a, or 11b | — |

**Suggested sequencing:**
1. **Week 1:** items 1–4 plus the §3 fixes (items 3 and 4 remain). You get a working lunar Kepler/ELFO study with correct caching and a lunar anchor set.
2. **Week 2:** items 7, then 5 and 8. Comms becomes credible, and you can ingest externally generated ephemerides.
3. **Weeks 3+ (in parallel):**
   - 10a, then 10a-H (the halo catalogue and per-orbit geometry cache, before any halo sweep), then 10b (halo/CPNT, the competition differentiator);
   - 11a;
   - 6 + 12 (users and terrain);
   - 9 (cost/Δv).
4. **Later:** 11b, 13, and 14(a–c), unless imaging is a judged requirement; if it is, pull 13 forward.
5. **Near the end:** refactor `plot/` to read new results (see "Fix before running sweeps"), then `run_awake.py` and the `.bat` file (see "Keep-awake launcher").

---

## 7. Decisions to make before writing code

Ordered by how much downstream work each one blocks.

1. **Figures of merit and thresholds.** No numeric requirement exists in your R3 notes. Pull the RASC-AL theme, the LCRNS SRD / Reference Constellation 3.1, and LNIS V4, then follow stakeholders → goals → metrics (`tradespace.md:58`) and keep to about 7±2 architectural decisions.
2. **Propagation backend.** Tudatpy, GMAT-to-ephemeris, orekit, or a custom scipy CR3BP integrator. Recommended: precompute ephemerides offline and ingest them (item 7).
3. **CPNT definition.** One-way broadcast, two-way, or timing; the user classes; and how the relays themselves are navigated and timed (ODTS and clock class).
4. **Interest #3 interpretation** (item 14, readings a–f). If you meant libration-point orbits (e) or apsidal-locked ELFOs (f), most of the research risk disappears.
5. **Comms baseline.** Bands; LNIS conformance; Earth network; whether DTN store-and-forward is credited.
6. **Sites and users.** Surface sites, rover envelope, terminal classes, orbital users.
7. **Imaging requirements.** Dedicated or hosted; GSD and revisit targets.
8. **Cost metric.** Launch count, mass, or dollars.

---

## 8. Handy reference values (verify before citing)

| Quantity | Value | Note |
|---|---|---|
| μ_Moon | 4902.800 km³/s² | DE440 |
| Mean radius | 1737.4 km | IAU |
| Sidereal rotation / orbit | 27.3217 d | Synchronous rotation |
| Synodic month | 29.53 d | Lighting cycle |
| Earth–Moon distance | ≈ 356,500–406,700 km | Nearly constant compared with Mars–Earth |
| Moon Hill radius | ≈ 61,500 km | a·(m/3M)^(1/3) with a = 384,400 km |
| "Lunar-stationary" radius | ≈ 88,450 km | Outside the Hill sphere, so not viable |
| Earth–Moon L1 / L2 distance from Moon | ≈ 58,000 / 64,500 km | |
| Gateway NRHO (9:2, southern) | Perilune radius ≈ 3,200–3,400 km (altitude ≈ 1,500–1,700 km); apolune radius ≈ 70,000 km; period ≈ 6.56 d | Apolune over the south pole |
| Lunar libration amplitude | ≈ ±7.9° longitude, ±6.7° latitude | Sets Earth visibility at near-limb sites |
| SPICE kernels to add | `moon_pa_de440_*.bpc`, `moon_de440_*.tf`, Earth high-precision PCK, `earthstns_itrf93` | Current: `naif0012.tls`, `pck00011.tpc`, `de440s.bsp` |
| Optical lunar demos | LLCD 622 Mbps downlink; O2O ≤ 260 Mbps | From your notes |

---

## Completed and scrapped

Nothing here needs work. Trim this part once the refactor is done; agents and docs that cite §3 or §4 item 1 will need updating then.

### Completed

- **2026-12-30:** §4 item 2, the Mars atmosphere and dust model removed.
- **2026-12-30:** §4 item 5, first part. `max_rate_bps` exists with placeholder values, and ISLs use the receiver's hardware.
- **2026-12-30 to 12-31:** §4 item 7, most of it. `ephemeris.get_states` is the single state reader, and the config, labels and ISL cache accept any orbit type.
- **2026-12-30:** §4 item 8, first part. Relays count only while they can see Earth, and each satellite has its own Earth vector on the shared time grid.
- **2026-12-31, sweeps:** labels, spacecraft columns, mixed ISL types, empty studies and orbits below the surface.
- **2026-12-31, config checks:** time steps as long as the run, negative losses, a missing `bus`, missing payload keys, and repeated designs all stop at load now.
- **2027-01-01:** solar arrays resized for sunlight at the Moon, Mars orbit insertion removed, Earth terminals resized, and the baseline's user radius cut from 500 km to 50 km.
- **2027-01-01:** Mars wording in the comments of `presets.py`, `throughput.py`, `cost.py` and `constellation.py` replaced with lunar equivalents, except where it records where a value came from, and results from before the refactor deleted.
- **2027-01-01:** every limit moved into one requirements file, and results say whether a design passes each one.
- **2027-01-01:** the Mars atmospheric loss removed from the `optical` surface link.

### Scrapped TODOs: superseded by the ephemeris catalogue

**Decision (2026-12-29):** halo, cycler, and low lunar (including frozen) orbits will be generated offline and stored as SPICE SPK files plus a manifest (§5). The trade study will only read them. Do not spend time on the items below, because the code they fix is being replaced. Rows marked **done** were completed on 2026-12-30, ahead of the catalogue.

| Scrapped TODO | Where it was | What replaces it |
|---|---|---|
| Add body, propagator, and epoch to the `$TMPDIR` state-cache keys | §3 item 1 | **Done:** caches deleted |
| Add ω and ν to the ISL NPZ filename | §3 item 2 | **Done for Kepler orbits:** the file name is a hash of the elements, epoch, grid, names and `GEOMETRY_VERSION`. An SPK type must put a content hash in `state_inputs` |
| Vectorize or cache the poliastro propagation | §4 item 7 | **Done:** loops, `orbit_utils.py` and poliastro removed; `ephemeris.get_states` is the only state source. SPK reading is still to do |
| Update `migrate_isl_cache.py` | §4 item 7 | **Done:** script deleted |
| Update the `plot/` ID-string parsers and retune the 17,031 km classifiers | §1 item 7, §4 item 7 | Read the CSV's `shell_<n>_*` columns; see "Fix before running sweeps" |
| Retune the flat insertion and stationkeeping Δv in `cost.py` | §4 item 9 | Per-orbit manifest values. The rest of item 9 still stands |
| Repair `widest_path_dte.py` and `plot_lagrange_geometry.py`, including the Moon radius used in Mars occultation checks | "Left from the Mars version" | **No longer scrapped (2027-01-01):** refactor for lunar use; see "Relay paths to Earth" |
| Full `CentralBody` object | §4 item 1 | Keep `constants.py`. Three-body and lunar-gravity dynamics go in a separate `orbit_gen/` directory that writes SPK files (§5) |

**Not scrapped, and done on 2026-12-30:** §3 items 3 and 5–9, dust removal (§4 item 2), placeholder rate caps (§4 item 5), and Earth-visibility gating (§4 item 8).

## 3. Latent defects to fix *before* trusting any lunar numbers

Found in the original code. Fixed items are kept short, because other files cite their numbers. Open work is in **bold**.

1. Caches not keyed on the physics. *Fixed: temporary caches deleted; the ISL file is named by a hash of its inputs.* `GEOMETRY_VERSION` must still be bumped by hand.
2. ISL file name omitted argument of periapsis and true anomaly. *Fixed by the same hash. `constellation_id` now covers them too.*
3. No absolute epoch for coverage or ISL. *Fixed: `sim_settings.epoch` is used everywhere.*
4. Radius and day length defined in several places. *Fixed: `constants.py` is the single source.* The `CentralBody` object is scrapped (§4 item 1).
5. PNT axes fixed in inertial space. *Fixed: computed per user and timestep, including at a pole.*
6. ISL capacity ignored the receiver, and terminal counts were not enforced. *Fixed.* **Open: ISLs have no range, pointing or slew limits.**
7. Inclination and sites were measured from Earth's equator, not the Moon's. *Fixed: sites use SPICE `IAU_MOON`, and elements are measured in the lunar axes frozen at the epoch. Results barely moved, because the old code tilted orbits and sites together.*
8. DTE geometry computed from the Moon's centre. *Fixed: each satellite has its own range, direction and occultation test.*
9. DTE used a separate time grid. *Fixed: one shared grid.* **Open: no user-to-Earth metric has been built on it.**
10. Environment gaps. *Fixed: `requirements.txt` lists the third-party imports, and poliastro is no longer used.* **Open: `run_awake.py` and `run_meliora_phases.bat` are Windows-only;** see "Keep-awake launcher".
11. Mars artifact `.cache/coverage_states/`. *Removed 2026-12-31.*

### §4 item 1, finished

#### 1. Central-body abstraction and constant swap (H F G C I)
*(The `CentralBody` object is scrapped: see "Scrapped TODOs" above. The constant swap and the §3 fixes are done.)*

- **Change:**
  - Create one `CentralBody` object holding μ = 4902.800 km³/s², R = 1737.4 km, sidereal rotation 27.3217 d, the SPICE ID (`MOON`/301), and the body-fixed frame name.
  - Route the constants in `constants.py` (`MOON_RADIUS_KM`, `LUNAR_DAY_SECONDS`) through it.
- **Unknowns:** none of substance. Decide whether the study needs a Moon-fixed frame (yes, if items 11–14 are in scope; see item 8).
