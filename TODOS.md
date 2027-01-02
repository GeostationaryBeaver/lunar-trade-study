# Task index

**New here? Start with a [bug](docs/tasks/bugs.md).** They are a good way to learn the code. Then pick a larger task from the table below.

The [README](README.md) explains how to run the model. The reasons behind it are in [`docs/decisions.md`](docs/decisions.md).

## Tasks

| Area | Ready to start | Needs a decision | Blocked | Deferred |
|---|---|---|---|---|
| [Bugs](docs/tasks/bugs.md) | [BUG-01](docs/tasks/bugs.md#bug-01-identical-designs-can-count-as-different) to [BUG-13](docs/tasks/bugs.md#bug-13-designs-from-one-variants-orbit-sweep-share-a-config_name) | [BUG-14](docs/tasks/bugs.md#bug-14-the-uhf_electra-antenna-size-and-its-old-label-disagree), [BUG-15](docs/tasks/bugs.md#bug-15-one-rejected-orbit-stops-a-whole-sweep) | | |
| [Orbits](docs/tasks/orbits.md) **Claimed by Asael** | [ORBIT-01](docs/tasks/orbits.md#orbit-01-read-orbits-from-files) | [ORBIT-02](docs/tasks/orbits.md#orbit-02-add-lunar-reference-designs-the-current-model-can-express), [ORBIT-05](docs/tasks/orbits.md#orbit-05-orbits-that-use-the-moons-uneven-gravity) | [ORBIT-03](docs/tasks/orbits.md#orbit-03-halo-and-nrho-orbits), [ORBIT-04](docs/tasks/orbits.md#orbit-04-frozen-orbits), [ORBIT-06](docs/tasks/orbits.md#orbit-06-build-the-orbit-generator) | |
| [Communications](docs/tasks/comms.md) | | [LINK-01](docs/tasks/comms.md#link-01-crosslink-selection-next-steps), [LINK-02](docs/tasks/comms.md#link-02-earth-terminals-final-numbers-and-whether-to-sweep-them), [LINK-04](docs/tasks/comms.md#link-04-fixed-loss-margin-for-surface-terminals), [LINK-05](docs/tasks/comms.md#link-05-lunar-radios-and-a-realistic-link-budget), [LINK-07](docs/tasks/comms.md#link-07-optional-lunar-outage-models) | [LINK-03](docs/tasks/comms.md#link-03-relay-paths-to-earth-next-steps), [LINK-06](docs/tasks/comms.md#link-06-earth-link-ground-stations-and-earth-visibility) | |
| [Positioning and timing](docs/tasks/positioning.md) | | | [POSITION-01](docs/tasks/positioning.md#position-01-evaluate-navigation-from-halo-orbits) | |
| [Surface users and terrain](docs/tasks/surface_and_terrain.md) | | | [SURFACE-01](docs/tasks/surface_and_terrain.md#surface-01-surface-users-bases-rovers-and-several-sites), [SURFACE-02](docs/tasks/surface_and_terrain.md#surface-02-terrain-masking) | |
| [Spacecraft, rockets and cost](docs/tasks/spacecraft_and_cost.md) | | [COST-01](docs/tasks/spacecraft_and_cost.md#cost-01-satellite-buses-read-them-from-configs-and-sweep-them), [COST-03](docs/tasks/spacecraft_and_cost.md#cost-03-deployment-rockets-sweep-them), [COST-04](docs/tasks/spacecraft_and_cost.md#cost-04-cost-power-and-mass-for-lunar-orbits) | | [COST-02](docs/tasks/spacecraft_and_cost.md#cost-02-lunar-orbit-insertion-then-cost-calculations) |
| [Science and imaging](docs/tasks/science_and_imaging.md) | | | [IMAGE-01](docs/tasks/science_and_imaging.md#image-01-imaging-and-remote-sensing) | |
| [Requirements and validation](docs/tasks/requirements_and_validation.md) | [VALID-02](docs/tasks/requirements_and_validation.md#valid-02-benchmarks-catch-code-errors-and-check-the-physics) | [VALID-01](docs/tasks/requirements_and_validation.md#valid-01-requirements-real-values), [VALID-03](docs/tasks/requirements_and_validation.md#valid-03-more-results-latency-per-user-scores-and-outage-gaps) | | |
| [Performance](docs/tasks/performance.md) | [SPEED-01](docs/tasks/performance.md#speed-01-faster-runs-arrays-geometry-reuse-then-numba) | | | |
| [Tools and plots](docs/tasks/tooling_and_plots.md) | [TOOL-01](docs/tasks/tooling_and_plots.md#tool-01-code-tidying) | | | [TOOL-02](docs/tasks/tooling_and_plots.md#tool-02-refactor-plot), [TOOL-03](docs/tasks/tooling_and_plots.md#tool-03-keep-awake-launcher), [TOOL-04](docs/tasks/tooling_and_plots.md#tool-04-remove-the-dust-check-optional) |

- **Ready to start:** at least the first step can begin now.
- **Needs a decision:** people have to choose something first. The open questions say what.
- **Blocked:** it waits for another task.
- **Deferred:** it waits on purpose.

**What unlocks the most:** [ORBIT-01](docs/tasks/orbits.md#orbit-01-read-orbits-from-files) comes before the halo, frozen and navigation work. [LINK-05](docs/tasks/comms.md#link-05-lunar-radios-and-a-realistic-link-budget) comes before surface users, terrain and imaging. [VALID-01](docs/tasks/requirements_and_validation.md#valid-01-requirements-real-values) sets what every design is judged against.

## Working on a task

1. Tell the team which one you're taking.
2. Settle the open questions that affect your first step with the team, and record the answers in [`docs/decisions.md`](docs/decisions.md).
3. If it has no "Done when" yet, agree on one.
4. When it's finished, delete it from its file and from this page. Git keeps the history.

## Task format

Every task has an ID, and the same fields: **Depends on**, **Why**, **Where**, **Steps**, **Done when**, **Open questions**, and **Related** if it touches another task. IDs are permanent: don't reuse or renumber them, because other files link to them. "Not defined yet" and "Not written down" mean exactly that.

## Known limitations

These affect how far results can be trusted. They are not tasks, but some link to the task that would fix them.

- **Not independently checked:** the cost and power formulas, `plot/`, Windows, and whether two-body orbits are good enough. Independent checks of orbits, sites, links, routing, positioning and Monte Carlo found no wrong numbers.
- **Nothing checks that the time step is fine enough.** Loading only requires it to be shorter than the run. On the baseline with its earlier 500 km user radius, steps from 200 to 2,000 s agree (u2u 89.6%, PNT 51.1 m), 20,000 s gives 90.3% and 52.6 m, and 500,000 s gives 100% and 33.2 m. For a new design, halve the step and check that the results hold. Orbits with a fast, low periapsis may need a finer step, and a coarse step can miss short outages.
- **Two-body orbits only.** No Earth third-body pull and no lunar gravity harmonics, so there are no halos, NRHOs or cyclers until SPKs can be read ([ORBIT-01](docs/tasks/orbits.md#orbit-01-read-orbits-from-files), [ORBIT-06](docs/tasks/orbits.md#orbit-06-build-the-orbit-generator)). Frozen orbits can be entered, but every two-body orbit stays fixed, so the model can't show their benefit or how sensitive low orbits are to their plane.
- **Simplified cost model ([COST-04](docs/tasks/spacecraft_and_cost.md#cost-04-cost-power-and-mass-for-lunar-orbits)).** One Δv of 150 m/s for every satellite, no lunar orbit insertion, one Mars-transfer rocket, and a Mars-orbiter dry-mass fit with resized arrays. "Launches" is relative only, and wet mass leaves out insertion propellant.
- **Placeholder rate caps ([LINK-05](docs/tasks/comms.md#link-05-lunar-radios-and-a-realistic-link-budget)).** 1 Gbps for Ka-band and optical DTE, 10 Gbps for optical ISLs, all without a source. In the baseline config every working path hits the 1 Gbps proximity cap, so throughput percentiles cannot rank designs; the percentages above threshold can, but only if some design has outages. The baseline now reaches 100% for users and Earth links. `uhf_electra`, `x_band`, `x_band_compact` and `optical` proximity have no cap.
- **User-to-DTE is not user-to-Earth.** It ends at a relay that can see Earth and leaves out that relay's own rate to Earth.
- **No capacity sharing** between users on one relay or link ([LINK-05](docs/tasks/comms.md#link-05-lunar-radios-and-a-realistic-link-budget)).
- **ISLs have no range, pointing or slew limits**.
- **All ISL terminals are powered all the time** in `power.py`.
- **`GEOMETRY_VERSION` in `ephemeris.py` must be bumped by hand** whenever the geometry changes, or old ISL files will be reused.
- **PNT ([POSITION-01](docs/tasks/positioning.md#position-01-evaluate-navigation-from-halo-orbits)).** No clock state, and near-singular geometry can still give very large finite errors.
