"""
widest_path_dte.py

Widest-path analysis for Mars DTE optical link over one full synodic cycle.
Evaluates all relay paths at each timestep and selects the best achievable rate.

Nodes:
  Hub_A, Hub_B  -- two areostationary Mars transmitters at 160 and 220 deg longitude
  SM_L4, SM_L5  -- Sun-Mars Lagrange relay nodes
  SE_L4, SE_L5  -- Sun-Earth Lagrange relay nodes
  GEO_A, GEO_B  -- two independent GEO relay terminals at Earth

Each hop is evaluated using the Optical-sym link budget (76cm symmetric, 63W, 1550nm).
For relay paths, the path rate is the minimum rate across all hops (bottleneck).
Solar exclusion zone: links passing within SUN_EXCLUSION_DEG of the Sun are blocked.
Mars occultation: checked per hop (segment vs. Mars sphere) in build_rate_cache.

Monte Carlo: per timestep, N_MC_SAMPLES independent failure draws applied to all
failable nodes. MC statistics (mean, p5, p50, p95, pct_above_threshold) reported
alongside deterministic best-path result.

Reuses from existing modules:
  dte_performance: ensure_spice_initialized, _los_mask_spherical, _moon_mean_radius_km
  monte_carlo:     MonteCarloSettings, sample_failures_for_satellites
  throughput:      estimate_data_rate_optical
  presets:         LinkParams

Outputs:
  widest_path_dte_results.csv  -- per-timestep deterministic + MC statistics

Usage:
  python widest_path_dte.py
  python widest_path_dte.py --start 2035-01-01 --steps 500 --exclusion-deg 3.0
"""

import argparse
import csv
from collections import deque
from datetime import datetime
import math
import sys
from pathlib import Path

import numpy as np
import spiceypy as sp

sys.path.insert(0, str(Path(__file__).parent))
from dte_performance import (
    ensure_spice_initialized,
    INERTIAL_FRAME,
    ABERRATION,
    _los_mask_spherical,
    _moon_mean_radius_km,
)
from monte_carlo import MonteCarloSettings, sample_failures_for_satellites
from throughput import estimate_data_rate_optical
from presets import LinkParams

# ---------------------------- Config ----------------------------

AU_TO_M = 1.495978707e11
MARS_ROT_RATE_RAD_S = 2.0 * math.pi / 88775.244147  # Mars sidereal rotation rate
AREO_ALTITUDE_KM = 17031.0  # Areostationary altitude (km)
HUB_A_LON_DEG = 160.0  # Hub A areostationary longitude
HUB_B_LON_DEG = 220.0  # Hub B areostationary longitude
MARS_RADIUS_KM = 3389.5  # Mars mean radius (km)

SUN_EXCLUSION_DEG = 5.0
MAX_RELAYS = 6  # most relays one route may use
# Lagrange points are placed by rotating each planet +/-60 deg about the frame Z axis,
# so Z must be the ecliptic pole (J2000 Z is Earth's equatorial pole).
LAGRANGE_FRAME = "ECLIPJ2000"
SYNODIC_PERIOD_DAYS = 779.94
DEFAULT_START_UTC = "2035-01-01T00:00:00"
DEFAULT_STEPS = 78  # ~10 days per step over one synodic cycle
N_MC_SAMPLES = 200
MC_RANDOM_SEED = 42
PROB_NODE_FAILURE = 0.10  # 10% per node
THRESHOLD_MBPS = 100.0

# All hops: symmetric terminal on every node (Mars, Lagrange, GEO).
# Ae = 0.270 m^2 required for 100 Mbps at Mars aphelion (1.666 AU); ~76cm @ 60% eff.
TERMINAL_SPACE = LinkParams(
    wavelength_m=1.55e-6,
    tx_power_w=63.0,
    tx_effective_aperture_m2=0.270,
    rx_effective_aperture_m2=0.270,
    derating_factor_linear=1.2,
    beams_per_terminal=1,
    photons_per_bit=2.0,
)
TERMINAL_GEO = TERMINAL_SPACE

