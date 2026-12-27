"""
network_performance.py -- Mars relay network throughput via prox + ISL

Goal
----
For each constellation in a YAML config, estimate:

  1. User-to-User relay throughput: Can surface users communicate with each other
     at the required data rate (e.g., 10 Mbps) via the satellite constellation?

  2. User-to-DTE-sat throughput: Can surface users reach DTE-capable satellites
     at the required data rate to utilize the Earth trunk?

Both metrics use:
  - Proximity links (user  orbiter) from roi_coverage.py + PROXIMITY_PRESETS
  - ISL links (orbiter  orbiter) from isl_performance NPZ + CROSSLINK_PRESETS
  - Spacecraft configs to determine capabilities

Routing model (widest path)
---------------------------
At each timestep and for each source user:

  - Build a graph with:
      user  sats via proximity links (with atmospheric dust losses)
      sats  sats via ISL links (no dust, above atmosphere)

  - For user-to-user: find widest path to any sat visible to destination user
  - For user-to-DTE: find widest path to any DTE-capable satellite

  - The throughput is the path's bottleneck (min edge capacity along path).

Dust modeling
-------------
Atmospheric dust affects only proximity links (surface  satellite).
ISL links are entirely in space above the dust layer (~50-60 km max).

When dust_conditions array is provided (from Monte Carlo):
  - dust_conditions[user_idx, timestep_idx] indexes into MARS_DUST_BINS
  - Atmospheric losses computed using tau_670 and r_bar_um from that bin
  - RF links use atmospheric_losses_rf_db()
  - Optical proximity links use atmospheric_losses_optical_db()
"""

from __future__ import annotations

import argparse
import csv
import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
import heapq

import numpy as np
import yaml

from constellation import Constellation, load_from_yaml_auto
from roi_coverage import CoverageConfig, simulate_visible_ephemerides_roi
from presets import PROXIMITY_PRESETS, CROSSLINK_PRESETS, LinkParams, MARS_DUST_BINS
from throughput import (
    estimate_data_rate,
    atmospheric_losses_rf_db,
    atmospheric_losses_optical_db,
)
from isl_performance import export_isl_primitives


# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------


@dataclass
class ConstellationNetworkMetrics:
    """Network performance metrics for a constellation."""

    constellation_id: str
    users: int
    timesteps: int
    threshold_mbps: float  # Same threshold for both user-to-user and user-to-DTE

    # User-to-User relay metrics (local Mars communications)
    user_to_user_mean_mbps: float
    user_to_user_p5_mbps: float
    user_to_user_p50_mbps: float
    user_to_user_p95_mbps: float
    user_to_user_pct_ge_threshold: float

    # User-to-DTE-sat metrics (trunk access)
    user_to_dte_mean_mbps: float
    user_to_dte_p5_mbps: float
    user_to_dte_p50_mbps: float
    user_to_dte_p95_mbps: float
    user_to_dte_pct_ge_threshold: float

    # Raw samples (Mbps) for MC aggregation - optional
    user_to_user_samples_mbps: Optional[np.ndarray] = None
    user_to_dte_samples_mbps: Optional[np.ndarray] = None


# ---------------------------------------------------------------------------
# Helpers: loading config + ISL NPZ
# ---------------------------------------------------------------------------


def _load_yaml(path: Path) -> Dict[str, Any]:
    with path.open("r") as f:
        return yaml.safe_load(f) or {}


def _geometry_only_id(constel_id: str) -> str:
    """
    Extract geometry-only portion of constellation_id by stripping spacecraft IDs.

    This allows ISL cache reuse when same geometry is run with different payloads.

    Example:
    Input: S1(17031km_e0.0_0deg_R190_1x2F0C60_AREO_SAT)_S2(15000km_e0.0_55deg_R190_1x5F0_WALKER_KA)
    Output: S1(17031km_e0.0_0deg_R190_1x2F0C60)_S2(15000km_e0.0_55deg_R190_1x5F0)
    """
    import re

    # Remove spacecraft_id suffix from each shell (pattern: _SPACECRAFT_ID) before closing paren
    return re.sub(r"_[A-Z][A-Z0-9_]*\)", ")", constel_id)


