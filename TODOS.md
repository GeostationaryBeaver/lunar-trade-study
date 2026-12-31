# TODOs: Adapting `mars-satellite-model` for a Lunar Trade Study

### Refactors Beyond Basic Functionality

#### Mars-only legacy modules
*(Scrapped: see "Scrapped TODOs" at the top.)*

- **Change:** `src/widest_path_dte.py` (Sun–Mars Lagrange hubs) and `plot/plot_lagrange_geometry.py` still import, but they are no longer correct.
  - Both assume Mars-exclusive functionality (e.g., run() method in `widest_path_dte.py` passing in Mars-specific geometries)
  - Code related to inter-satellite visibility can be reused for satellites in LLO, but refactoring is needed to move from areo-X orbits to Halo orbits of different types.
- **Unknowns:** whether anything from the Lagrange relay chain is reused (see §1 item 1).

#### Fixed loss margin for surface terminals (C)
- **Done 2026-12-30:** the Mars dust model is gone from the code and the lunar config. Configs that enable dust stop with an error.
- **TODO:** replace it with a simple fixed loss margin, e.g. for dust settling on surface terminals. `prox_losses` already accepts a fixed dB value.
- The `optical` proximity preset still includes a 5 dB "atmospheric" term from Mars. Remove it when the presets are sourced (§4 item 5).

#### Polar Walker RAAN spacing (C)
*(Scrapped: see "Scrapped TODOs" at the top.)*

- **Change:** `Shell.to_satellite_dicts` spaces RAANs by 360°/P (`constellation.py:78`). The method assumes you're only creating walker shells, which doesn't apply to this trade study.
- TODO: refactor to be representative of the orbits swept in our architecture

#### ISL link selection: optimize the connect-first rule (C)
- **Decision (2026-12-29):** each satellite keeps at most `crosslink_terminals` ISLs (3 for now), chosen "connect-first". Pass 1 goes through links from strongest to weakest and accepts only those that join satellites not already connected through others. Pass 2 fills the spare terminals with the strongest remaining links. This is a modelling stand-in for an operator who plans links to keep the network connected, not an industry standard or Starlink's known method.
- **Limitation:** links are chosen again at every timestep, and repointing is treated as instant and free. Real optical terminals need time to slew and acquire.
- **TODO (later, light optimizations):**
  - Keep existing links unless a new one is clearly better, to reduce switching.
  - Charge a setup delay when a satellite changes partners.
  - Compare against a fixed +Grid-style pattern for regular low-orbit planes, and against planned link schedules (contact plan design) for mixed halo/low-orbit fleets.
- **No connectivity guarantee.** A small repair step joins stranded satellites when it can. Measured on the 15-satellite config with its failure rates, the network splits in 0% of timesteps with 3 terminals per satellite, 0.1% with 2, and 22.4% with a random mix of 1, 2 and 3 (about a quarter of those splits were avoidable). With mixed counts, a repair can also separate satellites that were joined, though it gains far more connections than it loses.
- **Speed:** at 40 satellites, a timestep can take tens of ms when terminals are scarce (worst seen 171 ms). It is fast at 3 terminals each.
- **Unknowns:** slew and acquisition times for the chosen terminals; whether all terminals should be powered continuously, as `power.py` assumes.

### Scrapped TODOs: superseded by the ephemeris catalogue

**Decision (2026-12-29):** halo, cycler, and low lunar (including frozen) orbits will be generated offline and stored as SPICE SPK files plus a manifest (§5). The trade study will only read them. Do not spend time on the items below, because the code they fix is being replaced. Rows marked **done** were completed on 2026-12-30, ahead of the catalogue.

| Scrapped TODO | Where it was | What replaces it |
|---|---|---|
| Add body, propagator, and epoch to the `$TMPDIR` state-cache keys | §3 item 1 | **Done:** caches deleted |
| Add ω and ν to the ISL NPZ filename | §3 item 2 | **Done for Kepler orbits:** the file name is a hash of the elements, epoch, grid, names and `GEOMETRY_VERSION`. Add SPK content hashes when SPKs arrive |
| Vectorize or cache the poliastro propagation | §4 item 7, "Runtime" below | **Done:** loops, `orbit_utils.py` and poliastro removed; `ephemeris.get_states` is the only state source. SPK reading is still to do |
| Walker RAAN spacing in `Shell.to_satellite_dicts` | "Polar Walker RAAN spacing" above | Shells list catalogue orbit IDs |
| Relax the `altitude_km` requirement and extend the Kepler identifier | §4 item 7 | Same catalogue-based shells |
| Update `migrate_isl_cache.py` | §4 item 7 | **Done:** script deleted |
| Update the `plot/` ID-string parsers and retune the 17,031 km classifiers | §1 item 7, §4 item 7 | Add `family` and `member` CSV columns and read those |
| Retune the flat insertion and stationkeeping Δv in `cost.py` | §4 item 9 | Per-orbit manifest values. The rest of item 9 still stands |
| Repair `widest_path_dte.py` and `plot_lagrange_geometry.py`, including the Moon radius used in Mars occultation checks | "Mars-only legacy modules" above | Retire both |
| Full `CentralBody` object | §4 item 1 | Keep `constants.py`; gravity models belong in the generator |

**Not scrapped, and done on 2026-12-30:** §3 items 3 and 5–9, dust removal (§4 item 2), placeholder rate caps (§4 item 5), and Earth-visibility gating (§4 item 8).

### Next up

#### Speed: arrays, geometry reuse, then Numba
Benchmarks at 15 / 40 satellites and 11,803 timesteps, in ms. Numba is multi-threaded and excludes 0.1–0.7 s of compile time per function.