# Failable nodes -- each has independent PROB_NODE_FAILURE chance per MC sample.
# Hubs also subject to Mars occultation per timestep.
ALL_NODE_NAMES = [
    "Hub_A",
    "Hub_B",
    "SM_L4",
    "SM_L5",
    "SE_L4",
    "SE_L5",
    "GEO_A",
    "GEO_B",
]
RELAY_NODES = ["SM_L4", "SM_L5", "SE_L4", "SE_L5"]
GEO_NODES = ["GEO_A", "GEO_B"]
HUB_NODES = ["Hub_A", "Hub_B"]

# ---------------------------- SPICE helpers ----------------------------


def et_from_utc(utc_str: str) -> float:
    return sp.str2et(utc_str)


def body_pos_km(body: str, et: float, observer: str = "SUN") -> np.ndarray:
    state, _ = sp.spkezr(body, et, LAGRANGE_FRAME, ABERRATION, observer)
    return np.array(state[:3], dtype=float)


def lagrange_l4_pos_km(p2_km: np.ndarray) -> np.ndarray:
    """L4: 60 deg ahead of parent body. Z preserved for inclination."""
    r_3d = np.linalg.norm(p2_km)
    theta = math.atan2(p2_km[1], p2_km[0]) + math.radians(60.0)
    return np.array([r_3d * math.cos(theta), r_3d * math.sin(theta), p2_km[2]])


def lagrange_l5_pos_km(p2_km: np.ndarray) -> np.ndarray:
    """L5: 60 deg behind parent body. Z preserved for inclination."""
    r_3d = np.linalg.norm(p2_km)
    theta = math.atan2(p2_km[1], p2_km[0]) - math.radians(60.0)
    return np.array([r_3d * math.cos(theta), r_3d * math.sin(theta), p2_km[2]])


def hub_pos_mars_centered_km(lon_deg: float, et: float, et0: float) -> np.ndarray:
    """
    Areostationary hub position in Mars-centered inertial frame (km).
    Circular equatorial orbit at areostationary altitude.
    Longitude is areocentric longitude at epoch et0; rotates with Mars.
    """
    r = MARS_RADIUS_KM + AREO_ALTITUDE_KM
    lon_rad = math.radians(lon_deg) + MARS_ROT_RATE_RAD_S * (et - et0)
    return np.array([r * math.cos(lon_rad), r * math.sin(lon_rad), 0.0])


# ---------------------------- Geometry ----------------------------


def sun_separation_deg(a_km: np.ndarray, b_km: np.ndarray) -> float:
    """
    Smaller of the two Sun-separation angles seen from each end of link a-b
    (heliocentric frame): the angle between the line of sight to the other
    node and the direction to the Sun. For a ground-to-deep-space link this is
    the Sun-Earth-Probe angle.
    """

    def angle_deg(u: np.ndarray, v: np.ndarray) -> float:
        cos_ang = np.dot(u, v) / (np.linalg.norm(u) * np.linalg.norm(v))
        return math.degrees(math.acos(np.clip(cos_ang, -1.0, 1.0)))

    at_a = angle_deg(b_km - a_km, -a_km)
    at_b = angle_deg(a_km - b_km, -b_km)
    return min(at_a, at_b)


def blocked_by_mars(
    a_km: np.ndarray, b_km: np.ndarray, mars_km: np.ndarray, mars_R_km: float
) -> bool:
    """True if segment a-b passes through the Mars sphere (heliocentric frame)."""
    ab = b_km - a_km
    t = np.clip(np.dot(mars_km - a_km, ab) / np.dot(ab, ab), 0.0, 1.0)
    closest = a_km + t * ab
    return bool(np.linalg.norm(closest - mars_km) < mars_R_km)


def hop_rate_bps(
    a_km: np.ndarray,
    b_km: np.ndarray,
    terminal: LinkParams,
    exclusion_deg: float,
    mars_km: np.ndarray,
    mars_R_km: float,
) -> float:
    """Rate in bps for one hop. Returns 0 if solar-excluded or occulted by Mars."""
    if sun_separation_deg(a_km, b_km) < exclusion_deg:
        return 0.0
    if blocked_by_mars(a_km, b_km, mars_km, mars_R_km):
        return 0.0
    dist_m = np.linalg.norm(b_km - a_km) * 1e3
    return float(estimate_data_rate_optical(dist_m, terminal)["data_rate_bps"])


