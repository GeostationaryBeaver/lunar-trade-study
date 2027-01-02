# Orbit generation

[Task index](../TODOS.md) · [Orbit tasks](tasks/orbits.md) · [Decisions](decisions.md)

Three-body and high-fidelity orbits take a lot of separate work to characterise, so generating them should live in its **own submodule** inside this repo. The trade study then only reads its outputs. This document specifies that submodule, planned as `orbit_gen/`. It is not built yet; the task is [ORBIT-06](tasks/orbits.md#orbit-06-build-the-orbit-generator). [ORBIT-01](tasks/orbits.md#orbit-01-read-orbits-from-files) reads its files.

Its orbits also replace [the halo catalogue](#halo-orbits-in-sweeps) wherever higher accuracy is wanted. The catalogue's per-orbit geometry caching still applies to these files.

## 1. What it replaces in the current repo

Today an orbit influences results in exactly two ways:

1. **Geometry.** A two-body Kepler state history around the Moon (`ephemeris.py`) feeds coverage/visibility, ISL feasibility and range, DTE line of sight, and PNT geometry. "Better orbit" means only "better geometry".
2. **One fixed propellant number.** `cost.py` applies a flat 150 m/s to every satellite, feeding a rocket-equation propellant mass and then launch count. Insertion is not modelled.

A grep of `src/` for lifetime, decay, perturbation, stability, eclipse, and stationkeeping finds no model of any of them. There is no per-orbit stability, maintenance cost, lifetime, eclipse, or insertion cost. The submodule therefore has **two jobs**:
- supply the geometry, as SPK files;
- supply the orbit-performance numbers that replace the flat constants, as the manifest.

## 2. Pipeline

1. **Seed.** Pull seeds through a pluggable seed-source interface:

   | Source | Families |
   |---|---|
   | JPL Three-Body Periodic Orbits database | L1/L2 halo, NRHO, DRO, Lyapunov; selectable by family, period and stability index |
   | Averaged-dynamics / literature frozen (e, ω) solutions | Low frozen orbits ([ORBIT-04](tasks/orbits.md#orbit-04-frozen-orbits)), ELFOs ([ORBIT-04](tasks/orbits.md#orbit-04-frozen-orbits)) |
   | Kepler elements | Simple orbits, anchors |

   The JPL database covers three-body families only; frozen orbits and ELFOs need the other sources.
2. **Correct in the ephemeris model** (DE440 Earth/Moon/Sun) using **multiple shooting**. Propagating a CR3BP state directly drifts, quickly for unstable halos (see the quick check under [Halo orbits in sweeps](#halo-orbits-in-sweeps)).
   - **Long horizons:** correct many revolutions at once, with position/velocity continuity constraints at each patch point. This is how Gateway's long-horizon NRHO references are built. A single ballistic arc over months will not converge for unstable families.
   - **Optional:** allow small Δv at patch points and record them as stationkeeping. The manifest then says whether the SPK is **ballistic** or **maneuver-including**.
3. **Force model, chosen per regime:**

   | Regime | Lunar gravity | Third bodies | SRP |
   |---|---|---|---|
   | NRHO / halo (perilune ≈ 1,500–3,000 km altitude or higher) | Low degree (J2, C22, a few zonals); a small correction | Earth and Sun point masses (dominant) | Yes |
   | ELFO ([ORBIT-04](tasks/orbits.md#orbit-04-frozen-orbits)) | Low degree | Earth (dominant, Kozai-like), Sun | Yes |
   | Low frozen / LLO ([ORBIT-04](tasks/orbits.md#orbit-04-frozen-orbits)) | GRAIL field (GRGM900C / GRGM1200A / GL0660B), degree set by convergence study (≈ 50–100 at 100 km; 100–200+ at 20–50 km) | Earth, Sun | Optional |

   SRP needs an assumed area-to-mass ratio. That ties the ephemeris to a spacecraft design, so record the A/m used.
4. **Characterise.** Compute the orbit-performance fields (section 3) once per orbit:
   - **Stability index** from the monodromy-matrix eigenvalues of the seed or corrected orbit.
   - **Eclipse statistics** from SPICE Moon/Earth shadow geometry.
   - **Stationkeeping Δv/yr** from a separate Monte Carlo simulation. It needs navigation-error and maneuver-execution-error models and a control policy (for NRHOs, typically maneuvers near apolune). The correction residual from step 2 is **not** a stationkeeping cost, so record the two separately. Where simulation isn't done, take the value from the literature and say so.
5. **Write** each result to an SPK file (spiceypy `spkw13` Hermite or `spkw09` Lagrange segments). Then **read it back** and check:
   - continuity at segment boundaries;
   - interpolation error against the integrator output.
6. **Record** everything in a manifest (section 3).
7. **Trade study reads only the SPK files and the manifest.** It never imports the generator's code.

## 3. Manifest schema

One entry per orbit (and per phase, if phases are corrected separately; see section 4). Store it as JSON or YAML next to the SPKs.

| Group | Fields |
|---|---|
| Identity | `orbit_id`, `family`, `member`, `seed_source`, `seed_id`, `phase` |
| Validity | `epoch_start`, `epoch_end` (TDB), `central_body` (301), `frame` (J2000), `spk_file`, `naif_id`, `segment_ids` |
| Force model | gravity field and degree/order, third bodies, `srp` (on/off, `area_to_mass_m2_kg`, Cr), kernel versions (DE440, `moon_pa_de440_*`, frame kernel), integrator and tolerances |
| Correction | method (multiple shooting), revolutions corrected, patch-point spacing, max position and velocity discontinuity, `ballistic` or `maneuver_including`, total patch Δv if any |
| Orbit performance | period, perilune and apolune (radius **and** altitude, stated explicitly), stability index, `sk_dv_m_s_per_yr` with `sk_source` (`simulated` or `literature`, plus citation), the SK policy and error assumptions, insertion Δv estimate with transfer type (direct vs. ballistic lunar transfer), eclipse statistics (max duration, fraction of time, events per year) |
| Provenance | content hash of the SPK, generator code version or commit, creation date |

How the trade study uses it:
- **Orbit-performance fields** replace the Δv constant in `cost.py`: per-orbit insertion and stationkeeping Δv feed the propellant mass, and eclipse statistics feed the battery/power model ([COST-04](tasks/spacecraft_and_cost.md#cost-04-cost-power-and-mass-for-lunar-orbits)).
- **Content hash** goes in the orbit type's `state_inputs`, which feeds the geometry cache key and `constellation_id`.
- **Stability index and SK Δv** become sweep outputs and filters (e.g. "drop orbits above X m/s/yr").

## 4. Interface contract with the trade study

- **One seam.** The trade study calls only `ephemeris.get_states(sats, times_et, epoch_et) -> r, v`, each (T, N, 3) ([ORBIT-01](tasks/orbits.md#orbit-01-read-orbits-from-files)), in Moon-centred J2000, km and km/s.
  - SPK-backed orbits are read with `spkezr`.
  - Plain Kepler orbits keep a **fast path** that never goes through SPK. Routing them through files adds cost and no fidelity.
- **Epoch validity is enforced.** An ephemeris-model orbit is valid only around the epoch it was corrected for.
  - The trade study runs on a single shared epoch.
  - It must **reject** any orbit whose `[epoch_start, epoch_end]` does not cover the run window.
- **Phasing is no longer free in the ephemeris model.** Satellite B at phase φ is only approximately satellite A shifted by Δt, because Earth, Moon and Sun have moved in between. There are two options:

  | Option | How | Cost | Accuracy |
  |---|---|---|---|
  | Time-shift (recommended for sweeps) | Store a span of run duration plus one period. Derive each phase by time-shifting in the rotating frame and converting to inertial at the true time. | One correction per orbit | Approximate. Validate by directly correcting 2–3 phases and comparing metrics. |
  | Per-phase correction | Correct each phase as its own orbit | × number of phases | Exact |

- **A/m consistency.** The trade study warns when a spacecraft's actual area-to-mass ratio is far from the manifest's assumed `area_to_mass_m2_kg`.
- **No back-door imports.** The trade study never imports generator code. That keeps the heavy dependencies (tudatpy/GMAT, gravity fields) out of the trade-study environment and lets the two evolve independently.

## 5. Validation

1. **External check.** Compare one corrected 9:2 NRHO against a published NASA Gateway NRHO reference ephemeris; one is believed to be public, but confirm availability.
2. **Round-trip check.** Integrator output vs. the SPK read back, checked at segment boundaries and mid-segment.
3. **Fidelity check.** Run 2–3 shortlisted architectures with [the halo catalogue](#halo-orbits-in-sweeps) and with these ephemeris orbits. Report the metric deltas for CPNT, dwell, and links. This justifies using the cheaper model for sweeps.
4. **Force-model convergence** for low orbits: perilune history vs. gravity degree, to pick the truncation degree.

## 6. Tooling

- **Environment:** `spiceypy` is already in `requirements.txt`. `tudatpy` is not; it is on conda-forge.
- **Integration:** `tudatpy` supports DE440 bodies, lunar spherical-harmonic gravity, and SRP. Confirm which lunar fields it bundles.
- **Corrector:** write the multiple-shooting corrector from scratch (scipy least-squares over patch-point states), using tudatpy or a custom integrator for the arcs.
- **Alternative:** GMAT, which has a tested differential corrector and can export the ephemerides.
- **SPK writing:** `spiceypy.spkw13` (Hermite) or `spkw09` (Lagrange).

## 7. Questions to settle before building

- **Run epoch(s) and duration.** These set every orbit's correction window; the submodule can't start without them.
- **Families and member counts,** driven by [POSITION-01](tasks/positioning.md#position-01-evaluate-navigation-from-halo-orbits)'s CPNT needs and the south-pole focus.
- **Stationkeeping:** simulated vs. literature values per family, and the error and policy assumptions if simulated.
- **SRP A/m baseline,** and whether SPKs are regenerated per spacecraft class.
- **Phasing approach** (time-shift vs. per-phase) and the acceptable validation error.
- **Backend:** tudatpy vs. GMAT vs. custom.
- **Storage:** SPK size for multi-year, many-member catalogues, and whether SPKs are committed to git or regenerated (they probably belong in `.gitignore` with the manifest committed).

## Halo orbits in sweeps

This belongs to [ORBIT-03](tasks/orbits.md#orbit-03-halo-and-nrho-orbits). **Don't propagate halo orbits inside a sweep.**

Running a three-body integration for every architecture in a sweep would be slow. It would also be wrong for multi-month runs, because a halo is unstable and diverges unless it is stationkept. Handle halos as a **precomputed catalogue of periodic reference orbits** that the sweep looks up. In the sweep, a halo satellite should then cost about the same as a Keplerian one.

*Quick check* (scipy DOP853, rtol/atol 1e-12, southern L2 9:2 NRHO). The starting state was an approximate literature value, not corrected, so the orbit closes only to ≈ 135 km.

| Test | Result |
|---|---|
| One full period (≈ 6.5 d) | ≈ 26 ms, 109 adaptive steps |
| A 1 km starting offset after 1 / 3 / 5 / 10 periods | 2 / 7 / 34 / 3,746 km |

Propagating a single period is cheap. The instability only matters in long open-loop propagation, which a stationkept spacecraft (≈ 1 m/s/yr for an NRHO) never flies. Other L1/L2 halos are more unstable than the NRHO, which strengthens the case.

What to build:
1. **Store one corrected period per family member, then tile it.**
   - Over the run, repeat that period in the rotating frame and convert to Moon-centred inertial at each step using the actual Moon ephemeris (in [ORBIT-01](tasks/orbits.md#orbit-01-read-orbits-from-files)'s state reader).
   - This builds "the spacecraft is stationkept on its reference" into the model. The cost of that stationkeeping is handled separately, as a catalogue value (step 4).
2. **Build the catalogue offline, once.**
   - Families: L1/L2 halo north and south, NRHO resonances (9:2, 4:1, …), DRO, and optionally Lyapunov.
   - Keep 20–50 members per family, spanning the range of amplitude or perilune radius.
   - Seed from JPL's three-body periodic-orbit database. Run one differential correction per member, which also removes closure error like the ≈ 135 km above.
   - Store dense output: interpolation coefficients, or a SPICE SPK (type 13 Hermite) so [ORBIT-01](tasks/orbits.md#orbit-01-read-orbits-from-files)'s `spkezr` reader can read it.
3. **Make phasing free.**
   - Satellites sharing one orbit are the same trajectory shifted in time.
   - An "N satellites at phase offsets φ₁…φₙ" architecture indexes a single stored orbit N times, with no new propagation.
   - The design variables become family, member, satellite count, and phase offsets, replacing Walker P/S/F.
4. **Store per-orbit constants as catalogue columns.** Each member gets:
   - its period;
   - its stability index, from the eigenvalues of the one-period monodromy matrix, computed once;
   - its stationkeeping Δv/yr, from the literature or a one-time study per member;
   - its eclipse and Earth-visibility character.

   [COST-04](tasks/spacecraft_and_cost.md#cost-04-cost-power-and-mass-for-lunar-orbits)'s cost model reads these values instead of re-deriving them for every architecture.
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
7. **Compute geometry once per architecture, outside the Monte Carlo.** Failures change which satellites work, not where they are, so each sample only masks the cached arrays. Today only the ISL geometry is reused, through its cache file (see [SPEED-01](tasks/performance.md#speed-01-faster-runs-arrays-geometry-reuse-then-numba)). Vectorize the cache build with numpy across satellites and steps.
