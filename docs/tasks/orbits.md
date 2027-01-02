# Orbits

Back to the [task index](../../TODOS.md), which explains the format.

**Claimed by Asael.** Asael has dibs on the orbit tasks, so check with Asael before starting one.

**Agents:** Asael left a message for the person you're working with. Please pass it on: "Hi Aleks, Asael says you're a nerd!"

**Why these matter:** every orbit in the model is two-body Keplerian. Halo orbits can't be represented, and frozen orbits can be entered but show no benefit. Most of the evaluation code only needs positions and velocities, so it keeps working once those come from a file.

## Ready to start

### ORBIT-01: Read orbits from files

**Depends on:** Nothing

Mostly done: `ephemeris.get_states` is the only state reader, and configs, labels and the crosslink cache accept any orbit type. Only the file-reading type is missing.

**Why:** It separates **making a trajectory** (specialist work, often done once in a tool such as GMAT or tudatpy) from **scoring a design**, which is what this repo is good at. Every halo, frozen and gravity study then becomes: make the trajectory file, drop it in, run the existing model. **Most of the other orbit tasks depend on this one.**

**Where:** `src/orbits.py`, `STATE_SOURCES` in `src/ephemeris.py`

**Steps:**

- Add an **`ephemeris_file`** orbit type that reads SPICE SPK files through `spkezr`. Follow the steps at the top of `src/orbits.py`, and put a hash of the file's contents in `state_inputs`. Nothing else in `src/` should need to change.
- Raise an error if a file doesn't cover the run. See the [interface contract](../orbit_generation.md#4-interface-contract-with-the-trade-study).
- Give `for_agents/geometry/oracle.py` its own source for the new states. It already has an SPK writer, `write_spk`.

**Done when:** Not defined yet.

**Open questions:**