| Hot spot | Original | NumPy | Numba | Use |
|---|---|---|---|---|
| Visibility geometry (per call) | 2542 / 3815 | 45 / 121 | 5.8 / 13.7 | NumPy |
| ISL pair check | 4090 / 29853 | 32 / 225 | 1.7 / 5.6 | NumPy; Numba if large |
| ISL capacity | 1293 / 10788 | 10 / 117 | 1.4 / 15 | NumPy |
| Routing, 3-link graph | 327 / 561 | 54 / 884 | 2.9 / 17 | Numba |
| PNT solve | 702 / 1611 | 37 / 99 | 0.2 / 0.5 | NumPy |

1. Return visibility as arrays instead of per-satellite dicts. The rest depends on this.
2. Convert the ISL check, capacities, PNT and DTE to chunked NumPy (a full (T, S, S) float64 array is 1 GB at 80k steps and 40 satellites).
3. Compute geometry once per architecture and reuse it for every Monte Carlo sample. Failures don't move satellites. With Numba, this cut a 15-satellite sample from 8.45 s to 8.2 ms, excluding propagation. Link selection still has to rerun per sample.
4. Use Numba for routing (one array-based Dijkstra per source user) and link selection (not benchmarked). Do not use a maximum spanning tree for routing: it needs symmetric capacities. List `numba` in `requirements.txt`; it was only installed through poliastro.
5. Add processes across architectures only if sweeps are still slow.

#### Fix before running sweeps
- **`constellation_id` omits argument of periapsis and true anomaly,** and `config_name` is the same for every sweep row. Designs that differ only in those get identical labels in the CSV. This matters for frozen and halo sweeps.
- **More than 5 `spacecraft:` entries crashes the CSV writer** and loses the row, even if some entries are unused.
- **Variants mode silently drops designs that mix ISL types.** The link model now handles mixed types, so the filter may not be needed.
- **Empty studies exit 0** with an empty CSV.

#### Reject bad configs at load
These still produce a 0% or empty result with exit code 0:
- a misspelled spacecraft key such as `dte_comms` or `proximity_comms`, which is treated as "no payload" (the most likely one)
- `.nan` in a loss list
- `n_samples: 0` with Monte Carlo on

Also replace the time-key check, which matches substrings: it would reject a future key such as `lifetime_years` and accept `dt_s`.

### Known limitations that remain (tracked elsewhere)

- **Two-body orbits only.** No Earth third-body pull and no lunar gravity harmonics, so there are no halo, NRHO, cycler or frozen orbits until SPKs can be read (§4 item 7, §5).
- **Mars cost model (§4 item 9).** Δv, launch vehicle, and dry-mass regression; "launches" is relative only.
- **Placeholder rate caps (§4 item 5).** 1 Gbps for Ka-band and optical DTE, 10 Gbps for optical ISLs, all without a source. In the baseline config every working path hits the 1 Gbps proximity cap, so throughput percentiles cannot rank designs; the percentages above threshold still can. `uhf_electra`, `x_band`, `x_band_compact` and `optical` proximity have no cap.
- **User-to-DTE is not user-to-Earth.** It ends at a relay that can see Earth and leaves out that relay's own rate to Earth.
- **No capacity sharing** between users on one relay or link (§4 item 5).
- **All ISL terminals are powered all the time** in `power.py`.
- **`GEOMETRY_VERSION` in `ephemeris.py` must be bumped by hand** whenever the geometry changes, or old ISL files will be reused.
- **PNT (§4 item 10b).** No clock state, and near-singular geometry can still give very large finite errors.

---