# ---------------------------- BFS widest path ----------------------------


def build_rate_cache(
    node_pos: dict, exclusion_deg: float, mars_km: np.ndarray, mars_R_km: float
) -> dict:
    """
    Precompute hop rates between all node pairs for a given timestep.
    Called once per timestep; reused across all MC samples.

    Cache key: (node_a, node_b) -- ordered, since links are directional
    (same physics either way for symmetric terminals, but keeps BFS logic clean).
    Cache value: rate in bps (0.0 if solar-excluded or occulted by Mars).
    Mars occultation is checked per hop, so a hub hidden from Earth can still
    reach a Lagrange relay it can see.

    Failure modes considered and ruled out:
    - Cache is built from fixed node positions, not node availability.
      The BFS checks availability before reading the cache -- failed/occulted
      nodes are simply never queried. The cache stores physics only.
    - GEO_A and GEO_B are co-located, so their cached rates are identical.
      This is correct -- they are independently failable but physically the same.
    - Hub heliocentric positions include the ~20,000 km Mars offset. This is
      correctly reflected in the cache since hub_pos uses actual heliocentric km.
    """
    cache = {}
    all_nodes = list(node_pos.keys())
    for a in all_nodes:
        for b in all_nodes:
            if a == b:
                continue
            # Skip co-located pairs (GEO_A/GEO_B share the same position).
            # Distance would be zero causing log10 domain error in FSPL.
            # BFS never routes between two GEO nodes so these entries are unused.
            if a in GEO_NODES and b in GEO_NODES:
                continue
            if a in HUB_NODES and b in HUB_NODES:
                continue
            terminal = TERMINAL_GEO if b in GEO_NODES else TERMINAL_SPACE
            cache[(a, b)] = hop_rate_bps(
                node_pos[a], node_pos[b], terminal, exclusion_deg, mars_km, mars_R_km
            )
    return cache


def widest_path_rate_bps(
    rate_cache: dict,
    available_hubs: list,
    available_relay: list,
    available_geo: list,
    max_relays: int = MAX_RELAYS,
) -> tuple:
    """
    Find widest path from any available hub to any available GEO node.
    Uses precomputed rate_cache -- no geometry calls inside BFS.
    Returns (best_rate_bps, best_path_name).

    available_hubs:  subset of HUB_NODES not failed and not occulted
    available_relay: subset of RELAY_NODES not failed
    available_geo:   subset of GEO_NODES not failed
    max_relays:      most relays a route may use; 0 means direct only

    Routes grow one hop at a time, so shorter ones are always looked at first. A route is
    dropped if an earlier one from the same hub reached the same node at least as fast:
    whatever follows, the earlier route does as well with no more relays. This only saves
    time. It never changes the best rate or the route returned.
    """
    if not available_hubs or not available_geo:
        return 0.0, "none"

    best_rate = 0.0
    best_path = "none"

    for hub in available_hubs:
        fastest_to = {hub: float("inf")}  # best rate found so far to each node
        queue = deque()
        queue.append((hub, frozenset([hub]), [hub], float("inf")))
        while queue:
            node, visited, path, bottleneck = queue.popleft()
            # Try hop to each available GEO
            for geo in available_geo:
                r = rate_cache.get((node, geo), 0.0)
                path_rate = min(bottleneck, r)
                if path_rate > best_rate:
                    best_rate = path_rate
                    best_path = "->".join(path + [geo])
            # Expand to unvisited available relay nodes. path holds the hub and the relays so far
            if len(path) <= max_relays:
                for nxt in available_relay:
                    if nxt not in visited:
                        r = rate_cache.get((node, nxt), 0.0)
                        if r > 0.0:
                            new_bottleneck = min(bottleneck, r)
                            if new_bottleneck <= fastest_to.get(nxt, 0.0):
                                continue
                            fastest_to[nxt] = new_bottleneck
                            queue.append(
                                (nxt, visited | {nxt}, path + [nxt], new_bottleneck)
                            )

    return best_rate, best_path


