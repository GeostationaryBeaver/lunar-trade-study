# Surface users and terrain

Back to the [task index](../../TODOS.md), which explains the format.

## Ready to start

None.

## Needs a decision

None.

## Blocked

### SURFACE-01: Surface users: bases, rovers and several sites

**Depends on:** [LINK-05](comms.md#link-05-lunar-radios-and-a-realistic-link-budget)

**Why:** Users are four fixed points: the landing site, plus three around it. They all use the same hardware.

**Where:** `roi_user_points` in `src/roi_coverage.py`, `PROXIMITY_PRESETS` in `src/presets.py`

**Steps:**

- Replace the four-point ROI (`roi_user_points` in `roi_coverage.py`) with a **user list**. Each entry gets a class (`base` | `rover` | `orbiter-user`), its own terminal preset (gain, power, G/T), and either a fixed location or a **time-tagged trajectory** (rovers).
- Split proximity links into forward and return, since a rover-class transmitter is the bottleneck on return.
- Today the surface end is baked into the *satellite's* proximity preset (`PROXIMITY_PRESETS` in `presets.py`). Decouple it.

**Done when:** Not defined yet.

**Open questions:**

- Candidate sites (south-pole ridge, Shackleton rim, far side?).
- Rover traverse envelope and terminal class (omni or low-gain vs. a steerable dish).
- Base terminal size and power.
- Whether orbital users (e.g. Gateway, landers in descent) are in scope for comms or PNT.

**Related:** [SURFACE-02](#surface-02-terrain-masking), [POSITION-01](positioning.md#position-01-evaluate-navigation-from-halo-orbits)

### SURFACE-02: Terrain masking

**Depends on:** [SURFACE-01](#surface-01-surface-users-bases-rovers-and-several-sites)

**Why:** The model uses one elevation mask for all directions. Real terrain is essential at the south pole.

**Where:** `simulate_visible_ephemerides_roi` in `src/roi_coverage.py`

**Steps:**

- Replace the spherical elevation-only mask (in `simulate_visible_ephemerides_roi`) with a per-site **horizon profile** (azimuth → minimum elevation) precomputed from LOLA south-pole DEMs. Use it for orbiter visibility, surface DTE, illumination (for imaging and power), and surface-to-surface paths if rover–base direct links are in scope.
- A per-site precomputed horizon mask is cheap at runtime; full ray-casting per timestep is not.

**Done when:** Not defined yet.

**Open questions:**

- DEM resolution and extent (polar 5–20 m/px products are large).
- Whether rovers need a mask along their whole traverse or only at waypoints.
- Whether site selection is part of the trade or a fixed input.

**Related:** [LINK-06](comms.md#link-06-earth-link-ground-stations-and-earth-visibility), [ORBIT-03](orbits.md#orbit-03-halo-and-nrho-orbits), [IMAGE-01](science_and_imaging.md#image-01-imaging-and-remote-sensing)

## Deferred

None.