def _isl_npz_path_for(constel_id: str, cov_cfg: CoverageConfig) -> Path:
    """Convention for ISL NPZ files.

    Uses geometry-only ID for cache reuse across payload sweeps.
    Includes duration and step to avoid cache collisions when sim params change.
    """
    outdir = Path("results/isl_runs_moon_2body_v2")
    outdir.mkdir(parents=True, exist_ok=True)
    # Strip spacecraft IDs so cache is shared across payload sweeps
    geo_id = _geometry_only_id(constel_id)
    # Include duration and step in filename to avoid cache collisions
    dur_str = f"{cov_cfg.duration_lunar_days:.2f}ld"
    step_str = f"{int(cov_cfg.step_s)}s"
    fname = f"isl_primitives__{geo_id}__{dur_str}_{step_str}.npz"
    return outdir / fname


def _ensure_isl_npz(
    npz_path: Path,
    sats_raw: List[Dict[str, Any]],
    cov_cfg: CoverageConfig,
) -> Tuple[np.ndarray, np.ndarray, Dict[str, Any]]:
    """Load or generate ISL primitives NPZ."""
    if not npz_path.is_file():
        print(f"[network] ISL NPZ not found at {npz_path}. Generating...")
        npz_path.parent.mkdir(parents=True, exist_ok=True)
        export_isl_primitives(
            sat_dicts=sats_raw,
            cfg=cov_cfg,
            out_npz_path=str(npz_path),
            include_feasible=True,
            include_range=True,
            include_tau=True,
            n_workers="auto",
        )

    z = np.load(npz_path)
    if "feasible" not in z or "range_km" not in z or "meta_json" not in z:
        raise KeyError(f"NPZ {npz_path} missing required keys.")

    feasible = z["feasible"]  # (T,S,S) bool
    range_km = z["range_km"]  # (T,S,S) float32
    meta_json = z["meta_json"].item()
    meta = json.loads(meta_json)

    return feasible, range_km, meta


# ---------------------------------------------------------------------------
# Helpers: spacecraft  link presets
# ---------------------------------------------------------------------------


def _build_spacecraft_mode_maps(
    raw_cfg: Dict[str, Any],
) -> Tuple[Dict[str, str], Dict[str, str], Dict[str, str]]:
    """Build spacecraft_id  comms mode maps from YAML."""
    spacecraft_list = raw_cfg.get("spacecraft") or []
    prox_map: Dict[str, str] = {}
    cross_map: Dict[str, str] = {}
    dte_map: Dict[str, str] = {}

    for sc in spacecraft_list:
        sc_id = sc.get("id")
        if not sc_id:
            continue

        prox_map[str(sc_id)] = str(sc.get("proximity_comms", "none") or "none")
        cross_map[str(sc_id)] = str(sc.get("crosslink_comms", "none") or "none")
        dte_map[str(sc_id)] = str(sc.get("dte_comms", "none") or "none")

    return prox_map, cross_map, dte_map


def _shell_to_spacecraft_id(constel: Constellation) -> Dict[str, str]:
    """Map shell_name  spacecraft_id."""
    mapping: Dict[str, str] = {}
    shells = getattr(constel, "shells", []) or []
    for sh in shells:
        shell_name = str(getattr(sh, "name", ""))
        sc_id = getattr(sh, "spacecraft_id", None)
        if shell_name and sc_id:
            mapping[shell_name] = str(sc_id)
    return mapping


