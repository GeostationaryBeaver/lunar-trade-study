# pnt_performance.py
"""
PNT performance via static constrained LS (ENU) for Mars.

Computes per-user, per-timestep position accuracy (sigma_2D, sigma_3D) following the
same pattern as prox_performance.py.

Key assumptions:
- CSAC clock (no clock bias state) - state is [E,N,U] only
- Mars thin atmosphere (~0.6% Earth) - no elevation-dependent weighting
- DEM vertical prior augments horizontal geometry
- Elevation mask (from coverage) handles terrain blockage

Outputs:
- sigma_2D, sigma_3D at each (user, timestep)
- % time meeting horizontal accuracy threshold (sigma_2D <= threshold)
- Percentiles (P5, P50, P95) across flattened UxT samples
- Satellite visibility distribution (n=0,1,2,3,>=4)
"""

from __future__ import annotations

import argparse
import csv
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import yaml

from constellation import Constellation, load_from_yaml_auto, resolve_for_pnt
from roi_coverage import CoverageConfig, simulate_visible_ephemerides_roi


# ---------- Data structures ----------


@dataclass
class PntMetrics:
    """PNT performance metrics for a constellation."""

    constellation_id: str
    users: int
    timesteps: int
    threshold_m: float

    # Threshold metric (sigma2D <= threshold)
    pct_time_meet_threshold: float

    # Position accuracy percentiles (flattened UxT samples)
    sigma2d_p5_m: float
    sigma2d_p50_m: float
    sigma2d_p95_m: float

    sigma3d_p5_m: float
    sigma3d_p50_m: float
    sigma3d_p95_m: float

    # Satellite visibility distribution
    n0_pct: float  # % with n = 0
    n1_pct: float  # % with n = 1
    n2_pct: float  # % with n = 2
    n3_pct: float  # % with n = 3
    nge4_pct: float  # % with n >= 4

    # Raw samples (meters) for MC aggregation - optional
    sigma2d_samples_m: Optional[np.ndarray] = None


# ---------- Geometry helpers ----------


