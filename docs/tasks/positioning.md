# Positioning and timing

Back to the [task index](../../TODOS.md), which explains the format.

## Ready to start

None.

## Needs a decision

None.

## Blocked

### POSITION-01: Evaluate navigation from halo orbits

**Depends on:** [ORBIT-03](orbits.md#orbit-03-halo-and-nrho-orbits) and [VALID-03](requirements_and_validation.md#valid-03-more-results-latency-per-user-scores-and-outage-gaps)

**Why:** The ranging errors come from the Mars study, and the model misrepresents halo and NRHO navigation:
- **No clock state, so minimum fixes are too easy.** The DEM vertical prior plus the missing clock bias let a fix succeed with only 2 satellites (`_covariance_ENU` in `pnt_performance.py`). A real one-way-ranging fix needs 3 satellites plus a DEM, or 4 without one. The geometry itself is not hidden: two nearly parallel halo lines of sight produce a large, ill-conditioned σ2D. The optimism comes from the missing unknown. It also hides the timing service, the "T" in CPNT.
- **The worst-case-σ rule penalises the good satellites.** It takes the maximum σ over all visible satellites (`_compute_pnt_timeseries`), so a single distant halo signal degrades every LLO measurement in a mixed fix.
- **No range-dependent UERE.** Real signal-in-space error grows with relay ephemeris error, which is itself a function of orbit and of how the relay is navigated.
- **Only surface users.** Orbital users are not modelled.
- **No single-satellite or Doppler positioning,** even though `roi_coverage.py` already computes range-rate (`rho_dot_km_s`) and never uses it. Single-satellite Doppler + ranging over a pass is one of the few things a sparse halo constellation does well.
- **No Earth-GNSS sidelobe measurements** (LuGRE-type) as extra rows in the H matrix.

**Where:** `src/pnt_performance.py`, `PNT_PRESETS` in `src/presets.py`

**Steps:**

- Replace the Mars ranging errors with a lunar error budget.

Possible upgrades:
- per-satellite σ (UERE budget)
- an optional clock state
- elevation weighting
- a Doppler / batch-over-pass mode
- an Earth-GNSS augmentation option
- orbital users
- a timing-accuracy metric

**Done when:** Not defined yet.

**Open questions:**

- **What "CPNT" means for this proposal:** LANS/AFS-style one-way broadcast ranging (GNSS-like), two-way ranging, or timing only? The answer changes the model substantially.
- The accuracy target (σ2D, σ3D, timing) and the user classes (surface vs. orbital).
- **How the relays themselves are navigated** (ODTS: orbit determination and time synchronisation). The options are DSN two-way tracking, weak Earth-GNSS (LuGRE got a fix of about 1.5 km at about 63 Earth radii in February 2025; verify before citing), ISL crosslink ranging, or a combination. This sets the relay ephemeris error, the largest term in the user range error, so it must be an explicit assumption.
- **Onboard clock class** (USO vs. CSAC vs. space atomic clock) and the lunar time reference. Coordinated Lunar Time (LTC) runs about 56 µs/day fast relative to Earth clocks; verify the value before citing. These set the timing accuracy that CPNT promises.
- Which halo families to sweep: L1 vs. L2, NRHO resonance (9:2, 4:1 …), north vs. south (the south-pole focus favours southern NRHO apolune).
- CR3BP vs. ephemeris fidelity, as noted under [ORBIT-03](orbits.md#orbit-03-halo-and-nrho-orbits).

## Deferred

None.