def _per_sat_modes(
    constel: Constellation,
    raw_cfg: Dict[str, Any],
) -> Tuple[Dict[str, str], Dict[str, str], Dict[str, bool]]:
    """For each satellite, determine prox mode, crosslink mode, and DTE capability.

    Checks satellite_overrides first (from MC failures), then falls back to
    spacecraft template values.
    """
    prox_sc, cross_sc, dte_sc = _build_spacecraft_mode_maps(raw_cfg)
    shell_to_sc = _shell_to_spacecraft_id(constel)

    # Per-satellite overrides from Monte Carlo failures
    sat_overrides = raw_cfg.get("satellite_overrides", {})

    prox_sat: Dict[str, str] = {}
    cross_sat: Dict[str, str] = {}
    dte_sat: Dict[str, bool] = {}

    sat_dicts = constel.to_satellite_dicts()
    for s in sat_dicts:
        sat_id = str(s.get("name", s.get("sat_id", "")))
        shell_name = str(s.get("shell_name", ""))

        sc_id = shell_to_sc.get(shell_name) or s.get("spacecraft_id")
        if sc_id:
            sc_id = str(sc_id)

        # Get base values from spacecraft template
        if not sc_id:
            base_prox = "none"
            base_cross = "none"
            base_dte = "none"
        else:
            base_prox = prox_sc.get(sc_id, "none") or "none"
            base_cross = cross_sc.get(sc_id, "none") or "none"
            base_dte = dte_sc.get(sc_id, "none") or "none"

        # Apply per-satellite overrides if present
        override = sat_overrides.get(sat_id, {})
        prox_sat[sat_id] = override.get("proximity_comms", base_prox)
        cross_sat[sat_id] = override.get("crosslink_comms", base_cross)
        dte_mode = override.get("dte_comms", base_dte)
        dte_sat[sat_id] = (dte_mode is not None) and (dte_mode != "none")

    return prox_sat, cross_sat, dte_sat


def _link_params_for_sat(
    mode_by_sat: Dict[str, str],
    presets: Dict[str, LinkParams],
) -> Dict[str, LinkParams]:
    """Map sat_id  LinkParams. Omit sats with mode='none'."""
    out: Dict[str, LinkParams] = {}
    for sat_id, mode in mode_by_sat.items():
        if not mode or mode == "none":
            continue
        lp = presets.get(mode)
        if lp is None:
            raise KeyError(f"Unknown comms preset {mode!r} for satellite {sat_id!r}.")
        out[sat_id] = lp
    return out


# ---------------------------------------------------------------------------
# Atmospheric dust losses for proximity links
# ---------------------------------------------------------------------------


def _compute_prox_dust_loss_db(
    elev_deg: float,
    wavelength_m: float,
    dust_bin_idx: int,
) -> float:
    """Compute atmospheric loss in dB for a proximity link given dust conditions.

    Args:
        elev_deg: Elevation angle in degrees
        wavelength_m: Link wavelength in meters
        dust_bin_idx: Index into MARS_DUST_BINS

    Returns:
        Atmospheric attenuation in dB
    """
    dust = MARS_DUST_BINS[dust_bin_idx]

    # Optical links (wavelength < 1 mm)
    if wavelength_m < 1e-3:
        return atmospheric_losses_optical_db(elev_deg, dust.tau_670)

    # RF links
    # Convert wavelength to meters for the RF loss function
    # r_bar_um is the mean particle radius in microns
    return atmospheric_losses_rf_db(
        elev_deg=elev_deg,
        wavelength_m=wavelength_m,
        optical_depth=dust.tau_670,
        particle_size_microns=dust.r_bar_um,
    )


# ---------------------------------------------------------------------------
# Widest-path routing
# ---------------------------------------------------------------------------


def _widest_path_to_sinks(
    user_to_sat_caps: Dict[int, float],
    isl_caps_by_sat: Dict[int, List[Tuple[int, float]]],
    is_sink: np.ndarray,
    S: int,
) -> float:
    """
    Compute widest path (max-min capacity) from user to any sink satellite.

    Args:
        user_to_sat_caps: {sat_index: capacity_bps} for user  sat edges
        isl_caps_by_sat: {i: [(j, capacity_bps), ...]} for sat  sat edges
        is_sink: bool array (S,) marking sink satellites
        S: Total number of satellites

    Returns:
        Best bottleneck capacity in bps, or 0.0 if no sink reachable
    """
    if not np.any(is_sink):
        return 0.0

    # Best capacity discovered so far to each satellite
    best = np.zeros(S, dtype=float)

    # Max-heap of (-capacity, sat_index)
    heap: List[Tuple[float, int]] = []

    # Initialize with user  sat edges
    for idx, cap in user_to_sat_caps.items():
        if cap > 0.0 and 0 <= idx < S:
            best[idx] = cap
            heapq.heappush(heap, (-cap, idx))

    best_to_sink = 0.0

    while heap:
        neg_cap, i = heapq.heappop(heap)
        cap_i = -neg_cap

        # Early termination: can't improve on best_to_sink
        if cap_i <= best_to_sink:
            break

        # Check if this is a sink
        if is_sink[i] and cap_i > best_to_sink:
            best_to_sink = cap_i

        # Propagate to ISL neighbors
        for j, edge_cap in isl_caps_by_sat.get(i, []):
            if edge_cap <= 0.0:
                continue
            new_cap = min(cap_i, edge_cap)
            if new_cap > best[j]:
                best[j] = new_cap
                heapq.heappush(heap, (-new_cap, j))

    return best_to_sink