**Repo assessed:** `R3/lunar-trade-study/` (fork of C. Lieberman's `mars-satellite-model`, commit `b7ac7ac`)
**Date:** 2026-12-22 (last updated 2026-12-30)
**Scope:** What has to change for the tool to survey (1) CR3BP halo/NRHO orbits for CPNT, (2) low-maintenance frozen lunar orbits, (3) orbits that use the irregular lunar gravity field, and (4) the comms (orbiter–orbiter, orbiter–base, orbiter–rover, orbiter–Earth) and imaging performance of each architecture.

All file references are relative to `lunar-trade-study/`. Line numbers in §1–§4 predate the 2026-12-30 refactor, so search by name instead.

---

## 1. Bottom line

1. **The "Lagrange relay" cannot be reused for halo orbits.** `src/widest_path_dte.py:121-132` places Sun–Mars and Sun–Earth **L4/L5** relays by rotating each planet's SPICE position ±60° about the ecliptic pole. There are no dynamics, no L1/L2, and no Earth–Moon system. It is a standalone heliocentric trunk analysis, and `main.py` never imports it (`configurations/meliora-reference/legrange.yaml` is an ordinary Keplerian shell at 17,031 km). Treat it as reference for the *widest-path relay-chain idea* and retire the rest.
2. **Every orbit in the pipeline is two-body Keplerian.** *(Still true, but the three loops below were replaced by `ephemeris.get_states` on 2026-12-30.)* `src/orbit_utils.py:12-20` calls `Orbit.from_classical(Moon, Moon.R + altitude_km, ...)`, and it is propagated with poliastro's default two-body propagator in **three duplicated loops**:
   - `roi_coverage.py:254-266`
   - `isl_performance.py:162-186`
   - `dte_performance.py:291-316`

   The repo has no J2, no third body, and no higher-degree gravity. Three of your four interests (halo, frozen, and mascon-exploiting orbits) therefore cannot be represented at all today.
3. **The downstream physics is mostly reusable.** Visibility, ISL feasibility, widest-path routing, link budgets, PNT covariance, and the Monte Carlo failure model consume **state vectors** (`r_sat`, `v_sat`, shape `(T, N, 3)`, km, body-centred inertial), not orbital elements. If states arrive from an outside source, most of the evaluation stack keeps working. **The single most valuable change is building one propagation "seam"** (§4, item 7) that accepts precomputed ephemerides. Almost every hard item below depends on it.
4. **Comms needs real work, but it is incremental.**
   - The link-budget core (`throughput.py`) is generic.
   - What is missing:
     - lunar-appropriate presets
     - separate surface terminals for bases vs. rovers
     - receiver-side hardware in the ISL budget
     - an Earth-visibility check on relay "sinks"
     - an Earth ground-station model
     - a terrain mask
     - rate caps
5. **Imaging does not exist anywhere in the repo.** A repo-wide search for `imag|camera|GSD|swath|resolution` hits only plot filenames and docstrings. It has to be written from scratch, but `roi_coverage.py:463-469` already computes off-nadir angle, which is the main geometric input.
6. **Your interest #3 is the least defined, and how hard it is depends entirely on what it means.** Settle the definition before writing any code (§4, item 14). One reading, "unstable but locked to the Moon", describes libration-point orbits almost exactly. Under that reading it folds into item 10 and is no longer research-grade.
7. **There is no Keplerian lunar-stationary orbit.** The synchronous radius (≈ 88,450 km) lies outside the Moon's Hill sphere (≈ 61,500 km). Its functional replacement is **Earth–Moon L1/L2 libration-point orbits**. The Moon is tidally locked, so these hover roughly over the nearside or farside; this is why Queqiao and Queqiao-2 use them as farside relays. The `plot/` archetype classifiers keyed on 17,031 km must be replaced by orbit-family classes (LLO, ELFO, frozen, NRHO, L1/L2 halo, DRO), not just retuned.

---

## 2. What the existing code does (inventory, for orientation)

*(Describes the code before the 2026-12-30 refactor. See `agent_summary.md` §4.7 for the current modules.)*

| Layer | Module(s) | What it does today | Lunar reusability |
|---|---|---|---|
| Config / design vector | `constellation.py` | `Shell` = classical elements + Walker (P, S, F) + optional longitude cluster. YAML modes are `manual`, `sweep` (Cartesian product), and `variants`. | Keep the modes. The `Shell` schema must grow an `orbit_type` (§4, item 7). |
| Propagation | `orbit_utils.py` + 3 loops | poliastro two-body around the Moon (Mars upstream). The epoch is `Time.now()` (`roi_coverage.py:250`). | Replace. |
| Users | `roi_coverage.py:104-161` | 4 fixed points: one site plus 3 points at ROI km on bearings 0/120/240°. Spherical body with a simple Z-axis spin. Elevation mask only. | Replace with multi-site/class users. |
| Link budget | `throughput.py` | RF: rate from Eb/N0 margin. Optical: photons/bit. FSPL + derating + additional losses. Mars dust terms. | Core reusable; strip dust and add rate caps. |
| Network | `network_performance.py` | Widest-path (max-min) Dijkstra over the ISL graph each timestep. Outputs U2U and U2DTE-sat P5/P50/P95 and % above threshold. | Reusable; needs sink gating, latency, and user classes. |
| ISL | `isl_performance.py` | LOS + spherical occultation, O(S²) per step, cached NPZ including light-time `tau_s`. | Reusable once fed lunar states. |
| DTE | `dte_performance.py` | SPICE (`de440s`, `pck00011`, `naif0012`) Earth vector from `MOON` (`MARS BARYCENTER` upstream). Earth is a point; no ground stations. | Moderate rework. |
| PNT | `pnt_performance.py` | Static weighted-least-squares covariance on ENU, no clock state, DEM vertical prior, worst-case σ across visible sats. | Needs significant upgrades for halo CPNT (§4, item 10). |
| MC | `monte_carlo.py` | Bernoulli subsystem failures plus Mars dust sampling (MSL τ bins). | Keep failures; replace dust. |
| Cost | `cost.py`, `power.py`, `presets.py` | "Cost" = fractional Falcon Heavy launches. Flat 1000 m/s MOI and 150 m/s lifetime Δv. Mars-orbiter dry-mass regression. No eclipse model. | Rework (§4, item 9). |
| Anchors | `configurations/meliora-reference/lit_*.yaml` | 9 Mars literature architectures, each a like-for-like config. | Pattern to copy for lunar anchors. |
| Plots | `plot/*.py` | CSV post-processors. Mars archetypes (areostationary, areosynchronous, Walker) and regex-parsed constellation IDs. | Rework labels and parsers. |

---

## 3. Latent defects to fix *before* trusting any lunar numbers

Each one would silently corrupt a lunar study. Most are cheap to fix and belong in Tier 1. Items 7 (frame), 8 (DTE geometry), and 9 (shared time grid) are moderate and are best done together with items 7–8 of §4.

1. **The caches are not keyed on the physics.** *(Done 2026-12-30: temp caches deleted; the ISL file is keyed on a hash of its inputs.)*
   - What happens: the coverage and ISL state caches (`$TMPDIR/moon_2body_ephem_cache_roi_v2`, `moon_2body_isl_ephem_cache_v2`) are keyed on elements and sim settings plus a version string, but **not on central body, μ, force model, or epoch** (`roi_coverage.py:196-223`, `isl_performance.py:25-48`). The version bump keeps Mars states out, but any future change to the propagator or body will again load stale states unless the version is bumped by hand.
   - Fix: add body, propagator, and epoch to the keys.
   - A third, **persistent** cache, `results/isl_runs/*.npz` (`network_performance.py:128-141`), is keyed on the geometry-only ID plus duration and step. It is the one most likely to collide; see item 2.
2. **The ISL NPZ filename omits argument of periapsis and true anomaly.** *(Done 2026-12-30: temp caches deleted; the ISL file is keyed on a hash of its inputs.)*
   - What happens: `Constellation.identifier`, at `constellation.py:136-191`, builds the name from alt/e/i/RAAN/Walker only. Two constellations that differ only in phasing **collide on the same cache file**. `_ensure_isl_npz` (`network_performance.py:144-172`) loads any existing file without checking it.
   - Why it matters more here: this is harmless for Mars Walkers but fatal for halo-phase or ELFO-phase sweeps.
3. **There is no absolute epoch for coverage or ISL.** *(Done 2026-12-30: `sim_settings.epoch` is used everywhere.)*
   - What happens: both use "now" (`roi_coverage.py:250`, `isl_performance.py:278`). Only DTE uses a fixed SPICE epoch.
   - Why it matters more here: lunar work needs one fixed epoch everywhere, because Earth/Sun geometry, libration, and Moon-fixed gravity all depend on it.

4. ~~**The radius and day length are defined in several places, with disagreeing values.**~~ *Resolved on `main`: `constants.py` is the single source (`MOON_RADIUS_KM`, `LUNAR_DAY_SECONDS`, `MOON_ROT_RATE_RAD_S`), and it matches poliastro `Moon.R` and SPICE `bodvrd`. The `CentralBody` object is still §4 item 1.*
5. **The PNT ENU frame is fixed in inertial space. This is an existing bug, not just a lunar concern.** *(Done 2026-12-30: axes are computed per user and timestep, including at a pole.)*
   - `pnt_performance.py:329` computes E/N/U once at t=0, from the centre site, and uses it for all four ROI users.
   - The site, however, rotates in the inertial frame (`roi_coverage.py:147`).
   - The Mars results are already affected: a 2-sol run spins the site about 720°.
   - A 27.3-day lunar run sweeps a full 360°, so for most of the run the "up" axis used by the DEM prior and the horizontal/vertical split is wrong.
   - Fix: recompute ENU per user per timestep.
   - Related: `_enu_basis_at_site` (`roi_coverage.py:164-175`) falls back to an arbitrary "north" at exactly ±90° latitude. Azimuth, and therefore any future horizon mask, is meaningless for a site placed exactly on the pole. Offset south-pole sites slightly (the current config uses −85°) or handle the pole explicitly.
6. **The ISL edge capacity ignores the receiver.** *(Done 2026-12-30: receiver hardware is used and `crosslink_terminals` is enforced. Range and slew limits are still open.)*
   - Each directed edge i→j is rated using only satellite i's preset (`network_performance.py:543-563`).
   - That includes the preset's *receive* aperture and noise temperature, so the actual receiver's hardware is never used.
   - Mixed fleets will be misrated, for example a halo relay with a big dish talking to a smallsat in low orbit.

   **ISLs also have no range, pointing, or terminal-count limits** (`isl_performance.py:270`: "no pointing/max-range"). `crosslink_terminals` is read only by `power.py` and never by the network. Every line-of-sight pair therefore becomes a simultaneous edge, which badly over-credits mixed halo + LLO meshes. Enforce terminal count (and optionally max range or slew) when building the graph.
7. **The inertial axes are Earth-equatorial J2000, not aligned to the Moon.** This blocks any polar or south-pole result. *(Done 2026-12-30: sites use SPICE `IAU_MOON`, and elements are measured in the lunar axes frozen at the epoch. Results barely moved, because the old code tilted orbits and sites together.)*
   - `Orbit.from_classical` uses ICRS/J2000-aligned axes, so every YAML inclination and RAAN is measured against **Earth's equator**.
   - Surface sites spin about J2000 +Z.
   - Site longitude 0 is simply inertial +X at t=0, with no tie to the lunar prime meridian. The near side and far side are therefore undefined.
   - The Moon's spin axis is about 24° from J2000 +Z. As a result:
     - `inclination_deg: 90` is not a lunar-polar orbit.
     - A "south-pole" site is not at the lunar south pole relative to the SPICE Earth vector (J2000, `dte_performance.py:41`).
   - Fix: define orbits and sites in a Moon-aligned frame (MOON_PA/ME, or a lunar-equator-of-date inertial frame) and rotate to J2000 using SPICE at the shared epoch (§3, item 3).
8. **DTE geometry is computed from the body centre.** *(Done 2026-12-30: each satellite has its own range, direction and occultation test.)*
   - `_earth_direction_and_range_from_moon()` (`dte_performance.py:216-227`) returns one Moon-centre→Earth vector.
   - Every satellite uses the same link distance (`:455-457`).
   - The line-of-sight test assumes parallel rays.
   - This is fine at Mars range. For the Moon it is not: an NRHO apolune is about 18% of the Earth–Moon distance, so range errors reach about ±1.5 dB and the Earth-direction error reaches about 10°.
   - Fix: use the per-satellite satellite→Earth vector.
9. **The DTE time grid is separate from the network/PNT grid.** *(Done 2026-12-30: one shared grid.)*
   - In `simple_lunar_config.yaml`, DTE runs on 1 lunar day at 0.0005-lunar-day (≈ 1,180 s) steps from the fixed `dte_settings.epoch`.
   - Network and PNT run on `sim_settings.step_s` (200 s) steps from "now".
   - The two never line up, so **no end-to-end user→Earth metric can be built**.
   - `power.py` and `cost.py` also draw their DTE duty factors from the DTE grid.
   - Fix: put everything on one shared grid.
10. **The environment still has gaps.** *(poliastro was removed on 2026-12-30.)* *(`requirements.txt` and the README's Key Packages section now list every third-party import, with PyYAML under its pip name.)*
    - `run_awake.py` and `run_meliora_phases.bat` are Windows-only (TODO noted in `run_awake.py`).
11. **A Mars artifact should still be purged.** *(`for_teammate_tradespace/` and the Mars `results/main_runs/*.csv` were removed.)*
    - The committed `.cache/coverage_states/*.npz` (one cache file plus its `.json` sidecar), which nothing in the code references.

    Remove it so Mars and lunar outputs never mix.

---

## 4. Ranked changes (easiest → hardest)

Difficulty is relative. Tiers are ordered easiest to hardest, and so are the items within each tier. Item 7 is the exception: it is moderate in effort but is the **critical path**, so build it early in Tier 2 (see §6). Sub-items 10a/10b, 11a/11b, and the readings of 14 are tagged with their own tier where it differs from the parent. **"Unknowns"** are the questions to resolve *before* starting each item. **"Unlocks"** names which of your four interests the item serves: H = halo/CPNT, F = frozen, G = gravity-exploiting, C = comms, I = imaging.

### Tier 1: Mechanical (hours to a couple of days each)

#### 1. Central-body abstraction and constant swap (H F G C I)
*(The `CentralBody` object is scrapped: see "Scrapped TODOs" at the top. The §3 fixes still apply, except items 1–2.)*

- **Change:**
  - Create one `CentralBody` object holding μ = 4902.800 km³/s², R = 1737.4 km, sidereal rotation 27.3217 d, the SPICE ID (`MOON`/301), and the body-fixed frame name.
  - Route the constants in `constants.py` (`MOON_RADIUS_KM`, `LUNAR_DAY_SECONDS`, `MOON_ROT_RATE_RAD_S`) through it.
  - *(Done on `main`: SPICE now uses `bodvrd("MOON")` and a Moon-centred Earth vector, the constants are lunar and live in `constants.py`, and the YAML time keys are `duration_lunar_days` / `steps_lunar_days`. What remains is the object itself.)*
  - Do the §3 fixes here.
- **Unknowns:** none of substance. Decide whether the study needs a Moon-fixed frame (yes, if items 11–14 are in scope; see item 8).

#### 2. Remove the Mars atmosphere and dust model (C)
*(Done 2026-12-30: the optional lunar replacements below are still open.)*

- **Change:**
  - Delete or disable `MARS_DUST_BINS` (`presets.py:290-347`), the dust losses in `throughput.py:171-261`, and `_compute_prox_dust_loss_db` (`network_performance.py:283-312`).
  - Delete the dust Monte Carlo path:
    - `monte_carlo.py:28-190`, plus the dust draw inside `sample_failures_for_satellites`
    - `main.py:66, 306-336, 829-898`
    - the `dust:` blocks in the configs
    - `plot/dust_comparison.py`
  - Keep the failure Bernoulli model.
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
  - **Latency.** The ISL NPZ already stores light-time `tau_s` (`isl_performance.py:308-330`), but `network_performance.py:168-169` never loads it. Add end-to-end latency and hop count to the widest path.
  - **Per-user and per-class stats.** Today all (user, t) samples are pooled.
  - **Outage-gap statistics.** Add the maximum gap and the gap distribution for every link class. These matter more than mean throughput for the polar and far-side cases that motivate LunaNet.
  - Adding a CSV column touches four places in `main.py`: `ConstellationResult` (:85-157), the constructors (:469-552), `_get_fieldnames` (:558-650), and `_result_to_row` (:653-740).
- **Unknowns:**
  - Figures of merit and thresholds. **No numeric link-rate, latency, coverage, or PNT requirement exists in any of the R3 notes** (`esc-fy24-report-lunar-architecture-notes.md:189` says the same of the ESC report). They must come from the RASC-AL theme document, the LCRNS SRD, or LNIS V4.
  - Course method (`tradespace.md:7-9, 58`): fix stakeholders → goals → metrics first, then decide which outputs to build.

### Tier 2: Moderate (days to about a week each)

#### 5. Lunar comms presets and a link-budget realism pass (C)
*(Partly done 2026-12-30: `max_rate_bps` exists with placeholder values, and ISLs use the receiver's hardware. Sourced caps, new presets, adaptive modcod and capacity sharing remain.)*

- **Change:**
  - **Add presets:**
    - S-band proximity (LunaNet/LNIS baseline)
    - Ka-band proximity and trunk at LNIS-like frequencies
    - lunar-sized X/Ka DTE (0.5–1 m dish, a few watts to 10 W)
    - optical DTE patterned on LLCD (622 Mbps) and O2O (≤ 260 Mbps)
    - surface terminals at both ends of the class spectrum (see item 6)
  - **Add a per-terminal `max_rate_bps`.** Today the rate is uncapped. I ran the repo's own `throughput.estimate_data_rate` at 384,400 km with the inherited `DTE_PRESETS`. Each preset is calibrated to Mars range (`ka_band` gives 5.0 Mbps at 225×10⁶ km). At lunar range they return:

    | Preset | Rate at 384,400 km |
    |---|---|
    | `ka_band` | ≈ 1.7 Tbps |
    | `optical` | ≈ 8.6 Tbps |
    | `optical_100` | ≈ 135 Tbps |

    All three are nonsensical. Real lunar terminals are modem-limited at tens of Mbps to about 1 Gbps.
  - **Adaptive modcod is required, not optional.** The free-space path loss swing between an LLO-to-surface link (≈ 100 km) and an NRHO-to-surface link (≈ 70,000 km) is about 57 dB. A single fixed Eb/N0 threshold cannot represent both, so use a rate-vs-margin table with the cap above.
  - **Add receiver-side G/T to ISL edges** (§3, item 6).
  - **Add capacity sharing.** `network_performance.py` gives every user the full widest-path bottleneck. Nothing divides a relay's or edge's capacity among the users sharing it. With a base plus several rovers on one relay, the reported throughput is optimistic. A per-satellite TDMA/FDMA share is the simple fix; a max-flow over all users is the better one.
- **Unknowns:**
  - Baseline band(s). Your notes leave "which redundant RF band?" open (`Asael__Earth-Moon_Comms_Claude.md:173-176`; Ka was suggested because S and X are congested).
  - The realistic lunar optical ceiling. This is also an open question in your notes.
  - Whether the study must conform to LNIS frequencies and waveforms. Conforming strongly constrains the presets, and the ESC notes say proposals should be framed as interoperable commercial services (`esc-fy24…:65, 180`). Confirm the current LNIS version: your notes cite V4, but a newer revision may exist.
  - The frequency plan. Use LNIS/SFCG allocations as a starting point (S-band proximity near 2.0/2.2 GHz, Ka-band near 23/27 GHz, and the Augmented Forward Signal near 2492 MHz). Verify these against the current LNIS document before using them.

#### 6. Surface user model: bases vs. rovers vs. multiple sites (C I)
- **Change:**
  - Replace the four-point ROI (`roi_coverage.py:104-135`, plus `n_users = 4` hard-coded at `main.py:276`) with a **user list**. Each entry gets a class (`base` | `rover` | `orbiter-user`), its own terminal preset (gain, power, G/T), and either a fixed location or a **time-tagged trajectory** (rovers).
  - Split proximity links into forward and return, since a rover-class transmitter is the bottleneck on return.
  - Today the surface end is baked into the *satellite's* proximity preset (e.g. the lander antenna in `presets.py:55-88`). Decouple it.
- **Unknowns:**
  - Candidate sites (south-pole ridge, Shackleton rim, far side?).
  - Rover traverse envelope and terminal class (omni or low-gain vs. a steerable dish).
  - Base terminal size and power.
  - Whether orbital users (e.g. Gateway, landers in descent) are in scope for comms or PNT.

#### 7. The propagation seam: precomputed ephemeris ingestion (H F G, **critical path**)
*(Partly done 2026-12-30: `ephemeris.get_states` is the single state reader, with a Kepler backend. SPK reading and catalogue-based shells are next. See also "Scrapped TODOs" at the top.)*

- **Change:**
  - Collapse the three duplicated propagation loops into **one** function, roughly `propagate_states(sat, t_grid_s, epoch) -> r[T,3], v[T,3]` in Moon-centred inertial (km, km/s).
  - Dispatch it on a new `Shell` field `orbit_type: keplerian | ephemeris_file | cr3bp | sh_gravity`.
  - The first non-Kepler type should be **`ephemeris_file`**: read a tabulated state history (CSV/NPZ, or a SPICE SPK via `spkezr`).
  - Make the ISL and DTE modules reuse the coverage state cache instead of re-propagating.
  - Relax the hard requirement on `altitude_km` (`constellation.py:228-229`; direct indexing at `roi_coverage.py:198-200, 313-315` and `isl_performance.py:32-34, 169-171`).
  - Update the identifier and cache key (§3, items 1–2), and every ID-string parser:
    - `network_performance.py:112-125` (`_geometry_only_id`)
    - `src/migrate_isl_cache.py`
    - `plot/comms_trades.py`, `mc_analysis.py`, `csv_to_variants.py`, `dte_trades.py`, `classify_archetypes.py`, `fix_constellation_ids.py`, `compare_deterministic_mc.py`
  - **Vectorize while you're in here.** Today each module propagates satellite by satellite, step by step in Python. Visibility builds a dict per (user, t, sat), and the ISL check is an O(S²) Python double loop. Lunar runs need 4k–80k steps against about 290 now, and the Monte Carlo multiplies that, so unvectorized this becomes impractical.
- **Why this first:**
  - It decouples **trajectory generation** (hard, specialist, often done once offline in a tool such as GMAT, tudatpy, or a custom CR3BP script) from **architecture evaluation**, which is what this repo is good at.
  - Every halo, frozen, and mascon study then becomes "generate ephemeris → drop the file in → run the existing pipeline."
- **Unknowns:**
  - **The propagation backend choice.** Poliastro is archived and not installed; the candidates are tudatpy, GMAT batch, orekit, or custom scipy. This choice also governs items 10–14.
  - The frame convention: Moon-centred J2000 vs. a Moon-aligned inertial frame. This is blocking; see §3, item 7.
  - How Walker-style phasing generalises to non-Kepler families. "Planes × sats/plane × F" means nothing for a halo; you need "family member × phase-along-period".
  - **Time step and compute budget.**
    - The step has to resolve the fastest dynamics in the fleet: LLO periods are about 2 h, and an NRHO perilune passage takes only hours.
    - A mixed fleet on one fixed grid therefore needs roughly 30–60 s steps over 27+ days, about 40–80k steps.
    - ISL feasibility costs O(S²) per step in pure Python.
    - Decide between per-orbit adaptive output with interpolation onto a common grid, and a coarse grid with dense windows.

#### 8. Orbiter–Earth link: Earth visibility, ground stations, Moon-fixed frame (C)
*(Partly done 2026-12-30: relay sinks are gated on Earth visibility, with per-satellite Earth vectors on the shared grid. Ground stations, PA/ME kernels, Earth as a second occulter, surface DTE and Sun exclusion remain.)*

- **Change:**
  - **Gate relay sinks on Earth visibility.** `network_performance.py:256-257, 523-529` marks *any* satellite with `dte_comms != none` as a sink, and `_widest_path_to_sinks` (:320-376) routes to it without checking that it can see Earth. On Mars this was masked by the separate DTE module; for the Moon it falsely credits far-side relays with a trunk.
  - **Add an Earth ground-station set** (DSN, NSN/commercial, optical sites). This needs Earth rotation via the high-precision Earth PCK, per-station elevation masks, and, for optical, weather.
  - **Make the Earth a second occulter** for L2-side geometry.
  - **Load the Moon PA/ME frame kernels** (`moon_pa_de440_*.bpc` + `moon_de440_*.tf`). The site, libration, and Earth-elevation-from-surface calculations need them, and so do items 11–13.
  - **Add direct-to-Earth from surface users** as a separate link class. Visibility depends on where the site sits:
    - The central nearside always sees Earth.
    - The far side never does.
    - Near-limb sites, including the south-pole region, see Earth only intermittently. Libration (about ±7.9° in longitude and ±6.7° in latitude) and terrain decide when, so these sites need item 12.
  - **Give L1/L2 halo relays a size parameter.** Halo amplitude decides whether the Moon blocks the relay from Earth's view; this is the design driver behind Queqiao's large L2 halo. Make it an explicit design parameter.
  - Add a Sun-exclusion check. Today it exists only in `widest_path_dte.py`.
  - Use per-satellite Earth vectors and the shared time grid (§3, items 8–9).
- **Unknowns:**
  - Which Earth network is assumed (DSN, NSN commercial, or LunaNet providers).
  - Whether surface DTE is allowed or the architecture is relay-only.
  - Whether DTN (store-and-forward) should be credited. If so, the metric changes from instantaneous throughput to data delivered per day.

#### 9. Cost, power and mass for lunar orbits (H F G C I)
*(Flat Δv figures are scrapped, not retuned: see "Scrapped TODOs" at the top.)*

- **Change:**
  - **Orbit-dependent Δv.** Replace the flat 1000 m/s MOI and 150 m/s lifetime figures (`cost.py:50-55`) with insertion Δv per orbit family plus **stationkeeping Δv/yr × mission life**.
    - Typical published magnitudes:
      - NRHO insertion is a few hundred m/s on a fast direct transfer, but only tens of m/s on a 3–4-month ballistic lunar transfer like CAPSTONE's. Transfer time vs. Δv is a real trade axis.
      - LLO insertion is roughly 0.8–1 km/s.
      - NRHO stationkeeping is about 1 m/s/yr or less deterministic (a budget of up to ≈ 10 m/s/yr).
    - An unfrozen LLO can need tens to hundreds of m/s/yr.
    - Verify each figure against sources before use.
  - **Launch vehicle.** Switch it to TLI capacity.
  - **Dry-mass regression.** Replace the Mars-orbiter regression (`presets.py:404-413`) with a lunar or smallsat set (LRO, LADEE, CAPSTONE, Lunar Pathfinder, …). The current fit bakes in solar-array sizing for Mars-distance flux, which is about 2.3× lower than at 1 AU. Left as is, it oversizes arrays and dry mass for lunar spacecraft.
  - **Eclipse model.** Add one; none exists (grepping for `eclipse` or `battery` finds nothing). It should cover Moon shadow (about 48 min per orbit in LLO, depending on β angle) and the multi-hour Earth-shadow events during lunar eclipses, which drive battery sizing. It also matters for the trade itself, because NRHOs can be phased to largely avoid eclipses.
  - The stationkeeping metric is deterministic per orbit, so compute it once next to cost (`main.py:243`), outside the Monte Carlo loop.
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
- **Phasing:** a family-member × phase-along-period parameter replaces Walker P/S/F.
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
   - Key the cache on family, member, phase bin, epoch, step, and frame version. This also covers the cache-key defects in §3 items 1–2.
7. **Compute geometry once per architecture, outside the Monte Carlo.** Failures change which satellites work, not where they are, so each sample only masks the cached arrays. The current code partly does this; keep that property for every new orbit type. Vectorize the cache build with numpy across satellites and steps.

Unknowns for this sub-item:
- Which families and how many members (driven by 10b's CPNT needs and the south-pole focus).
- Phase-bin size versus statistic accuracy. Converge it on one case.
- The acceptable disagreement between the CR3BP sweep and ephemeris-model checks, which is the validation criterion.
- Whether stationkeeping Δv/yr per member comes from the literature or from your own simulation.

**10b. CPNT evaluation: Tier 3.** This is the bigger gap. Today's PNT model misrepresents halo/NRHO navigation:
- **No clock state, so minimum fixes are too easy.** The DEM vertical prior plus the missing clock bias let a fix succeed with only 2 satellites (`pnt_performance.py:141-170`). A real one-way-ranging fix needs 3 satellites plus a DEM, or 4 without one. The geometry itself is not hidden: two nearly parallel halo lines of sight produce a large, ill-conditioned σ2D. The optimism comes from the missing unknown.
- **The worst-case-σ rule penalises the good satellites.** It takes the maximum σ over all visible satellites (`pnt_performance.py:231-235`), so a single distant halo signal degrades every LLO measurement in a mixed fix.
- **No range-dependent UERE.** Real signal-in-space error grows with relay ephemeris error, which is itself a function of orbit and of how the relay is navigated.
- **No clock state.** This hides the 4-satellite requirement and the timing service, which is literally the "T" in CPNT.
- **Only surface users.** Orbital users are not modelled.
- **No single-satellite or Doppler positioning,** even though `roi_coverage.py:461,483` already computes range-rate (`rho_dot_km_s`) and never uses it. Single-satellite Doppler + ranging over a pass is one of the few things a sparse halo constellation does well.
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
  - Frozen-orbit design needs **mean-element** (e, ω) frozen pairs, which the current `create_orbit` cannot express.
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
- **Change:** replace the spherical elevation-only mask (`roi_coverage.py:455`) with a per-site **horizon profile** (azimuth → minimum elevation) precomputed from LOLA south-pole DEMs. Use it for orbiter visibility, surface DTE, illumination (for imaging and power), and surface-to-surface paths if rover–base direct links are in scope.
- A per-site precomputed horizon mask is cheap at runtime; full ray-casting per timestep is not.
- **Unknowns:**
  - DEM resolution and extent (polar 5–20 m/px products are large).
  - Whether rovers need a mask along their whole traverse or only at waypoints.
  - Whether site selection is part of the trade or a fixed input.

#### 13. Imaging and remote-sensing module (I, interest #4b)
Nothing exists, so this is a new module. It is "hard" because of the scope, not the physics.
- **Sensor model:** focal length, aperture, pixel pitch, and detector size give GSD as a function of range and off-nadir angle. `roi_coverage.py:463-469` already provides off-nadir per user–satellite pair.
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

1. **Geometry.** A two-body Kepler state history around Mars (`orbit_utils.py`) feeds coverage/visibility, ISL feasibility and range, DTE line of sight, and PNT geometry. "Better orbit" means only "better geometry".
2. **One fixed propellant number.** `cost.py:50-51` applies a flat 1000 m/s insertion and 150 m/s "stationkeeping etc." to every orbit, feeding a rocket-equation propellant mass and then launch count.

A grep of `src/` for lifetime, decay, perturbation, stability, eclipse, and stationkeeping finds nothing beyond those two constants. There is no per-orbit stability, maintenance cost, lifetime, eclipse, or insertion cost. The submodule therefore has **two jobs**:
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
- **Orbit-performance fields** replace `cost.py:50-51`: per-orbit insertion and stationkeeping Δv feed the propellant mass, and eclipse statistics feed the battery/power model (§4 item 9).
- **Content hash** becomes the geometry cache key, which fixes the cache-collision defects of §3 items 1–2.
- **Stability index and SK Δv** become sweep outputs and filters (e.g. "drop orbits above X m/s/yr").

### 5.4 Interface contract with the trade study

- **One seam.** The trade study calls only `propagate_states(sat, t_grid_s, epoch) -> r[T,3], v[T,3]` (§4 item 7), in Moon-centred inertial, km and km/s.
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
- **What it depends on:** the §4 item 7 seam and the §3 frame/epoch fixes. Halo and frozen sweeps can start earlier on the CR3BP catalogue (10a-H), with this submodule replacing it for the shortlist and the final results.
- **What it unlocks:**
  - per-orbit Δv and eclipse data for §4 item 9;
  - ephemeris-fidelity results for items 10, 11, and 14.

---

## 6. Dependency map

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
1. **Week 1:** items 1–4 plus the §3 fixes. You get a working lunar Kepler/ELFO study with correct caching and a lunar anchor set.
2. **Week 2:** items 7, then 5 and 8. Comms becomes credible, and you can ingest externally generated ephemerides.
3. **Weeks 3+ (in parallel):**
   - 10a, then 10a-H (the halo catalogue and per-orbit geometry cache, before any halo sweep), then 10b (halo/CPNT, the competition differentiator);
   - 11a;
   - 6 + 12 (users and terrain);
   - 9 (cost/Δv).
4. **Later:** 11b, 13, and 14(a–c), unless imaging is a judged requirement; if it is, pull 13 forward.

---

## 7. Decisions to make before writing code

Ordered by how much downstream work each one blocks.

1. **Figures of merit and thresholds.** No numeric requirement exists in your R3 notes. Pull the RASC-AL theme, the LCRNS SRD / Reference Constellation 3.1, and LNIS V4, then follow stakeholders → goals → metrics (`tradespace.md:58`) and keep to about 7±2 architectural decisions.
2. **Propagation backend.** Tudatpy, GMAT-to-ephemeris, orekit, or a custom scipy CR3BP integrator. Recommended: precompute ephemerides offline and ingest them (item 7). Whatever the choice, replace poliastro.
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
| Earth–Moon distance | ≈ 356,000–406,000 km | Nearly constant compared with Mars–Earth |
| Moon Hill radius | ≈ 61,500 km | a·(m/3M)^(1/3) with a = 384,400 km |
| "Lunar-stationary" radius | ≈ 88,450 km | Outside the Hill sphere, so not viable |
| Earth–Moon L1 / L2 distance from Moon | ≈ 58,000 / 64,500 km | |
| Gateway NRHO (9:2, southern) | Perilune radius ≈ 3,200–3,400 km (altitude ≈ 1,500–1,700 km); apolune radius ≈ 70,000 km; period ≈ 6.56 d | Apolune over the south pole |
| Lunar libration amplitude | ≈ ±7.9° longitude, ±6.7° latitude | Sets Earth visibility at near-limb sites |
| SPICE kernels to add | `moon_pa_de440_*.bpc`, `moon_de440_*.tf`, Earth high-precision PCK, `earthstns_itrf93` | Current: `naif0012.tls`, `pck00011.tpc`, `de440s.bsp` |
| Optical lunar demos | LLCD 622 Mbps downlink; O2O ≤ 260 Mbps | From your notes |
