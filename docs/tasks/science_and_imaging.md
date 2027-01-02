# Science and imaging

Back to the [task index](../../TODOS.md), which explains the format.

## Ready to start

None.

## Needs a decision

None.

## Blocked

### IMAGE-01: Imaging and remote sensing

**Depends on:** [SURFACE-01](surface_and_terrain.md#surface-01-surface-users-bases-rovers-and-several-sites) and [SURFACE-02](surface_and_terrain.md#surface-02-terrain-masking). [VALID-03](requirements_and_validation.md#valid-03-more-results-latency-per-user-scores-and-outage-gaps) helps

**Why:** Imaging is one of the study's interests, and nothing exists yet. If the competition judges imaging, move this forward.

**Where:** A new module. `src/roi_coverage.py` already computes the off-nadir angle, the main geometric input

**Steps:**

- **Sensor model:** focal length, aperture, pixel pitch, and detector size give GSD as a function of range and off-nadir angle. `roi_coverage.py` already provides off-nadir per user–satellite pair.
- **Swath and FOV footprint** on the sphere (or the DEM).
- **Illumination:** solar incidence angle and phase from SPICE. At the poles, permanently shadowed regions (PSRs) need low-light, active, or thermal sensing.
- **Revisit and coverage maps** over targets, which needs a target-grid concept separate from comms users.
- **Data volume**, fed into the comms model. This couples imaging to downlink capacity and is where the trade becomes interesting: an imaging satellite in a frozen LLO competes with relay satellites for the trunk.

**Done when:** Not defined yet.

**Open questions:**

- Imaging requirements: GSD, revisit, target set (sites, traverses, PSRs), stereo or change detection? NASA's ESC FY2024 report mentions Artemis imagery requirements, but gives no numbers.
- Whether imaging runs on dedicated satellites or as a hosted payload on relays. A hosted payload makes it a power, pointing, and data-volume conflict inside the same spacecraft.
- Whether surface situational awareness (e.g. imaging rovers and bases for operations) counts, which pushes toward low orbits.

## Deferred

None.