def _widest_path_to_user(
    src_to_sat_caps: Dict[int, float],
    isl_caps_by_sat: Dict[int, List[Tuple[int, float]]],
    sat_to_dst_caps: Dict[int, float],
    S: int,
) -> float:
    """
    Compute widest path from source user to destination user via satellites.

    The path is: src_user  sat_i  (ISL hops)  sat_j  dst_user

    The bottleneck is min(srcsat_i, ISL hops, sat_jdst).

    Args:
        src_to_sat_caps: {sat_index: capacity_bps} for source user  sat edges
        isl_caps_by_sat: {i: [(j, capacity_bps), ...]} for sat  sat edges
        sat_to_dst_caps: {sat_index: capacity_bps} for sat  dest user edges
        S: Total number of satellites

    Returns:
        Best bottleneck capacity in bps, or 0.0 if no path exists
    """
    if not src_to_sat_caps or not sat_to_dst_caps:
        return 0.0

    # Best capacity discovered so far to each satellite
    best = np.zeros(S, dtype=float)

    # Max-heap of (-capacity, sat_index)
    heap: List[Tuple[float, int]] = []

    # Initialize with source user  sat edges
    for idx, cap in src_to_sat_caps.items():
        if cap > 0.0 and 0 <= idx < S:
            best[idx] = cap
            heapq.heappush(heap, (-cap, idx))

    best_to_dst = 0.0

    while heap:
        neg_cap, i = heapq.heappop(heap)
        cap_i = -neg_cap

        # Early termination: can't improve on best_to_dst
        if cap_i <= best_to_dst:
            break

        # Check if this sat can reach destination user
        dst_cap = sat_to_dst_caps.get(i, 0.0)
        if dst_cap > 0.0:
            # Bottleneck includes the final hop to destination
            path_cap = min(cap_i, dst_cap)
            if path_cap > best_to_dst:
                best_to_dst = path_cap

        # Propagate to ISL neighbors
        for j, edge_cap in isl_caps_by_sat.get(i, []):
            if edge_cap <= 0.0:
                continue
            new_cap = min(cap_i, edge_cap)
            if new_cap > best[j]:
                best[j] = new_cap
                heapq.heappush(heap, (-new_cap, j))

    return best_to_dst


# ---------------------------------------------------------------------------
# Core computation
# ---------------------------------------------------------------------------