def _east_north_up(
    lat_deg: float, lon_deg_e: float
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """ENU basis at site. Mars-centered inertial to local topocentric."""
    lat = np.deg2rad(lat_deg)
    lon = np.deg2rad(lon_deg_e % 360.0)
    up = np.array(
        [np.cos(lat) * np.cos(lon), np.cos(lat) * np.sin(lon), np.sin(lat)], dtype=float
    )
    north = np.array(
        [-np.sin(lat) * np.cos(lon), -np.sin(lat) * np.sin(lon), np.cos(lat)],
        dtype=float,
    )
    east = np.cross(north, up)
    east /= np.linalg.norm(east)
    return east, north, up


def _e_hat_to_enu(
    e_hat: np.ndarray, E: np.ndarray, N: np.ndarray, U: np.ndarray
) -> np.ndarray:
    """Transform inertial LOS unit vector to ENU components."""
    return np.array([np.dot(e_hat, E), np.dot(e_hat, N), np.dot(e_hat, U)], dtype=float)


# ---------- Covariance estimation ----------


def _build_H_R_moon(
    eh_enu: List[np.ndarray], sigma_range_m: float
) -> Tuple[np.ndarray, np.ndarray]:
    """
    Build H (geometry) and R (measurement covariance) for Mars PNT.

    Mars atmosphere is ~0.6% Earth density with negligible tropospheric delay
    (~1.4 cm zenith vs ~2.3 m on Earth). No elevation weighting needed.

    Assumes CSAC: state is [E,N,U], no clock bias. Each H row is LOS unit vector.
    """
    if not eh_enu:
        return np.zeros((0, 3)), np.zeros((0, 0))

    H = np.vstack(eh_enu)  # (m x 3)
    R = np.diag([sigma_range_m**2] * len(eh_enu))  # Constant sigma across all sats
    return H, R


def _covariance_ENU(
    eh_enu: List[np.ndarray],
    sigma_range_m: float,
    sigma_U_prior_m: float,
) -> Tuple[float, float, int]:
    """
    Constrained LS position estimation with DEM vertical prior.

    Augments information matrix J = H^T R^{-1} H with vertical constraint
    from DEM: diag([0, 0, 1/sigma_U^2]).

    Requires at least 2 satellites for horizontal fix. With 1 satellite + DEM,
    only vertical is constrained; horizontal position lies on a circle where
    the range sphere intersects the surface.

    Returns:
        (sigma2d_m, sigma3d_m, n_sats)
    """
    m = len(eh_enu)
    if m == 0:
        return 1e6, 1e6, 0

    if m < 2:
        # Insufficient geometry: 1 satellite + DEM constrains vertical only.
        # Horizontal position is underdetermined (infinite uncertainty).
        return 1e6, 1e6, m

    H, R = _build_H_R_moon(eh_enu, sigma_range_m)

    try:
        Rinv = np.linalg.inv(R)
    except np.linalg.LinAlgError:
        Rinv = np.linalg.pinv(R)

    J = H.T @ Rinv @ H

    # Add DEM vertical prior
    Pprior = np.diag([0.0, 0.0, 1.0 / (sigma_U_prior_m**2)])
    Jp = J + Pprior

    # Invert to get position covariance
    try:
        C = np.linalg.inv(Jp)
    except np.linalg.LinAlgError:
        C = np.linalg.pinv(Jp)

    sE, sN, sU = np.sqrt(np.maximum(np.diag(C), 0.0))
    sigma2d = float(np.hypot(sE, sN))
    sigma3d = float(np.linalg.norm([sE, sN, sU]))

    return sigma2d, sigma3d, m


# ---------- Core computation ----------


def _compute_pnt_timeseries(
    vis: List[List[List[Dict[str, Any]]]],
    include_mask: List[bool],
    sigma_range_by_sat: Dict[int, float],
    sigma_U_by_sat: Dict[int, float],
    sat_index_by_id: Dict[str, int],
    E: np.ndarray,
    N: np.ndarray,
    U: np.ndarray,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """
    Compute per-user, per-timestep PNT accuracy.

    Args:
        vis: vis[u][t] = list of visible satellite dicts for user u at timestep t
        include_mask: which satellites have PNT payload
        sigma_range_by_sat: ranging accuracy per satellite index
        sigma_U_by_sat: DEM vertical prior per satellite index
        sat_index_by_id: map sat_id -> satellite index
        E, N, U: ENU basis vectors

    Returns:
        sigma2d[u, t]: horizontal position uncertainty (U x T)
        sigma3d[u, t]: 3D position uncertainty (U x T)
        n_sats[u, t]: number of PNT satellites visible (U x T)
    """
    n_users = len(vis)
    n_timesteps = len(vis[0]) if n_users > 0 else 0

    sigma2d = np.zeros((n_users, n_timesteps), dtype=float)
    sigma3d = np.zeros((n_users, n_timesteps), dtype=float)
    n_sats = np.zeros((n_users, n_timesteps), dtype=int)

    for u in range(n_users):
        for t in range(n_timesteps):
            candidates = vis[u][t]

            # Build geometry for PNT satellites visible to this user
            eh_enu: List[np.ndarray] = []
            # Worst case (max) over visible PNT sats; with < 2 sats, _covariance_ENU
            # returns the no-fix value before these are used.
            sigma_range_m = 0.0
            sigma_U_m = 0.0

            for d in candidates:
                sat_id = d.get("sat_id")
                si = sat_index_by_id.get(sat_id, -1)
                if si < 0 or not include_mask[si]:
                    continue

                ehat = np.asarray(d["e_hat"], dtype=float)
                eh_enu.append(_e_hat_to_enu(ehat, E, N, U))

                # Use worst-case (max) sigma across visible sats (conservative)
                sr = sigma_range_by_sat[si]
                su = sigma_U_by_sat[si]
                sigma_range_m = max(sigma_range_m, sr)
                sigma_U_m = max(sigma_U_m, su)

            s2d, s3d, n = _covariance_ENU(eh_enu, sigma_range_m, sigma_U_m)
            sigma2d[u, t] = s2d
            sigma3d[u, t] = s3d
            n_sats[u, t] = n

    return sigma2d, sigma3d, n_sats


def run_pnt_for_constellation(
    constel: Constellation,
    raw_cfg: Dict[str, Any],
    cov_cfg: CoverageConfig,
    threshold_m: float,
    n_workers: str = "auto",
) -> PntMetrics:
    """
    Compute PNT accuracy metrics for one constellation.

    Args:
        constel: Constellation object
        raw_cfg: Raw YAML config dict (with spacecraft definitions for failure handling)
        cov_cfg: Coverage configuration
        threshold_m: Horizontal accuracy threshold in meters (compared to sigma_2D)
        n_workers: Parallelism for coverage computation

    Returns:
        PntMetrics dataclass with accuracy statistics
    """
    sats_raw = constel.to_satellite_dicts()
    constel_id = constel.identifier

    # Build spacecraft lookup from raw_cfg
    spacecraft_by_id = {}
    for sc in raw_cfg.get("spacecraft", []):
        spacecraft_by_id[sc["id"]] = sc

    # Per-satellite overrides from Monte Carlo failures
    sat_overrides = raw_cfg.get("satellite_overrides", {})

    # Update sat metadata with current spacecraft config, applying overrides
    for sat in sats_raw:
        sat_name = str(sat.get("name", ""))
        sc_id = sat.get("spacecraft_id") or sat.get("meta", {}).get("spacecraft_id")

        # Get base value from spacecraft template
        base_pnt = "none"
        if sc_id and sc_id in spacecraft_by_id:
            sc = spacecraft_by_id[sc_id]
            base_pnt = sc.get("pnt_payload", "none")

        # Apply per-satellite override if present
        override = sat_overrides.get(sat_name, {})
        pnt_payload = override.get("pnt_payload", base_pnt)

        if "meta" not in sat:
            sat["meta"] = {}
        sat["meta"]["pnt_payload"] = pnt_payload

    sats = resolve_for_pnt(sats_raw, allow_none=True, strict=True)

    # Extract sigma params per sat; exclude sats without PNT
    sigma_range_by_sat: Dict[int, float] = {}
    sigma_U_by_sat: Dict[int, float] = {}
    include_mask: List[bool] = []

    for idx, s in enumerate(sats):
        payload = s["resolved"]["pnt_payload"]
        if payload in (None, [], "none"):
            include_mask.append(False)
            continue

        # Extract from PntParams dataclass
        sigma_range_by_sat[idx] = float(payload.sigma_range_m)
        sigma_U_by_sat[idx] = float(payload.sigma_U_m)
        include_mask.append(True)

    # Visibility with geometry vectors
    vis, times, meta = simulate_visible_ephemerides_roi(
        sats,
        cov_cfg,
        n_workers=n_workers,
        store_vectors=True,
        return_times=True,
    )

    if times is None:
        raise RuntimeError("simulate_visible_ephemerides_roi must return times")

    # Build sat_id -> global index mapping
    sat_index_by_id = {m["sat_id"]: i for i, m in enumerate(meta.get("sat_meta", []))}

    # Fixed ENU frame at central site (use site center for all users - small ROI approximation)
    E, N, U = _east_north_up(cov_cfg.site_lat_deg, cov_cfg.site_lon_deg_e)

    # Compute per-user, per-timestep PNT accuracy
    sigma2d, sigma3d, n_sats = _compute_pnt_timeseries(
        vis=vis,
        include_mask=include_mask,
        sigma_range_by_sat=sigma_range_by_sat,
        sigma_U_by_sat=sigma_U_by_sat,
        sat_index_by_id=sat_index_by_id,
        E=E,
        N=N,
        U=U,
    )

    n_users, n_timesteps = sigma2d.shape
    total_samples = n_users * n_timesteps

    if total_samples == 0:
        return PntMetrics(
            constellation_id=constel_id,
            users=n_users,
            timesteps=n_timesteps,
            threshold_m=threshold_m,
            pct_time_meet_threshold=0.0,
            sigma2d_p5_m=float("nan"),
            sigma2d_p50_m=float("nan"),
            sigma2d_p95_m=float("nan"),
            sigma3d_p5_m=float("nan"),
            sigma3d_p50_m=float("nan"),
            sigma3d_p95_m=float("nan"),
            n0_pct=100.0,
            n1_pct=0.0,
            n2_pct=0.0,
            n3_pct=0.0,
            nge4_pct=0.0,
            sigma2d_samples_m=np.array([], dtype=float),
        )

    # Flatten for statistics
    sig2d_flat = sigma2d.flatten()
    sig3d_flat = sigma3d.flatten()
    n_flat = n_sats.flatten()

    # Threshold metric (sigmaÃƒÂ¢Ã¢â‚¬Å¡Ã¢â‚¬Å¡D <= threshold)
    pct_meet = 100.0 * float(np.sum(sig2d_flat <= threshold_m)) / total_samples

    # Position accuracy percentiles
    sigma2d_p5 = float(np.percentile(sig2d_flat, 5))
    sigma2d_p50 = float(np.percentile(sig2d_flat, 50))
    sigma2d_p95 = float(np.percentile(sig2d_flat, 95))

    sigma3d_p5 = float(np.percentile(sig3d_flat, 5))
    sigma3d_p50 = float(np.percentile(sig3d_flat, 50))
    sigma3d_p95 = float(np.percentile(sig3d_flat, 95))

    # Satellite visibility distribution
    n0_pct = 100.0 * float(np.sum(n_flat == 0)) / total_samples
    n1_pct = 100.0 * float(np.sum(n_flat == 1)) / total_samples
    n2_pct = 100.0 * float(np.sum(n_flat == 2)) / total_samples
    n3_pct = 100.0 * float(np.sum(n_flat == 3)) / total_samples
    nge4_pct = 100.0 * float(np.sum(n_flat >= 4)) / total_samples

    return PntMetrics(
        constellation_id=constel_id,
        users=n_users,
        timesteps=n_timesteps,
        threshold_m=threshold_m,
        pct_time_meet_threshold=pct_meet,
        sigma2d_p5_m=sigma2d_p5,
        sigma2d_p50_m=sigma2d_p50,
        sigma2d_p95_m=sigma2d_p95,
        sigma3d_p5_m=sigma3d_p5,
        sigma3d_p50_m=sigma3d_p50,
        sigma3d_p95_m=sigma3d_p95,
        n0_pct=n0_pct,
        n1_pct=n1_pct,
        n2_pct=n2_pct,
        n3_pct=n3_pct,
        nge4_pct=nge4_pct,
        sigma2d_samples_m=sig2d_flat.copy(),
    )


# ---------- CSV output ----------


def _save_metrics_csv(out_path: Path, rows: List[PntMetrics], config_name: str) -> None:
    """Write metrics CSV with timestamp in filename."""
    if not rows:
        return

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    timestamped_path = (
        out_path.parent / f"{out_path.stem}_{config_name}_{timestamp}{out_path.suffix}"
    )

    fieldnames = [
        "constellation_id",
        "users",
        "timesteps",
        "threshold_m",
        "pct_time_meet_threshold",
        "sigma2d_p5_m",
        "sigma2d_p50_m",
        "sigma2d_p95_m",
        "sigma3d_p5_m",
        "sigma3d_p50_m",
        "sigma3d_p95_m",
        "n0_pct",
        "n1_pct",
        "n2_pct",
        "n3_pct",
        "nge4_pct",
    ]

    with open(timestamped_path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        for r in rows:
            w.writerow(
                {
                    "constellation_id": r.constellation_id,
                    "users": r.users,
                    "timesteps": r.timesteps,
                    "threshold_m": r.threshold_m,
                    "pct_time_meet_threshold": f"{r.pct_time_meet_threshold:.2f}",
                    "sigma2d_p5_m": f"{r.sigma2d_p5_m:.2f}",
                    "sigma2d_p50_m": f"{r.sigma2d_p50_m:.2f}",
                    "sigma2d_p95_m": f"{r.sigma2d_p95_m:.2f}",
                    "sigma3d_p5_m": f"{r.sigma3d_p5_m:.2f}",
                    "sigma3d_p50_m": f"{r.sigma3d_p50_m:.2f}",
                    "sigma3d_p95_m": f"{r.sigma3d_p95_m:.2f}",
                    "n0_pct": f"{r.n0_pct:.2f}",
                    "n1_pct": f"{r.n1_pct:.2f}",
                    "n2_pct": f"{r.n2_pct:.2f}",
                    "n3_pct": f"{r.n3_pct:.2f}",
                    "nge4_pct": f"{r.nge4_pct:.2f}",
                }
            )

    print(f"[pnt] Wrote metrics CSV: {timestamped_path}")


# ---------- CLI ----------


def _parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="Compute PNT accuracy metrics via static constrained LS (ENU) for Mars."
    )
    p.add_argument("config_file", type=str, help="Path to YAML constellation config")
    p.add_argument(
        "--n-workers",
        type=str,
        default="auto",
        help="Parallelism: 0, 1, 2, ..., -1 or 'auto'",
    )
    p.add_argument(
        "--save-csv",
        action="store_true",
        help="Write pnt_metrics CSV to results/pnt_runs/",
    )
    return p.parse_args()


def main() -> None:
    args = _parse_args()
    cfg_path = Path(args.config_file)

    if not cfg_path.exists():
        raise FileNotFoundError(f"Config file not found: {cfg_path}")

    # Load config
    with cfg_path.open("r") as f:
        raw_cfg = yaml.safe_load(f) or {}

    sim_settings = raw_cfg.get("sim_settings", {})
    threshold_m = float(sim_settings.get("positional_accuracy_threshold_m", 10.0))

    cov_cfg = CoverageConfig.from_yaml(str(cfg_path))

    # Load constellation(s)
    obj = load_from_yaml_auto(str(cfg_path))
    constellations = obj if isinstance(obj, list) else [obj]

    print(f"[pnt] Evaluating {len(constellations)} constellation(s)")
    print(f"[pnt] Horizontal accuracy threshold: {threshold_m:.1f} m")

    rows: List[PntMetrics] = []

    for constel in constellations:
        metrics = run_pnt_for_constellation(
            constel=constel,
            raw_cfg=raw_cfg,
            cov_cfg=cov_cfg,
            threshold_m=threshold_m,
            n_workers=args.n_workers,
        )

        print(f"\n=== PNT accuracy for {metrics.constellation_id} ===")
        print(f"Users: {metrics.users}   Timesteps: {metrics.timesteps}")
        print(
            f"sigma_2D  P5/P50/P95: {metrics.sigma2d_p5_m:.2f} / {metrics.sigma2d_p50_m:.2f} / {metrics.sigma2d_p95_m:.2f} m"
        )
        print(
            f"sigma_3D  P5/P50/P95: {metrics.sigma3d_p5_m:.2f} / {metrics.sigma3d_p50_m:.2f} / {metrics.sigma3d_p95_m:.2f} m"
        )
        print(
            f"% time sigma_2D <= {threshold_m:.1f} m: {metrics.pct_time_meet_threshold:.1f}%"
        )
        print(
            f"Visibility: n=0: {metrics.n0_pct:.1f}%  n=1: {metrics.n1_pct:.1f}%  n=2: {metrics.n2_pct:.1f}%  n=3: {metrics.n3_pct:.1f}%  n>=4: {metrics.nge4_pct:.1f}%"
        )

        rows.append(metrics)

    if args.save_csv:
        results_dir = Path("results/pnt_runs")
        results_dir.mkdir(parents=True, exist_ok=True)
        out = results_dir / "pnt_metrics.csv"
        _save_metrics_csv(out, rows, cfg_path.stem)


if __name__ == "__main__":
    main()