# ---------------------------- Hub occultation ----------------------------


def hub_occultation_mask(
    hub_pos_mars: dict,
    mars_km: np.ndarray,
    earth_km: np.ndarray,
    mars_R_km: float,
) -> dict:
    """
    Check which hubs have line-of-sight toward Earth (not occulted by Mars).
    hub_pos_mars: {hub_name: position in Mars-centered frame (km)}
    Returns {hub_name: bool} -- True if hub has LOS to Earth.
    """
    # Unit vector Mars -> Earth in heliocentric frame
    u_earth = earth_km - mars_km
    u_earth = u_earth / np.linalg.norm(u_earth)

    hub_names = list(hub_pos_mars.keys())
    r_km = np.array([hub_pos_mars[h] for h in hub_names], dtype=float)  # (N, 3)

    # _los_mask_spherical: True where LOS exists (not occulted)
    los = _los_mask_spherical(r_km, u_earth, mars_R_km, emin_deg=0.0)
    return {h: bool(los[i]) for i, h in enumerate(hub_names)}


# ---------------------------- Monte Carlo ----------------------------


def mc_settings_default() -> MonteCarloSettings:
    """Default MC settings matching thesis pattern (200 samples, 10% failure)."""
    from dataclasses import dataclass

    # Build a minimal MonteCarloSettings without YAML
    # All subsystem failure probs set to PROB_NODE_FAILURE since we only
    # model node-level (spacecraft) failures here -- no subsystem breakdown.
    return MonteCarloSettings(
        enabled=True,
        n_samples=N_MC_SAMPLES,
        random_seed=MC_RANDOM_SEED,
        prob_spacecraft_failure=PROB_NODE_FAILURE,
        prob_prox_failure=0.0,
        prob_isl_failure=0.0,
        prob_dte_failure=0.0,
        prob_pnt_failure=0.0,
    )


def run_mc_timestep(
    rate_cache: dict,
    relays: list,
    mc: MonteCarloSettings,
    rng: np.random.Generator,
    record_details: bool = False,
) -> tuple:
    """
    Run N_MC_SAMPLES failure draws for one timestep.
    rate_cache is precomputed once per timestep -- reused across all samples.

    Returns:
        rates: np.ndarray of shape (N_MC_SAMPLES,) with best rate in bps
        details: list of dicts per sample (only populated if record_details=True)
            each dict: {failed, avail_hubs, avail_relay, avail_geo, path, rate_mbps}
    """
    rates = np.zeros(N_MC_SAMPLES, dtype=float)
    details = []

    for s in range(N_MC_SAMPLES):
        events = sample_failures_for_satellites(
            satellite_names=ALL_NODE_NAMES,
            mc=mc,
            rng=rng,
        )
        failed = set(events.failed_satellites)

        # Available hubs: not failed (Mars occultation is handled per hop in rate_cache)
        avail_hubs = [h for h in HUB_NODES if h not in failed]
        avail_relay = [n for n in relays if n not in failed]
        avail_geo = [g for g in GEO_NODES if g not in failed]

        rate, best_path = widest_path_rate_bps(
            rate_cache, avail_hubs, avail_relay, avail_geo
        )
        rates[s] = rate

        if record_details:
            details.append(
                {
                    "failed": sorted(failed),
                    "avail_hubs": avail_hubs,
                    "avail_relay": avail_relay,
                    "avail_geo": avail_geo,
                    "path": best_path,
                    "rate_mbps": rate / 1e6,
                }
            )

    return rates, details


# ---------------------------- Main ----------------------------