def run_network_throughput_for_constellation(
    cfg_path: Path,
    constel: Constellation,
    raw_cfg: Dict[str, Any],
    cov_cfg: CoverageConfig,
    threshold_mbps: float,
    prox_losses_db: float = 0.0,
    isl_losses_db: float = 0.0,
    dust_conditions: Optional[np.ndarray] = None,
) -> ConstellationNetworkMetrics:
    """
    Compute network throughput metrics for one constellation.

    Args:
        cfg_path: Path to YAML config file
        constel: Constellation object
        raw_cfg: Raw YAML config dict
        cov_cfg: Coverage configuration
        threshold_mbps: Threshold for both user-to-user and user-to-DTE metrics
        prox_losses_db: Additional proximity link losses (non-dust)
        isl_losses_db: Additional ISL losses
        dust_conditions: Optional (U, T) array of dust bin indices from Monte Carlo

    Returns:
        ConstellationNetworkMetrics with both useruser and userDTE metrics
    """
    constel_id = getattr(constel, "identifier", "constellation")

    # --- Step 1: Coverage (ROI  sat visibility) ---
    sats_raw = constel.to_satellite_dicts()
    vis, _times, meta_cov = simulate_visible_ephemerides_roi(
        sats_raw,
        cov_cfg,
        n_workers="auto",
        store_vectors=False,
        return_times=False,
    )
    user_points = meta_cov.get("user_points", [])
    U = len(user_points)
    if U == 0:
        raise RuntimeError("coverage meta missing or empty 'user_points'.")

    if not vis or not vis[0]:
        raise RuntimeError("visibility results from coverage are empty.")
    T = len(vis[0])

    # --- Step 2: ISL primitives ---
    npz_path = _isl_npz_path_for(constel_id, cov_cfg)
    feasible, range_km, meta_isl = _ensure_isl_npz(npz_path, sats_raw, cov_cfg)

    T_isl = feasible.shape[0]
    if T_isl != T:
        raise RuntimeError(
            f"Coverage timesteps (T={T}) and ISL timesteps (T={T_isl}) do not match."
        )

    sat_ids_isl: List[str] = meta_isl.get("sat_ids", [])
    if not sat_ids_isl:
        raise RuntimeError("ISL meta missing 'sat_ids'.")
    S = len(sat_ids_isl)

    isl_index_by_sat_id: Dict[str, int] = {
        str(sid): i for i, sid in enumerate(sat_ids_isl)
    }

    # --- Step 3: Per-sat comms modes + LinkParams ---
    prox_mode_by_sat, cross_mode_by_sat, is_dte_by_sat = _per_sat_modes(
        constel, raw_cfg
    )
    prox_params_by_sat = _link_params_for_sat(prox_mode_by_sat, PROXIMITY_PRESETS)
    cross_params_by_sat = _link_params_for_sat(cross_mode_by_sat, CROSSLINK_PRESETS)

    # DTE sink mask
    is_dte_sat_idx = np.zeros(S, dtype=bool)
    for sat_id, is_dte in is_dte_by_sat.items():
        if is_dte:
            idx = isl_index_by_sat_id.get(str(sat_id))
            if idx is not None and 0 <= idx < S:
                is_dte_sat_idx[idx] = True

    if not np.any(is_dte_sat_idx):
        print(f"[network] WARNING: {constel_id!r} has no DTE-capable satellites.")

    # --- Step 4: Compute throughput samples ---
    user_to_user_samples: List[float] = []
    user_to_dte_samples: List[float] = []

    for t_idx in range(T):
        # Build ISL adjacency for this timestep (no dust, above atmosphere)
        isl_caps_by_sat: Dict[int, List[Tuple[int, float]]] = {}
        feas_t = feasible[t_idx]
        rng_t = range_km[t_idx]

        for i in range(S):
            sat_i = sat_ids_isl[i]
            if sat_i not in cross_params_by_sat:
                continue
            lp_i = cross_params_by_sat[sat_i]
            for j in range(S):
                if i == j or not feas_t[i, j]:
                    continue
                sat_j = sat_ids_isl[j]
                if sat_j not in cross_params_by_sat:
                    continue
                d_km = float(rng_t[i, j])
                if d_km <= 0.0:
                    continue
                res = estimate_data_rate(
                    distance_m=d_km * 1e3,
                    p=lp_i,
                    additional_losses_db=isl_losses_db,
                )
                cap_bps = float(res.get("data_rate_bps", 0.0))
                if cap_bps > 0.0:
                    isl_caps_by_sat.setdefault(i, []).append((j, cap_bps))

        # Build per-user proximity capacities and compute routing
        # Cache usersat capacities for destination lookup
        user_sat_caps_cache: List[Dict[int, float]] = []

        for u in range(U):
            # Get dust bin for this (user, timestep)
            if dust_conditions is not None:
                dust_bin_idx = int(dust_conditions[u, t_idx])
            else:
                dust_bin_idx = 0  # P25 (clearest) when no dust specified

            # Build user  sat capacities with dust losses
            user_to_sat_caps: Dict[int, float] = {}
            vis_list = vis[u][t_idx]

            for entry in vis_list:
                sat_id = str(entry.get("sat_id"))
                rho_km = float(entry.get("rho_km", 0.0))
                elev_deg = float(entry.get("elev_deg", 15.0))

                if rho_km <= 0.0:
                    continue

                lp_prox = prox_params_by_sat.get(sat_id)
                if lp_prox is None:
                    continue

                isl_idx = isl_index_by_sat_id.get(sat_id)
                if isl_idx is None:
                    continue

                # Compute atmospheric dust loss
                dust_loss_db = _compute_prox_dust_loss_db(
                    elev_deg=elev_deg,
                    wavelength_m=lp_prox.wavelength_m,
                    dust_bin_idx=dust_bin_idx,
                )
                total_prox_loss_db = prox_losses_db + dust_loss_db

                res = estimate_data_rate(
                    distance_m=rho_km * 1e3,
                    p=lp_prox,
                    additional_losses_db=total_prox_loss_db,
                )
                cap_bps = float(res.get("data_rate_bps", 0.0))
                if cap_bps > 0.0:
                    user_to_sat_caps[isl_idx] = max(
                        user_to_sat_caps.get(isl_idx, 0.0), cap_bps
                    )

            user_sat_caps_cache.append(user_to_sat_caps)

            # User  DTE-sat routing
            cap_to_dte = _widest_path_to_sinks(
                user_to_sat_caps=user_to_sat_caps,
                isl_caps_by_sat=isl_caps_by_sat,
                is_sink=is_dte_sat_idx,
                S=S,
            )
            user_to_dte_samples.append(cap_to_dte)

        # User  User routing (for each source-destination pair)
        for src_u in range(U):
            for dst_u in range(U):
                if src_u == dst_u:
                    continue

                # Use the new routing function that accounts for destination link capacity
                cap_to_user = _widest_path_to_user(
                    src_to_sat_caps=user_sat_caps_cache[src_u],
                    isl_caps_by_sat=isl_caps_by_sat,
                    sat_to_dst_caps=user_sat_caps_cache[dst_u],
                    S=S,
                )
                user_to_user_samples.append(cap_to_user)

    # --- Step 5: Aggregate metrics ---
    def _compute_stats(
        samples: List[float], threshold_mbps: float
    ) -> Tuple[float, float, float, float, float]:
        if not samples:
            return 0.0, 0.0, 0.0, 0.0, 0.0
        arr = np.asarray(samples, dtype=float) / 1e6  # Convert to Mbps
        mean = float(np.mean(arr))
        p5 = float(np.percentile(arr, 5.0))
        p50 = float(np.percentile(arr, 50.0))
        p95 = float(np.percentile(arr, 95.0))
        pct_ge = 100.0 * float(np.count_nonzero(arr >= threshold_mbps)) / len(arr)
        return mean, p5, p50, p95, pct_ge

    u2u_mean, u2u_p5, u2u_p50, u2u_p95, u2u_pct = _compute_stats(
        user_to_user_samples, threshold_mbps
    )
    u2d_mean, u2d_p5, u2d_p50, u2d_p95, u2d_pct = _compute_stats(
        user_to_dte_samples, threshold_mbps
    )

    # Print summary
    print(f"\n=== Network throughput for {constel_id} ===")
    print(f"Users: {U}   Timesteps: {T}   Threshold: {threshold_mbps:.1f} Mbps")
    print(f"\nUser-to-User relay:")
    print(
        f"  mean={u2u_mean:7.2f}  p5={u2u_p5:7.2f}  p50={u2u_p50:7.2f}  p95={u2u_p95:7.2f}  %>=thr={u2u_pct:6.2f}%"
    )
    print(f"\nUser-to-DTE-sat:")
    print(
        f"  mean={u2d_mean:7.2f}  p5={u2d_p5:7.2f}  p50={u2d_p50:7.2f}  p95={u2d_p95:7.2f}  %>=thr={u2d_pct:6.2f}%"
    )

    return ConstellationNetworkMetrics(
        constellation_id=constel_id,
        users=U,
        timesteps=T,
        threshold_mbps=threshold_mbps,
        user_to_user_mean_mbps=u2u_mean,
        user_to_user_p5_mbps=u2u_p5,
        user_to_user_p50_mbps=u2u_p50,
        user_to_user_p95_mbps=u2u_p95,
        user_to_user_pct_ge_threshold=u2u_pct,
        user_to_dte_mean_mbps=u2d_mean,
        user_to_dte_p5_mbps=u2d_p5,
        user_to_dte_p50_mbps=u2d_p50,
        user_to_dte_p95_mbps=u2d_p95,
        user_to_dte_pct_ge_threshold=u2d_pct,
        user_to_user_samples_mbps=np.asarray(user_to_user_samples, dtype=float) / 1e6,
        user_to_dte_samples_mbps=np.asarray(user_to_dte_samples, dtype=float) / 1e6,
    )