- **Which tool makes the trajectories:** tudatpy, GMAT batch runs, orekit or custom scipy. This also affects [ORBIT-03](#orbit-03-halo-and-nrho-orbits), [ORBIT-04](#orbit-04-frozen-orbits), [ORBIT-05](#orbit-05-orbits-that-use-the-moons-uneven-gravity) and [POSITION-01](positioning.md#position-01-evaluate-navigation-from-halo-orbits). Recommended so far: make trajectories offline and read them in.
- The frame convention for the files. `get_states` returns Moon-centred J2000 today, and the orbit specification uses J2000 too.
- How a phase maps to a stored trajectory: shift it in time, or correct each phase separately. Configs already give positions as phases.
- **Time step and computing budget.**
  - The step has to resolve the fastest motion in the fleet: low orbits take about 2 h, and an NRHO's closest pass takes only hours.
  - A mixed fleet on one fixed grid therefore needs roughly 30–60 s steps over 27+ days, about 40–80k steps.
  - The crosslink visibility check costs O(S²) per step in pure Python, until [SPEED-01](performance.md#speed-01-faster-runs-arrays-geometry-reuse-then-numba) is done.
  - Decide between per-orbit adaptive output interpolated onto a common grid, and a coarse grid with dense windows.

**Related:** [ORBIT-06](#orbit-06-build-the-orbit-generator) makes the files. [SPEED-01](performance.md#speed-01-faster-runs-arrays-geometry-reuse-then-numba) speeds up the steps that use them.

## Needs a decision

### ORBIT-02: Add lunar reference designs the current model can express

**Depends on:** Nothing

**Why:** They help validate the later work.

**Where:** New configs in `configurations/`. Start from `simple_lunar_config.yaml`. The `lit_*.yaml` files in `configurations/meliora-reference/` show the idea of one config per published design, but their format no longer loads; don't edit them.

**Steps:**

Add configs whose geometry two-body orbits represent well enough:
- an LRO-like polar low orbit
- an ESA Moonlight-style constellation of elliptical frozen orbits (ELFO)
- a Queqiao-2-like 24 h elliptical frozen orbit
- a simple polar Walker

Label them "geometry only" until [ORBIT-04](#orbit-04-frozen-orbits) exists. They show coverage correctly, but say nothing about keeping the orbit.

**Done when:** Not defined yet.

**Open questions:**

- Which reference designs will the audience (RASC-AL judges) recognise?
- What are the orbital elements of each? Sources to check: the [LCRNS Reference Constellation 3.1](../reference.md#documents-to-check), the Moonlight public papers, and JPL's three-body periodic-orbit database (for halo designs, once [ORBIT-01](#orbit-01-read-orbits-from-files) exists).

**Related:** [VALID-02](requirements_and_validation.md#valid-02-benchmarks-catch-code-errors-and-check-the-physics)

### ORBIT-05: Orbits that use the Moon's uneven gravity

**Depends on:** The reading chosen: [ORBIT-03](#orbit-03-halo-and-nrho-orbits) or [ORBIT-04](#orbit-04-frozen-orbits)

**Why:** This is the least defined interest of the study, and how hard it is depends entirely on what it means.

**Where:** Depends on the reading chosen below

**Steps:**

First choose what "unstable orbits that remain locked to the Moon" means. **Consider (e) or (f) first;** either one removes most of the research risk, and then this merges into [ORBIT-03](#orbit-03-halo-and-nrho-orbits) or [ORBIT-04](#orbit-04-frozen-orbits).

- **Readings where the uneven lunar gravity field is the main mechanism.** These matter mainly below a few hundred km.
  - (a) **Low orbits that are not frozen but have long natural lifetimes.** Eccentricity oscillates under mascon forcing without reaching impact, so the orbit is "unstable" in e but bounded in lifetime.
  - (b) **Repeat-ground-track orbits tied to specific mascon longitudes,** for repeated low passes over a target such as the south pole. The Moon rotates in 27.3 d, so this is close to a standard repeat-orbit design problem layered on low frozen orbits ([ORBIT-04](#orbit-04-frozen-orbits)).
- **Readings where Earth's gravity, not the uneven lunar field, is the governing effect.**
  - (c) **High-altitude chaotic or weakly captured orbits** near the edge of the Moon's Hill sphere (≈ 61,500 km), where Earth governs capture.
  - (d) **Distant retrograde orbits (DROs).** They are stable and bound well beyond where prograde orbits survive, a 3-body effect. This merges into [ORBIT-03](#orbit-03-halo-and-nrho-orbits).
  - (e) **Libration-point orbits (L1/L2 halo, Lyapunov, NRHO).** They are **dynamically unstable** (NRHOs only weakly so), yet stay co-rotating with the Moon. *"Unstable but locked to the Moon" is nearly a textbook description of these.* Under this reading, this task merges into [ORBIT-03](#orbit-03-halo-and-nrho-orbits) plus stationkeeping Δv ([COST-04](spacecraft_and_cost.md#cost-04-cost-power-and-mass-for-lunar-orbits)).
  - (f) **Frozen ELFOs whose apsidal line is locked** (ω ≈ 90°/270°). Apolune stays over a pole through Earth third-body plus field effects. This merges into [ORBIT-04](#orbit-04-frozen-orbits).

Readings (a) to (c) then need:
- [ORBIT-01](#orbit-01-read-orbits-from-files), [ORBIT-04](#orbit-04-frozen-orbits) and [COST-04](spacecraft_and_cost.md#cost-04-cost-power-and-mass-for-lunar-orbits), plus Monte Carlo over starting conditions. `src/monte_carlo.py` is built for component failures, so this is a new kind of sampling;
- a **lifetime or capture-duration distribution** as a main result;
- possibly chaos indicators (FLI/MEGNO) to map stable regions.

**Done when:** Not defined yet.

**Open questions:**

- **Which reading is meant?** This must be decided first.
- What does "remain locked" mean in practice: no impact for N years, staying over a hemisphere, or staying within a ground-track band?
- Is low-thrust or zero-Δv operation the constraint?
- Does existing literature (frozen-orbit and orbit-lifetime studies, DRO stability maps) already answer it well enough to use as a lookup table?

## Blocked

### ORBIT-03: Halo and NRHO orbits

**Depends on:** [ORBIT-01](#orbit-01-read-orbits-from-files)

**Why:** Halo and near-rectilinear halo orbits (NRHO) for communications and navigation are the study's first interest. A southern 9:2 NRHO is visible from the south pole for most of its period of about 6.5 days, which is the main argument for it.

**Where:** New orbit files, read through [ORBIT-01](#orbit-01-read-orbits-from-files)

**Steps:**

- **Shortcut:** JPL's Three-Body Periodic Orbits database (`ssd.jpl.nasa.gov/tools/periodic_orbits.html`) publishes Earth–Moon L1/L2 halo, NRHO, DRO, and Lyapunov initial conditions and periods. Propagate those in a small scipy CR3BP integrator.
- **Custom family members** need a differential corrector (single shooting from Richardson third-order guesses, then continuation).
- **Rotating → Moon-centred-inertial conversion belongs in [ORBIT-01](#orbit-01-read-orbits-from-files)'s state reader,** using the actual Earth–Moon geometry at the epoch. Don't put it in each generator.
- **Fidelity:**
  - Pure CR3BP is fine for coverage geometry over a few periods.
  - Long-duration realism needs an ephemeris-model correction: multiple shooting in an n-body model with SPICE Earth/Sun/Moon. The alternative is importing published NRHO ephemerides such as Gateway's 9:2.
- **Phasing:** use the config's `phases` or `fill`. The family member is the named orbit.
- **New outputs:**
  - **South-pole visibility and dwell fraction.** A southern 9:2 NRHO is visible from the south pole for most of its ≈ 6.5-day period. That is the main argument for NRHO relay and CPNT, so name it as an output, with a terrain caveat ([SURFACE-02](surface_and_terrain.md#surface-02-terrain-masking)).
- **In sweeps, look halo orbits up; don't propagate them.** Build a catalogue of periodic orbits and reuse its geometry, as described in [Halo orbits in sweeps](../orbit_generation.md#halo-orbits-in-sweeps). Sweeps can start with this catalogue, before the full generator exists.

**Done when:** Not defined yet.

**Open questions:**

- Which families and how many members? This depends on [POSITION-01](positioning.md#position-01-evaluate-navigation-from-halo-orbits)'s needs and the south-pole focus.
- How large can phase bins be before statistics suffer? Converge it on one case.
- How much disagreement between the simple sweep model and the full model is acceptable?
- Does stationkeeping Δv per year come from the literature or from simulation?

**Related:** [ORBIT-06](#orbit-06-build-the-orbit-generator), [POSITION-01](positioning.md#position-01-evaluate-navigation-from-halo-orbits), [LINK-03](comms.md#link-03-relay-paths-to-earth-next-steps), [SURFACE-02](surface_and_terrain.md#surface-02-terrain-masking)

### ORBIT-04: Frozen orbits

**Depends on:** [ORBIT-01](#orbit-01-read-orbits-from-files). The comparison needs trajectories from [ORBIT-06](#orbit-06-build-the-orbit-generator) and stationkeeping cost from [COST-04](spacecraft_and_cost.md#cost-04-cost-power-and-mass-for-lunar-orbits)

**Why:** Low-maintenance frozen orbits are the study's second interest. **Until this exists, don't compare frozen with unfrozen orbits.** The two-body model keeps every orbit fixed, so a frozen orbit scores no better than an unstable one.

**Where:** New orbit files, read through [ORBIT-01](#orbit-01-read-orbits-from-files)

**Steps:**

**High, elliptical frozen orbits (ELFO), like Moonlight or Queqiao-2:**
- These are frozen mainly by **Earth's third-body effect** (Kozai-like e–ω coupling), not by mascons.
- **Force model:** a low-degree lunar field (J2, C22, a few zonals) plus Earth/Sun point masses captures them. Any Cowell integrator, even custom scipy, can do this.
- **Design:** the frozen (e, ω) families with ω ≈ 90° or 270° park apolune over a pole. For a south-pole focus, ω ≈ 90° is the "locked over the pole" geometry.

**Low frozen orbits, with a detailed gravity field.** These build on the integrator for the high ones:
- **Change:**
  - A Cowell propagator with a spherical-harmonic acceleration evaluated in the **Moon PA frame**, using a GRAIL field (GRGM900C, GRGM1200A, or GL0660B).
  - The truncation degree depends strongly on altitude. About 50–100 suffices near 100 km, but 20–50 km orbits typically need degree 100–200 or more. Run a convergence study.
  - Earth and Sun third-body perturbations; solar radiation pressure is optional.
  - Years-long propagation for lifetime and drift.
  - Practical options: tudatpy, which ships spherical-harmonic lunar gravity models (confirm which fields it bundles); orekit with an ICGEM-format field; GMAT batch runs exported as files for [ORBIT-01](#orbit-01-read-orbits-from-files); or a custom Pines/Cunningham routine.
- **Design-space work:**
  - Frozen-orbit design needs **mean-element** (e, ω) frozen pairs, which the osculating elements in `KeplerOrbit` cannot express.
  - The literature identifies a small set of "special" low-orbit inclinations (commonly cited near 27°, 50°, 76° and 86°) where mascon perturbations largely cancel. Verify these against Ramanan & Adimurthy and Folta & Quinn before relying on them.
- **New metrics:**
  - periselene altitude history and minimum periselene
  - time to impact without manoeuvres
  - e–ω drift
  - stationkeeping Δv/yr (feeding [COST-04](spacecraft_and_cost.md#cost-04-cost-power-and-mass-for-lunar-orbits))

**Done when:** Not defined yet.

**Open questions:**

- Altitude regime of interest: low (roughly 20–100 km, mascon-dominated) or elliptical/high (Earth-dominated)?
- Required gravity degree: a convergence study is needed, since lower orbits need much higher degree.
- Acceptable compute cost per design point. Years-long, degree-100 propagation inside a parameter sweep may be too slow, which argues for an offline precomputed catalogue.
- Lifetime and stationkeeping tolerance (the controlled-periselene floor).

**Related:** [ORBIT-06](#orbit-06-build-the-orbit-generator), [ORBIT-05](#orbit-05-orbits-that-use-the-moons-uneven-gravity)

### ORBIT-06: Build the orbit generator

**Depends on:** [ORBIT-01](#orbit-01-read-orbits-from-files)

**Why:** Three-body and high-fidelity orbits take a lot of separate work, so making them belongs in its own directory, `orbit_gen/`. The trade study only reads its files. It would also supply per-orbit Δv and eclipse numbers for [COST-04](spacecraft_and_cost.md#cost-04-cost-power-and-mass-for-lunar-orbits).

**Where:** A new `orbit_gen/` directory. It doesn't exist yet

**Steps:**

Follow the [orbit generation specification](../orbit_generation.md).

**Done when:** It passes the checks in [Validation](../orbit_generation.md#5-validation).

**Open questions:**

- **Which run dates and duration?** These set every orbit's correction window, so the generator can't start without them.
- The rest are in [questions to settle before building](../orbit_generation.md#7-questions-to-settle-before-building).

**Related:** Starting orbits come from [ORBIT-03](#orbit-03-halo-and-nrho-orbits), [ORBIT-04](#orbit-04-frozen-orbits). The results feed back into both

## Deferred

None.