def run(
    start_utc: str, n_steps: int, exclusion_deg: float, relays: list, out_path: Path
) -> None:
    """relays: subset of RELAY_NODES included in routing (others are ignored)."""
    ensure_spice_initialized()
    moon_R_km = _moon_mean_radius_km()
    mc = mc_settings_default()
    rng = np.random.default_rng(MC_RANDOM_SEED)

    print(f"[widest_path] Start: {start_utc}")
    print(f"[widest_path] Steps: {n_steps} over {SYNODIC_PERIOD_DAYS:.1f} days")
    print(f"[widest_path] Solar exclusion: {exclusion_deg} deg")
    print(
        f"[widest_path] Terminal: 76cm symmetric all nodes "
        f"({TERMINAL_SPACE.tx_power_w}W, Ae={TERMINAL_SPACE.tx_effective_aperture_m2:.4f} m^2)"
    )
    print(
        f"[widest_path] MC: {N_MC_SAMPLES} samples/step, "
        f"node failure prob={PROB_NODE_FAILURE:.0%}, seed={MC_RANDOM_SEED}"
    )
    print(
        f"[widest_path] Hubs: Hub_A@{HUB_A_LON_DEG}deg, Hub_B@{HUB_B_LON_DEG}deg areostationary"
    )

    print(f"[widest_path] Relays: {', '.join(relays) if relays else 'none (direct only)'}")

    et0 = et_from_utc(start_utc)
    step_s = SYNODIC_PERIOD_DAYS * 86400.0 / n_steps

    rows = []

    for i in range(n_steps):
        et = et0 + i * step_s
        utc_str = sp.et2utc(et, "ISOC", 0)
        day = i * SYNODIC_PERIOD_DAYS / n_steps

        # Heliocentric positions
        mars_km = body_pos_km("MARS BARYCENTER", et, "SUN")
        earth_km = body_pos_km("EARTH BARYCENTER", et, "SUN")

        # GEO nodes co-located at Earth (independently failable)
        geo_km = earth_km.copy()

        # Lagrange points
        se_l4_km = lagrange_l4_pos_km(earth_km)
        se_l5_km = lagrange_l5_pos_km(earth_km)
        sm_l4_km = lagrange_l4_pos_km(mars_km)
        sm_l5_km = lagrange_l5_pos_km(mars_km)

        # Hub positions in Mars-centered frame (for occultation check)
        hub_a_mars = hub_pos_mars_centered_km(HUB_A_LON_DEG, et, et0)
        hub_b_mars = hub_pos_mars_centered_km(HUB_B_LON_DEG, et, et0)

        # Hub positions in heliocentric frame (hub_a_mars is in km, mars_km is in km)
        hub_a_helio = mars_km + hub_a_mars
        hub_b_helio = mars_km + hub_b_mars

        # Hub line of sight to Earth -- reported only; routing uses per-hop occultation
        hub_los = hub_occultation_mask(
            {"Hub_A": hub_a_mars, "Hub_B": hub_b_mars},
            mars_km,
            earth_km,
            moon_R_km,
        )

        # Node positions in heliocentric frame
        node_pos = {
            "Hub_A": hub_a_helio,
            "Hub_B": hub_b_helio,
            "SM_L4": sm_l4_km,
            "SM_L5": sm_l5_km,
            "SE_L4": se_l4_km,
            "SE_L5": se_l5_km,
            "GEO_A": geo_km,
            "GEO_B": geo_km,
        }

        # Build rate cache once per timestep -- reused across all MC samples
        rate_cache = build_rate_cache(node_pos, exclusion_deg, mars_km, moon_R_km)

        # Deterministic best path (all nodes available, occultation applied per hop)
        det_rate, det_path = widest_path_rate_bps(
            rate_cache, HUB_NODES, relays, GEO_NODES
        )

        # Monte Carlo -- uses cached rates, no geometry recomputation
        # Record details for worst-window steps (50-72) for deep diagnostics
        in_worst_window = 50 <= i <= 72
        mc_rates, mc_details = run_mc_timestep(
            rate_cache, relays, mc, rng, record_details=in_worst_window
        )
        mars_earth_dist_au = np.linalg.norm(mars_km - earth_km) / (AU_TO_M / 1e3)

        row = {
            "step": i,
            "utc": utc_str,
            "day_in_cycle": round(day, 2),
            "mars_earth_dist_au": round(mars_earth_dist_au, 4),
            "hub_a_earth_los": int(hub_los["Hub_A"]),
            "hub_b_earth_los": int(hub_los["Hub_B"]),
            "det_best_path": det_path,
            "det_best_rate_mbps": round(det_rate / 1e6, 3),
            "mc_mean_mbps": round(float(np.mean(mc_rates)) / 1e6, 3),
            "mc_p5_mbps": round(float(np.percentile(mc_rates, 5)) / 1e6, 3),
            "mc_p50_mbps": round(float(np.percentile(mc_rates, 50)) / 1e6, 3),
            "mc_p95_mbps": round(float(np.percentile(mc_rates, 95)) / 1e6, 3),
            "mc_pct_above_threshold": round(
                100.0 * float(np.mean(mc_rates >= THRESHOLD_MBPS * 1e6)), 1
            ),
        }
        rows.append(row)

        # Progress + diagnostics every 10 steps
        if i % 10 == 0:
            # 1. Hub occultation status
            hub_status = " ".join(
                f"{h}={'LOS' if hub_los[h] else 'OCC'}" for h in HUB_NODES
            )
            # 2. Best path hop distances and rates
            hop_diag = ""
            if det_path != "none":
                path_nodes = det_path.split("->")
                hop_parts = []
                for j in range(len(path_nodes) - 1):
                    a, b = path_nodes[j], path_nodes[j + 1]
                    d_au = np.linalg.norm(node_pos[a] - node_pos[b]) / (AU_TO_M / 1e3)
                    r_mbps = rate_cache.get((a, b), 0.0) / 1e6
                    hop_parts.append(f"{a}->{b}:{d_au:.2f}AU/{r_mbps:.0f}Mbps")
                hop_diag = "  hops=[" + ", ".join(hop_parts) + "]"
            # 3. MC stats summary
            mc_diag = (
                f"  mc: p5={row['mc_p5_mbps']:.0f} "
                f"p50={row['mc_p50_mbps']:.0f} "
                f"p95={row['mc_p95_mbps']:.0f} "
                f"pct>={THRESHOLD_MBPS:.0f}={row['mc_pct_above_threshold']:.0f}%"
            )
            print(
                f"  step {i:3d}/{n_steps}  day={day:6.1f}  dist={mars_earth_dist_au:.3f}AU  "
                f"{hub_status}  det={det_path}@{det_rate / 1e6:.0f}Mbps"
            )
            print(f"   {hop_diag}")
            print(f"   {mc_diag}")

            # Deep diagnostic for worst-window steps: show all pairwise distances
            # and break down what caused failures across MC samples
            if in_worst_window and mc_details:
                # All pairwise hop rates from cache
                print(f"   [diag] all hop rates (AU / Mbps):")
                key_hops = [
                    ("Hub_A", "SM_L4"),
                    ("Hub_A", "SM_L5"),
                    ("Hub_B", "SM_L4"),
                    ("Hub_B", "SM_L5"),
                    ("Hub_A", "SE_L4"),
                    ("Hub_A", "SE_L5"),
                    ("Hub_B", "SE_L4"),
                    ("Hub_B", "SE_L5"),
                    ("SM_L4", "SE_L4"),
                    ("SM_L4", "SE_L5"),
                    ("SM_L5", "SE_L4"),
                    ("SM_L5", "SE_L5"),
                    ("SE_L4", "GEO_A"),
                    ("SE_L5", "GEO_A"),
                    ("SM_L4", "GEO_A"),
                    ("SM_L5", "GEO_A"),
                    ("Hub_A", "GEO_A"),
                    ("Hub_B", "GEO_A"),
                ]
                for a, b in key_hops:
                    r = rate_cache.get((a, b), None)
                    if r is not None:
                        d = np.linalg.norm(node_pos[a] - node_pos[b]) / (AU_TO_M / 1e3)
                        flag = " <BELOW" if r / 1e6 < THRESHOLD_MBPS else ""
                        print(f"     {a}->{b}: {d:.3f}AU / {r / 1e6:.1f}Mbps{flag}")

                # Failure breakdown: count failure patterns among below-threshold samples
                below = [d for d in mc_details if d["rate_mbps"] < THRESHOLD_MBPS]
                above = [d for d in mc_details if d["rate_mbps"] >= THRESHOLD_MBPS]
                print(
                    f"   [diag] below threshold: {len(below)}/{len(mc_details)} samples"
                )

                # Count which nodes were failed in below-threshold samples
                if below:
                    from collections import Counter

                    node_fail_counts = Counter()
                    pattern_counts = Counter()
                    for d in below:
                        pattern_counts[tuple(d["failed"])] += 1
                        for f in d["failed"]:
                            node_fail_counts[f] += 1
                    print(
                        f"   [diag] node failure frequency in below-threshold samples:"
                    )
                    for node, cnt in node_fail_counts.most_common():
                        print(
                            f"     {node}: failed in {cnt}/{len(below)} below-threshold samples ({100 * cnt / len(below):.0f}%)"
                        )
                    print(f"   [diag] top failure patterns:")
                    for pattern, cnt in pattern_counts.most_common(5):
                        print(f"     {list(pattern)}: {cnt} samples")

    # Write CSV -- append timestamp to filename
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_path = out_path.parent / f"{out_path.stem}_{timestamp}{out_path.suffix}"
    fieldnames = list(rows[0].keys())
    with out_path.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        w.writerows(rows)

    # Summary
    det_rates = np.array([r["det_best_rate_mbps"] for r in rows])
    mc_p50s = np.array([r["mc_p50_mbps"] for r in rows])
    mc_pcts = np.array([r["mc_pct_above_threshold"] for r in rows])

    print(f"\n[widest_path] Results written to: {out_path}")
    print(
        f"[widest_path] Deterministic -- mean: {det_rates.mean():.1f}  "
        f"p5: {np.percentile(det_rates, 5):.1f}  "
        f"p50: {np.percentile(det_rates, 50):.1f}  "
        f"p95: {np.percentile(det_rates, 95):.1f} Mbps"
    )
    print(
        f"[widest_path] Deterministic fraction above {THRESHOLD_MBPS:.0f} Mbps: "
        f"{100.0 * np.mean(det_rates >= THRESHOLD_MBPS):.1f}%"
    )
    print(f"[widest_path] MC p50 -- mean over cycle: {mc_p50s.mean():.1f} Mbps")
    print(
        f"[widest_path] MC pct above {THRESHOLD_MBPS:.0f} Mbps -- "
        f"mean: {mc_pcts.mean():.1f}%  "
        f"worst timestep: {mc_pcts.min():.1f}%"
    )


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Widest-path DTE optical link analysis with MC"
    )
    parser.add_argument(
        "--start",
        default=DEFAULT_START_UTC,
        help=f"Start epoch UTC ISO (default: {DEFAULT_START_UTC})",
    )
    parser.add_argument(
        "--steps",
        type=int,
        default=DEFAULT_STEPS,
        help=f"Number of timesteps (default: {DEFAULT_STEPS})",
    )
    parser.add_argument(
        "--exclusion-deg",
        type=float,
        default=SUN_EXCLUSION_DEG,
        help=f"Solar exclusion half-angle deg (default: {SUN_EXCLUSION_DEG})",
    )
    parser.add_argument(
        "--relays",
        default=",".join(RELAY_NODES),
        help="Comma-separated relay nodes to include, or 'none' for direct only "
        f"(default: {','.join(RELAY_NODES)})",
    )
    parser.add_argument(
        "--out",
        default="widest_path_dte_results.csv",
        help="Output CSV (default: widest_path_dte_results.csv)",
    )
    args = parser.parse_args()
    relays = [] if args.relays == "none" else args.relays.split(",")
    unknown = [r for r in relays if r not in RELAY_NODES]
    if unknown:
        parser.error(f"unknown relay nodes: {unknown}")
    run(args.start, args.steps, args.exclusion_deg, relays, Path(args.out))


if __name__ == "__main__":
    main()