# ---------------------------------------------------------------------------
# CSV writer
# ---------------------------------------------------------------------------


def _write_csv(path: Path, rows: List[ConstellationNetworkMetrics]) -> None:
    if not rows:
        return

    path.parent.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    final = path.parent / f"{path.stem}_{timestamp}{path.suffix}"

    fieldnames = [
        "constellation_id",
        "users",
        "timesteps",
        "threshold_mbps",
        "user_to_user_mean_mbps",
        "user_to_user_p5_mbps",
        "user_to_user_p50_mbps",
        "user_to_user_p95_mbps",
        "user_to_user_pct_ge_threshold",
        "user_to_dte_mean_mbps",
        "user_to_dte_p5_mbps",
        "user_to_dte_p50_mbps",
        "user_to_dte_p95_mbps",
        "user_to_dte_pct_ge_threshold",
    ]

    with final.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        for r in rows:
            w.writerow(
                {
                    "constellation_id": r.constellation_id,
                    "users": r.users,
                    "timesteps": r.timesteps,
                    "threshold_mbps": r.threshold_mbps,
                    "user_to_user_mean_mbps": r.user_to_user_mean_mbps,
                    "user_to_user_p5_mbps": r.user_to_user_p5_mbps,
                    "user_to_user_p50_mbps": r.user_to_user_p50_mbps,
                    "user_to_user_p95_mbps": r.user_to_user_p95_mbps,
                    "user_to_user_pct_ge_threshold": r.user_to_user_pct_ge_threshold,
                    "user_to_dte_mean_mbps": r.user_to_dte_mean_mbps,
                    "user_to_dte_p5_mbps": r.user_to_dte_p5_mbps,
                    "user_to_dte_p50_mbps": r.user_to_dte_p50_mbps,
                    "user_to_dte_p95_mbps": r.user_to_dte_p95_mbps,
                    "user_to_dte_pct_ge_threshold": r.user_to_dte_pct_ge_threshold,
                }
            )
    print(f"[network] Wrote metrics CSV: {final}")


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def _parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="Compute user-to-user and user-to-DTE network throughput."
    )
    p.add_argument("config_file", type=str, help="Path to YAML constellation config")
    p.add_argument("--save-csv", action="store_true", help="Write metrics CSV")
    return p.parse_args()


