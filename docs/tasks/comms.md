# Communications

Back to the [task index](../../TODOS.md), which explains the format.

The link math in `src/throughput.py` works anywhere. What's missing is lunar hardware with sourced numbers, and Earth ground stations.

## Ready to start

None.

## Needs a decision

### LINK-01: Crosslink selection: next steps

**Depends on:** Nothing

**Why:** Links between satellites are held until one breaks. The rule in use is in [Choosing crosslinks](../decisions.md#choosing-crosslinks), and the measurements behind it are in [`for_agents/links/`](../../for_agents/links/choosing_isls.md).

**Where:** `src/network_performance.py`, `CROSSLINK_PRESETS` in `src/presets.py`

**Steps:**

- **Charge a setup delay** when a satellite changes partners. Repointing is instant and free today, so holding links doesn't change scores yet.
- **Add the real crosslink types** once the team has specifications. The recipe is above `CROSSLINK_PRESETS`.
- **Compare with planned link schedules** (contact plan design) for mixed halo and low-orbit fleets, and with a fixed +Grid for regular low planes.

**Done when:** Not defined yet.

**Open questions:**

- What are the specifications of the real crosslink types?
- Should changing partners cost a setup delay, and how long?
- What are the slew and acquisition times of the chosen terminals?
- Should all terminals be powered continuously, as `power.py` assumes?

**Related:** [BUG-08](bugs.md#bug-08-crosslink-types-that-cant-link-to-each-other-are-slow), [BUG-09](bugs.md#bug-09-one-crosslink-terminal-per-satellite-is-slow)

### LINK-02: Earth terminals: final numbers, and whether to sweep them

**Depends on:** Nothing

**Why:** The presets are sized for the Earth–Moon distance, but they are placeholders.

**Where:** `DTE_PRESETS` in `src/presets.py`

**Steps:**

Choose sourced numbers for power, dish or telescope size, ground station, losses and rate caps. Today:
- `ka_band` is based on LRO. Its 40 W is from eoPortal, but its 0.75 m dish and 18 m ground antenna are not checked.
- `optical` is based on LLCD, with its losses set so that it gives LLCD's 622 Mbps.
- `optical_100` is the same terminal at 0.113 W, for 125 Mbps at the greatest distance.
- `ka_lunar_dte`, used by the baseline, is a modest stand-in.

**Done when:** Not defined yet.

**Open questions:**

- Which final numbers should be used?
- Should terminals be swept? Today that means defining one spacecraft per terminal, then listing them in a shell's `spacecraft` (sweep mode) or in `spacecraft_sweep` (variants mode).

**Related:** [LINK-05](#link-05-lunar-radios-and-a-realistic-link-budget), [LINK-06](#link-06-earth-link-ground-stations-and-earth-visibility)

### LINK-04: Fixed loss margin for surface terminals

**Depends on:** Nothing

**Why:** The Mars dust model was removed and has no replacement. A simple fixed margin is wanted, e.g. for dust settling on surface terminals.

**Where:** `prox_losses` in the config, which already accepts a fixed dB value

**Steps:**

Choose a value and set it in the config.

**Done when:** Not defined yet.

**Open questions:**

- What loss, in dB?

**Related:** [LINK-07](#link-07-optional-lunar-outage-models)

### LINK-05: Lunar radios and a realistic link budget

**Depends on:** Nothing

**Why:** Surface links are still sized from the Mars study: `ka_band` from relay studies at 19,500 km, and `optical` with a laser for 17,000 km. Rate caps have no source.

**Where:** `PROXIMITY_PRESETS` and the rate caps in `src/presets.py`, `src/throughput.py`, `src/network_performance.py`

**Steps:**

- **Resize the `ka_band` and `optical` surface links** for lunar distances.
- **Add presets:**
  - S-band proximity (LunaNet/LNIS baseline)
  - Ka-band proximity and trunk at LNIS-like frequencies
  - lunar-sized X-band DTE. Ka-band exists as the placeholder `ka_lunar_dte`
  - optical DTE patterned on O2O (≤ 260 Mbps). LLCD-class exists as the placeholder `optical`
  - surface terminals at both ends of the class spectrum (see [SURFACE-01](surface_and_terrain.md#surface-01-surface-users-bases-rovers-and-several-sites))
- **Source the `max_rate_bps` caps.** They are placeholders, and four proximity presets have none (see [known limitations](../../TODOS.md#known-limitations)). Real lunar terminals are modem-limited at tens of Mbps to about 1 Gbps. The caps still set the rate on short surface links, short crosslinks and the `ka_band` Earth link, which would otherwise give about 9 Gbps at 384,400 km. **Until they are sourced, don't rank designs by throughput.** Use the share of time above threshold instead.
- **Adaptive modcod is required, not optional.** The free-space path loss swing between an LLO-to-surface link (≈ 100 km) and an NRHO-to-surface link (≈ 70,000 km) is about 57 dB. A single fixed Eb/N0 threshold cannot represent both, so use a rate-vs-margin table with the cap above.
- **Add capacity sharing.** `network_performance.py` gives every user the full widest-path bottleneck. Nothing divides a relay's or edge's capacity among the users sharing it. With a base plus several rovers on one relay, the reported throughput is optimistic. A per-satellite TDMA/FDMA share is the simple fix; a max-flow over all users is the better one.
- **Low priority, and may never be needed: Earth's atmosphere.** The `optical` surface link's 5 dB atmospheric loss was removed, because that link never leaves the Moon. If the study ever models Earth's atmosphere, e.g. on optical links to ground stations, a loss could be added back there.

**Done when:** Not defined yet.

**Open questions:**

- Which frequency bands? Ka-band was suggested as the backup to optical, because S-band and X-band are congested.
- What is the realistic ceiling for lunar optical links?
- Must the study follow the LunaNet (LNIS) frequencies and waveforms? That strongly limits the presets. NASA buys relay services from commercial providers, so proposals may need to be framed as services that work together. See the [current LNIS version](../reference.md#documents-to-check).
- The frequency plan. Starting points from LNIS/SFCG: S-band surface links near 2.0/2.2 GHz, Ka-band near 23/27 GHz, and the Augmented Forward Signal near 2492 MHz. Check these against the current LNIS document before using them.

**Related:** [SURFACE-01](surface_and_terrain.md#surface-01-surface-users-bases-rovers-and-several-sites), [LINK-02](#link-02-earth-terminals-final-numbers-and-whether-to-sweep-them), [BUG-14](bugs.md#bug-14-the-uhf_electra-antenna-size-and-its-old-label-disagree)

### LINK-07: Optional lunar outage models

**Depends on:** Nothing

**Why:** The Monte Carlo covers component failures only.

**Where:** `src/monte_carlo.py`

**Steps:**

Options:
- Earth weather, for optical links to Earth. O2O used two optical ground stations, White Sands and Table Mountain; LLCD also used ESA's Tenerife station.
- outages caused by eclipses
- dust or plume contamination on surface terminals

**Done when:** Not defined yet.

**Open questions:**

- Is any of this worth modelling for RASC-AL? Probably not, beyond Earth weather.

**Related:** [LINK-04](#link-04-fixed-loss-margin-for-surface-terminals)

## Blocked

### LINK-03: Relay paths to Earth: next steps

**Depends on:** [ORBIT-03](orbits.md#orbit-03-halo-and-nrho-orbits), for dedicated relays on halo orbits

**Why:** `widest_path_dte.py` reports each satellite's best rate to Earth, directly or through other satellites. Any satellite can relay for any other.

**Where:** `src/widest_path_dte.py`

**Steps:**

- **Route through dedicated relays,** such as relay satellites on halo orbits.
- **Add the user's link to a satellite,** for a full user-to-Earth result. Today it covers satellite to Earth only.
- **Check blockage by Earth,** once orbits go far enough from the Moon for it to matter.

**Good to know:** the fastest route wins, however small the gain. On the baseline, routes go through relays about 93% of the time, often to gain about 1% in rate. Extra relays cost nothing in the model. The limit is 6; `--max-relays` changes it.

**Done when:** Not defined yet.

**Open questions:** None recorded.

### LINK-06: Earth link: ground stations and Earth visibility

**Depends on:** [LINK-05](#link-05-lunar-radios-and-a-realistic-link-budget). Halo relays and blockage by Earth also need [ORBIT-01](orbits.md#orbit-01-read-orbits-from-files)

Partly done: a satellite counts as an Earth relay only while it can see Earth, and each satellite has its own range and direction. The list below is what's open.

**Why:** Earth is a single point today, with no ground stations.

**Where:** `src/dte_performance.py`, `src/ephemeris.py`

**Steps:**

- **Add an Earth ground-station set** (DSN, NSN/commercial, optical sites). This needs Earth rotation via the high-precision Earth PCK, per-station elevation masks, and, for optical, weather.
- **Make the Earth a second occulter** for L2-side geometry.
- **Load the Moon PA/ME frame kernels** (`moon_pa_de440_*.bpc` + `moon_de440_*.tf`). The site, libration, and Earth-elevation-from-surface calculations need them, and so do [ORBIT-04](orbits.md#orbit-04-frozen-orbits), [SURFACE-02](surface_and_terrain.md#surface-02-terrain-masking) and [IMAGE-01](science_and_imaging.md#image-01-imaging-and-remote-sensing).
- **Add direct-to-Earth from surface users** as a separate link class. Visibility depends on where the site sits:
  - The central nearside always sees Earth.
  - The far side never does.
  - Near-limb sites, including the south-pole region, see Earth only intermittently. Libration (about ±7.9° in longitude and ±6.7° in latitude) and terrain decide when, so these sites need [SURFACE-02](surface_and_terrain.md#surface-02-terrain-masking).
- **Give L1/L2 halo relays a size parameter.** Halo amplitude decides whether the Moon blocks the relay from Earth's view; this is the design driver behind Queqiao's large L2 halo. Make it an explicit design parameter.
- Add a Sun-exclusion check. Today it exists only in `widest_path_dte.py`.

**Done when:** Not defined yet.

**Open questions:**

- Which Earth network is assumed (DSN, NSN commercial, or LunaNet providers).
- Whether surface DTE is allowed or the architecture is relay-only.
- Whether DTN (store-and-forward) should be credited. If so, the metric changes from instantaneous throughput to data delivered per day.

**Related:** [LINK-02](#link-02-earth-terminals-final-numbers-and-whether-to-sweep-them), [SURFACE-02](surface_and_terrain.md#surface-02-terrain-masking), [ORBIT-03](orbits.md#orbit-03-halo-and-nrho-orbits)

## Deferred

None.
