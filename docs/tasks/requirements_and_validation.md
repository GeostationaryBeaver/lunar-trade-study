# Requirements and validation

Back to the [task index](../../TODOS.md), which explains the format.

## Ready to start

### VALID-02: Benchmarks: catch code errors and check the physics

**Depends on:** Nothing for step 1. Step 2 needs a new propagator, and the NRHO design needs [ORBIT-06](orbits.md#orbit-06-build-the-orbit-generator)

**Why:** The goal is physical correctness and not breaking the code, not speed. Comparing designs comes later. The current baseline only shows whether a code change altered the results. It assumes a point-mass Moon, so better propagators will change its results for good reasons.

**Where:** `tests/`, `configurations/`

**Steps:**

Runs cover one week of simulated time.

1. **Software check.** Keep the current 15-satellite Kepler design, shortened to a week. Its expected results will need resetting once. Halve the time step once, to show that the results hold.
2. **Physics checks,** for each new propagator, in this order:
   - *Extra forces off,* against the exact Kepler solution. This catches mistakes in the integrator, units, axes and time steps.
   - *All forces on,* against a trusted trajectory. This catches mistakes in the forces. LRO's SPICE files are a good candidate, because they come from tracking the real spacecraft. Use a stretch without engine burns, and agree an error limit first.
3. **Reference designs,** to catch unexpected changes: a small elliptical relay constellation, an NRHO relay, and a mix of low and elliptical orbits.

**A week is too short** to show that an orbit stays stable, or to compare designs fairly: it covers about one NRHO period and a quarter turn of the Moon. Use a month or more for those.

**Done when:** Not defined yet.

**Open questions:**

- What error limit should the physics check use?

**Related:** [ORBIT-02](orbits.md#orbit-02-add-lunar-reference-designs-the-current-model-can-express)

## Needs a decision

### VALID-01: Requirements: real values

**Depends on:** Nothing

**Why:** Every value in the requirements file is a placeholder. Keep them as they are until real, sourced ones exist.

**Where:** `requirements/lunar.yaml`. The README explains [how to add a requirement](../../README.md#adding-requirements)

**Steps:**

- **Replace the placeholders with sourced values.** Look in the RASC-AL theme, the LCRNS requirements document and reference constellation, and the LNIS ([links](../reference.md#documents-to-check)). Work from stakeholders to goals to metrics, pick metrics the audience cares about, and keep to about 7±2 main design choices.

  | Requirement | Now | In the Mars study |
  |---|---|---|
  | `COMM-01` User data rate | 10 Mbps | 10 Mbps |
  | `COMM-02` Direct-to-Earth rate | 10 Mbps | 100 Mbps |
  | `PNT-01` Position accuracy | 10 m | 10 m |

  Each must be met 95% of the time. That is a placeholder too; the Mars study set none.
- **Don't invent requirements.** Write other ideas in the file as comments.
- **Optional: score the worst-served user.** The 95% pools all users, so it can hide one who is badly served.
- **Later, if useful:** save the time-by-time results, so designs can be scored against new targets without a full rerun.

**Done when:** Not defined yet. Each entry has a `placeholder` flag that is set to `false` once its number has a real source.

**Open questions:**

- What are the real values? This affects most of the other tasks.

### VALID-03: More results: latency, per-user scores and outage gaps

**Depends on:** Nothing

**Why:** Results pool all users and time steps, and leave out latency and outage gaps.

**Where:** `src/network_performance.py`, `src/main.py`

**Steps:**

- **Latency.** The crosslink file already stores light time as `tau_s`, but `_load_isl_npz` in `network_performance.py` never loads it. Add end-to-end latency and hop count to the widest path.
- **Results per user and per class.** Today all users and time steps are pooled.
- **Outage gaps.** Add the longest gap and the spread of gaps for every kind of link. These matter more than mean throughput for the polar and far-side cases that motivate LunaNet.

Adding a CSV column, other than a requirement's, touches four places in `main.py`: `ConstellationResult`, its two constructor calls in `run_monte_carlo_for_constellation`, `_get_fieldnames`, and `_result_to_row`.

**Done when:** Not defined yet.

**Open questions:**

- Which measures and limits matter? Fix stakeholders, goals and metrics first ([VALID-01](#valid-01-requirements-real-values)), then choose what to output.

**Related:** [POSITION-01](positioning.md#position-01-evaluate-navigation-from-halo-orbits), [IMAGE-01](science_and_imaging.md#image-01-imaging-and-remote-sensing)

## Blocked

None.

## Deferred

None.
