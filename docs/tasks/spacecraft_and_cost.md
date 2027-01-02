# Spacecraft, rockets and cost

Back to the [task index](../../TODOS.md), which explains the format.

Dry mass, launch limits and Δv are placeholders or still come from the Mars study. See [Placeholders](../decisions.md#placeholders).

## Ready to start

None.

## Needs a decision

### COST-01: Satellite buses: read them from configs and sweep them

**Depends on:** Nothing

**Why:** The team expects to have a set of preset buses, each with its own solar array and Δv. Until then, arrays are sized for sunlight at the Moon at an assumed 30 W/kg, every satellite has 150 m/s, and dry mass is the same for every bus with the same total power.

**Where:** `BUS_SPECS` and `DRY_MASS_*` in `src/presets.py`, `src/constellation.py`, `src/power.py`, `src/cost.py`

**Steps:**

- **Describe each real bus** in `presets.py`: solar array size, available Δv and dry mass. Today's buses hold only a payload power share and a power limit.
- **Change how config files are read,** in `constellation.py`, so a study can sweep over buses. `bus` takes one name per spacecraft today. The workaround is one spacecraft entry per bus, listed in a shell's `spacecraft` (sweep mode) or in `spacecraft_sweep` (variants mode).
- **Use those values in `power.py` and `cost.py`,** in place of the dry-mass fit and the flat Δv. Check that each bus can power its payloads. `bus: auto` needs a new rule.

**Done when:** Not defined yet.

**Open questions:**

- Which buses, and what are their array sizes, Δv and dry masses?

**Related:** [COST-04](#cost-04-cost-power-and-mass-for-lunar-orbits)

### COST-03: Deployment rockets: sweep them

**Depends on:** Nothing

**Why:** One Falcon-Heavy-class limit is used for every design, and its mass limit is for a Mars transfer. The baseline's launch count is set by the volume limit, which has no source (0.34 launches, against 0.20 by mass).

**Where:** `LV_MASS_LIMIT_KG` and `LV_VOLUME_LIMIT_M3` in `src/cost.py`

**Steps:**

Sweep over the rockets available for deployment. Each needs a sourced mass capacity to the Moon and a fairing volume.

**Done when:** Not defined yet.

**Open questions:**

- Which rockets?
- Does one deliver to a transfer orbit or to the final orbit?
- Can planes share a launch?

**Related:** [COST-04](#cost-04-cost-power-and-mass-for-lunar-orbits)

### COST-04: Cost, power and mass for lunar orbits

**Depends on:** Nothing to start. Per-orbit values come from [ORBIT-03](orbits.md#orbit-03-halo-and-nrho-orbits) and [ORBIT-04](orbits.md#orbit-04-frozen-orbits), or from the literature

**Why:** The cost model uses one Δv for every satellite, one rocket, and a dry-mass fit to Mars orbiters. It has no eclipse model.

**Where:** `src/cost.py`, `src/power.py`, `src/presets.py`

**Steps:**

- **Orbit-dependent Δv.** Replace the flat 150 m/s (`DELTA_V_M_S` in `cost.py`) with insertion Δv per orbit family plus **stationkeeping Δv/yr × mission life**.
  - Typical published magnitudes:
    - NRHO insertion is a few hundred m/s on a fast direct transfer, but only tens of m/s on a 3–4-month ballistic lunar transfer like CAPSTONE's. Transfer time vs. Δv is a real trade axis.
    - LLO insertion is roughly 0.8–1 km/s.
    - NRHO stationkeeping is about 1 m/s/yr or less deterministic (a budget of up to ≈ 10 m/s/yr).
  - An unfrozen LLO can need tens to hundreds of m/s/yr.
  - Verify each figure against sources before use.
- **Launch vehicle.** Sweep over rockets, using each one's capacity to the Moon; see [COST-03](#cost-03-deployment-rockets-sweep-them).
- **Dry-mass regression.** Replace the Mars-orbiter regression (`DRY_MASS_*` in `presets.py`) with a lunar or smallsat set (LRO, LADEE, CAPSTONE, Lunar Pathfinder, …). Its solar-array share is already resized for 1 AU, as a stand-in until real buses are available (see [COST-01](#cost-01-satellite-buses-read-them-from-configs-and-sweep-them)).
- **Eclipse model.** Add one; none exists. It should cover Moon shadow (about 48 min per orbit in LLO, depending on β angle) and the multi-hour Earth-shadow events during lunar eclipses, which drive battery sizing. It also matters for the trade itself, because NRHOs can be phased to largely avoid eclipses.
- The stationkeeping metric is deterministic per orbit, so compute it once next to `run_cost_for_constellation` in `main.py`, outside the Monte Carlo loop.

**Done when:** Not defined yet.

**Open questions:**

- Is "cost" launch count (as now), mass, or dollars? Check the RASC-AL theme document for what the judges score.
- Whether to model radiation. NRHO and halo orbits sit mostly outside the magnetosphere, so radiation shows up mainly as shielding mass and lifetime. This is low priority.
- Where the stationkeeping Δv/yr per family comes from: literature lookup tables (fast) or computed from [ORBIT-03](orbits.md#orbit-03-halo-and-nrho-orbits) and [ORBIT-04](orbits.md#orbit-04-frozen-orbits) (slow, but self-consistent).
- Mission lifetime.

**Related:** [COST-01](#cost-01-satellite-buses-read-them-from-configs-and-sweep-them), [COST-02](#cost-02-lunar-orbit-insertion-then-cost-calculations), [COST-03](#cost-03-deployment-rockets-sweep-them), [ORBIT-06](orbits.md#orbit-06-build-the-orbit-generator)

## Blocked

None.

## Deferred

### COST-02: Lunar orbit insertion, then cost calculations

**Depends on:** Waiting: it was set aside during the move from Mars to the Moon

**Why:** Insertion is left out, so masses are too low for any satellite that performs its own insertion.

**Where:** `src/cost.py`

**Steps:**

1. Model insertion into lunar orbit.
2. Then set up the cost calculations. The approach and open questions are in [COST-04](#cost-04-cost-power-and-mass-for-lunar-orbits).

**Done when:** Not defined yet.

**Open questions:** None recorded.

**Related:** [COST-01](#cost-01-satellite-buses-read-them-from-configs-and-sweep-them)