def main() -> None:
    args = _parse_args()
    cfg_path = Path(args.config_file)
    if not cfg_path.is_file():
        raise FileNotFoundError(f"Config file not found: {cfg_path}")

    raw_cfg = _load_yaml(cfg_path)

    # Get settings from YAML
    sim_settings = raw_cfg.get("sim_settings", {})
    prox_losses_list = sim_settings.get("prox_losses", []) or []
    isl_losses_list = sim_settings.get("isl_losses", []) or []
    prox_losses_db = sum(float(x) for x in prox_losses_list)
    isl_losses_db = sum(float(x) for x in isl_losses_list)

    # Both user-to-user and user-to-DTE-sat use the local threshold (10 Mbps)
    # The 100 Mbps DTE trunk threshold is evaluated separately in dte_performance.py
    local_threshold_mbps = float(
        sim_settings.get("local_throughput_threshold_mbps", 10.0)
    )

    cov_cfg = CoverageConfig.from_yaml(str(cfg_path))

    # Load constellation(s)
    obj = load_from_yaml_auto(str(cfg_path))
    constellations = obj if isinstance(obj, list) else [obj]

    print(f"[network] Evaluating {len(constellations)} constellation(s)...")

    rows: List[ConstellationNetworkMetrics] = []

    for constel in constellations:
        metrics = run_network_throughput_for_constellation(
            cfg_path=cfg_path,
            constel=constel,
            raw_cfg=raw_cfg,
            cov_cfg=cov_cfg,
            threshold_mbps=local_threshold_mbps,
            prox_losses_db=prox_losses_db,
            isl_losses_db=isl_losses_db,
            dust_conditions=None,  # CLI mode: no dust (use Monte Carlo for dust)
        )
        rows.append(metrics)

    if args.save_csv:
        outdir = Path("results/network_runs")
        out_csv = outdir / "network_metrics.csv"
        _write_csv(out_csv, rows)


if __name__ == "__main__":
    main()
