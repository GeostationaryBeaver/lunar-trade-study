"""
prox_performance.py -Â Proximity throughput using ROI ephemerides
----------------------------------------------------------------
- Uses each satelliteÃ¢â€šÂ¬Ã¢â€žÂ¢s proximity instrument strictly from config:
    sat["proximity_comms"] or sat["meta"]["proximity_comms"]
    (and if needed, from the spacecraft catalog via spacecraft_id).
- No silent defaults. If an instrument canÃ¢â€šÂ¬Ã¢â€žÂ¢t be resolved, it raises.
- Special case: if proximity_comms is 'none' (or null/nil), that satellite
  contributes 0 throughput (explicit zero capability).
- Prints using Constellation.identifier and writes ONE CSV (if --save-csv).

Usage
  python prox_performance.py <config.yaml> --threshold-mbps 10 --n-workers auto --save-csv
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional
import argparse
import csv

import numpy as np

from constellation import Constellation, load_from_yaml_auto, resolve_for_proximity
from roi_coverage import CoverageConfig, simulate_visible_ephemerides_roi
from presets import LinkParams
from throughput import estimate_data_rate


# -------------------------------
# CLI
# -------------------------------


def _parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="Compute best-link proximity throughput per ROI user point using config-defined instruments."
    )
    p.add_argument("config_file", type=str, help="Path to YAML constellation config")
    p.add_argument(
        "--n-workers",
        type=str,
        default="auto",
        help="Parallelism: 0, 1, 2, ..., -1 (all cores) or 'auto'",
    )
    p.add_argument(
        "--threshold-mbps",
        type=float,
        default=10.0,
        help="Threshold in Mbps for success metric (default 10 Mbps)",
    )
    p.add_argument(
        "--save-csv",
        action="store_true",
        help="Write one CSV with one row per constellation of summary metrics",
    )
    return p.parse_args()


# -------------------------------
# Helpers
# -------------------------------


def _best_throughput_timeseries(
    vis: List[List[List[Dict[str, Any]]]],
    sat_params: Dict[str, List[LinkParams]],
    prox_losses_db: float = 0.0,
) -> np.ndarray:
    """
    vis[u][t] = list of visible link dicts with fields:
      - 'sat_id' : name/id matching the satellite dicts
      - 'rho_km' : slant range [km]

    Returns best[u, t] in bps as float64 numpy array (U x T).
    """
    U = len(vis)
    T = len(vis[0]) if U > 0 else 0
    best = np.zeros((U, T), dtype=float)

    for u in range(U):
        for t in range(T):
            candidates = vis[u][t]
            if not candidates:
                best[u, t] = 0.0
                continue
            max_rate = 0.0
            for link in candidates:
                sat_id = link.get("sat_id")
                if sat_id is None:
                    raise KeyError("Visibility entry missing 'sat_id'.")
                if sat_id not in sat_params:
                    raise KeyError(
                        f"No LinkParams resolved for visible satellite id '{sat_id}'."
                    )
                plist = sat_params.get(sat_id, [])
                if not plist:
                    continue
                d_m = float(link["rho_km"]) * 1000.0
                r = 0.0
                for p in plist:
                    res = estimate_data_rate(
                        distance_m=d_m, p=p, additional_losses_db=prox_losses_db
                    )
                    r = max(r, float(res["data_rate_bps"]))
                if r > max_rate:
                    max_rate = r
            best[u, t] = max_rate
    return best


def _pct_ge_threshold(best_bps: np.ndarray, thr_bps: float) -> np.ndarray:
    U, T = best_bps.shape
    if T == 0:
        return np.zeros(U)
    ge = (best_bps >= thr_bps).sum(axis=1)
    return 100.0 * ge / T


def _summarize_and_collect(
    constellation: "Constellation",
    user_points: List[tuple],
    best_bps: np.ndarray,
    thr_mbps: float,
) -> Dict[str, Any]:
    U, T = best_bps.shape
    thr_bps = thr_mbps * 1e6
    pct = _pct_ge_threshold(best_bps, thr_bps)

    constel_id = constellation.identifier
    print(f"\n=== Proximity throughput for {constel_id} ===")
    print(f"Users: {U}   Timesteps: {T}   Threshold: {thr_mbps:.1f} Mbps")

    for u in range(U):
        mean_mbps = best_bps[u].mean() / 1e6 if T else 0.0
        p50_mbps = float(np.percentile(best_bps[u], 50)) / 1e6 if T else 0.0
        p95_mbps = float(np.percentile(best_bps[u], 95)) / 1e6 if T else 0.0
        print(
            f"  User {u} at {user_points[u]}:  %>={thr_mbps:.0f} = {pct[u]:6.2f}%  "
            f"mean={mean_mbps:7.2f}  p50={p50_mbps:7.2f}  p95={p95_mbps:7.2f} Mbps"
        )

    overall_mean_mbps = best_bps.mean() / 1e6 if best_bps.size else 0.0
    overall_p50_mbps = (
        float(np.percentile(best_bps, 50)) / 1e6 if best_bps.size else 0.0
    )
    overall_p95_mbps = (
        float(np.percentile(best_bps, 95)) / 1e6 if best_bps.size else 0.0
    )
    mean_pct = float(pct.mean()) if pct.size else 0.0
    min_pct = float(pct.min()) if pct.size else 0.0
    p95_pct = float(np.percentile(pct, 95)) if pct.size else 0.0

    print(
        f"  Overall: mean %>={thr_mbps:.0f} = {mean_pct:.2f}%  "
        f"min = {min_pct:.2f}%  p95 = {p95_pct:.2f}%"
    )

    # Extract shell information with 1-based numbering
    shell_info = {}
    for i, shell in enumerate(constellation.shells):
        shell_num = i + 1  # Convert to 1-based numbering
        shell_prefix = f"shell_{shell_num}_" if len(constellation.shells) > 1 else ""

        # Get proximity_comms for this shell
        proximity_comms = "unspecified"
        if shell.spacecraft_id:
            # Look up proximity_comms from spacecraft catalog
            for sc in constellation.spacecraft_catalog or []:
                if sc.id == shell.spacecraft_id and "proximity_comms" in sc.meta:
                    proximity_comms = sc.meta["proximity_comms"]
                    break
        elif shell.meta and "proximity_comms" in shell.meta:
            proximity_comms = shell.meta["proximity_comms"]

        shell_info.update(
            {
                f"{shell_prefix}name": shell.name,
                f"{shell_prefix}proximity_comms": proximity_comms,
                f"{shell_prefix}altitude_km": shell.altitude_km,
                f"{shell_prefix}eccentricity": shell.eccentricity,
                f"{shell_prefix}inclination_deg": shell.inclination_deg,
                f"{shell_prefix}planes": shell.planes,
                f"{shell_prefix}sats_per_plane": shell.sats_per_plane,
                f"{shell_prefix}raan_deg": shell.raan_deg,
                f"{shell_prefix}F": shell.F,
                f"{shell_prefix}spacecraft_id": shell.spacecraft_id or "unspecified",
            }
        )

    return {
        "constellation_id": constel_id,
        "num_shells": len(constellation.shells),
        **shell_info,
        "users": U,
        "timesteps": T,
        "threshold_mbps": thr_mbps,
        "pct_>=threshold": mean_pct,
        "min_user_pct": min_pct,
        "max_user_pct": p95_pct,
        "throughput_mbps_mean": overall_mean_mbps,
        "throughput_mbps_p50": overall_p50_mbps,
        "throughput_mbps_p95": overall_p95_mbps,
    }


def _save_metrics_csv(
    out_path: Path, rows: List[Dict[str, Any]], config_name: str
) -> None:
    if not rows:
        return

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    timestamped_path = (
        out_path.parent / f"{out_path.stem}_{config_name}_{timestamp}{out_path.suffix}"
    )

    # Dynamically determine columns based on the data
    all_keys = set()
    for row in rows:
        all_keys.update(row.keys())

    # Define column order - put metrics first, then shell data
    priority_cols = [
        "timestamp",
        "constellation_id",
        "users",
        "timesteps",
        "threshold_mbps",
        "pct_>=threshold",
        "min_user_pct",
        "max_user_pct",
        "throughput_mbps_mean",
        "throughput_mbps_p50",
        "throughput_mbps_p95",
        "num_shells",
    ]

    # Add shell-specific columns in the requested order
    shell_cols = []
    # First, collect all shell numbers present
    shell_numbers = set()
    for k in all_keys:
        if k.startswith("shell_") and "_" in k:
            parts = k.split("_")
            if len(parts) >= 2 and parts[1].isdigit():
                shell_numbers.add(int(parts[1]))

    # Sort shell numbers and add columns in the requested order for each shell
    for shell_num in sorted(shell_numbers):
        shell_prefix = f"shell_{shell_num}_"
        # Add columns in the requested order: name, proximity_comms, altitude, eccentricity, inclination
        for suffix in [
            "name",
            "proximity_comms",
            "altitude_km",
            "eccentricity",
            "inclination_deg",
        ]:
            col_name = f"{shell_prefix}{suffix}"
            if col_name in all_keys:
                shell_cols.append(col_name)

        # Add remaining shell columns
        for suffix in ["planes", "sats_per_plane", "raan_deg", "F", "spacecraft_id"]:
            col_name = f"{shell_prefix}{suffix}"
            if col_name in all_keys:
                shell_cols.append(col_name)

    # Combine all columns, removing duplicates while preserving order
    cols = []
    for col_list in [priority_cols, shell_cols]:
        for col in col_list:
            if col in all_keys and col not in cols:
                cols.append(col)

    timestamp_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    for row in rows:
        row["timestamp"] = timestamp_str

    with timestamped_path.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "") for k in cols})
    print(f"[info] Wrote metrics CSV: {timestamped_path}")


# -------------------------------
# Main
# -------------------------------


def main() -> None:
    args = _parse_args()
    cfg_path = Path(args.config_file)

    # Extract configuration name from filename
    config_name = cfg_path.stem  # Get filename without extension
    if not cfg_path.exists():
        raise SystemExit(f"Config file '{cfg_path}' does not exist")

    # Load YAML to extract prox_losses
    import yaml

    with cfg_path.open("r") as f:
        raw_cfg = yaml.safe_load(f) or {}

    # Get prox_losses from sim_settings (sum list of dB values)
    sim_settings = raw_cfg.get("sim_settings", {})
    prox_losses_list = sim_settings.get("prox_losses", []) or []
    prox_losses_db = sum(float(x) for x in prox_losses_list)

    # Strict sim settings
    cov_cfg = CoverageConfig.from_yaml(str(cfg_path))

    # Load constellation(s)
    obj = load_from_yaml_auto(str(cfg_path))
    constellations = obj if isinstance(obj, list) else [obj]

    print(f"[prox] Evaluating {len(constellations)} constellation(s)Â¦")
    if prox_losses_db > 0:
        print(f"[prox] Applying {prox_losses_db:.2f} dB additional losses from config")

    rows: List[Dict[str, Any]] = []

    for constel in constellations:
        sats = constel.to_satellite_dicts()

        # Resolve hardware via shared resolver (with 'none' allowed)
        resolved = resolve_for_proximity(sats, allow_none=True, strict=True)
        sat_params: Dict[str, List[LinkParams]] = {}
        for s in resolved:
            sat_id = str(s.get("name", s.get("sat_id", "")))
            links = s.get("resolved", {}).get("proximity_comms", []) or []
            links = [lp for lp in links if hasattr(lp, "wavelength_m")]
            sat_params[sat_id] = links

        # Visibility & geometry for ROI users
        vis, _times, meta = simulate_visible_ephemerides_roi(
            sats,
            cov_cfg,
            n_workers=args.n_workers,
            store_vectors=False,
            return_times=False,
        )

        user_points = meta.get("user_points") if isinstance(meta, dict) else None
        if not user_points:
            raise RuntimeError("coverage meta is missing 'user_points'.")
        # best-link throughput per (user, timestep) with additional losses
        best_bps = _best_throughput_timeseries(vis, sat_params, prox_losses_db)

        # report + collect metrics - pass constellation object instead of just ID
        rows.append(
            _summarize_and_collect(constel, user_points, best_bps, args.threshold_mbps)
        )

    # One CSV for all constellations
    if args.save_csv:
        # Save to results/prox_runs directory
        results_dir = Path("results/prox_runs")
        results_dir.mkdir(parents=True, exist_ok=True)
        out = results_dir / "prox_metrics.csv"
        _save_metrics_csv(out, rows, config_name)


if __name__ == "__main__":
    main()
