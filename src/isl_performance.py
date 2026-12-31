# isl_performance.py
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Iterator, List, Optional, Tuple, Union
import logging, math, os, json
from datetime import datetime, timezone

import numpy as np

# === Strict imports (no numeric literals) ===
from constants import MOON_RADIUS_KM, LUNAR_DAY_SECONDS, C
from ephemeris import get_states, satellite_ids
from roi_coverage import CoverageConfig

logger = logging.getLogger(__name__)
if not logger.handlers:
    logging.basicConfig(level=logging.INFO)

# -------------------------
# Time grid (shared semantics with coverage)
# -------------------------
def _time_grid(cfg: CoverageConfig) -> np.ndarray:
    total_seconds = float(cfg.duration_lunar_days) * float(LUNAR_DAY_SECONDS)
    n_steps = int(math.ceil(total_seconds / float(cfg.step_s)))
    return np.arange(0.0, n_steps * float(cfg.step_s), float(cfg.step_s), dtype=float)


# -------------------------
# Geometry
# -------------------------
def _segment_clear_of_moon(p_km: np.ndarray, q_km: np.ndarray, R_km: float) -> bool:
    """True iff the line segment p→q does NOT intersect the Moon-centered sphere of radius R_km."""
    s = q_km - p_km
    s2 = float(np.dot(s, s))
    if s2 == 0.0:
        return False  # handled by epsilon guard upstream
    t_star = -float(np.dot(p_km, s)) / s2
    t_star = 0.0 if t_star < 0.0 else (1.0 if t_star > 1.0 else t_star)
    c = p_km + t_star * s
    return float(np.dot(c, c)) > (R_km * R_km)


def _pairwise_visibility_one_step(
    R_km_t: np.ndarray, R_moon_km: float, eps_km: float
) -> Tuple[np.ndarray, np.ndarray]:
    """Per-timestep LOS & range; symmetric, self-links false."""
    S = R_km_t.shape[0]
    feasible = np.zeros((S, S), dtype=bool)
    rng = np.zeros((S, S), dtype=float)

    for i in range(S - 1):
        pi = R_km_t[i]
        for j in range(i + 1, S):
            pj = R_km_t[j]
            d = pj - pi
            dist = float(np.linalg.norm(d))
            if dist < eps_km:
                logger.warning(
                    "Near-coincident satellites: i=%d j=%d range=%.6f km; skipping",
                    i,
                    j,
                    dist,
                )
                ok = False
            else:
                ok = _segment_clear_of_moon(pi, pj, R_moon_km)
            feasible[i, j] = feasible[j, i] = ok
            rng[i, j] = rng[j, i] = dist

    np.fill_diagonal(feasible, False)
    return feasible, rng


# -------------------------
# Public API
# -------------------------
@dataclass(frozen=True)
class SatSatVisibilityOpts:
    """Options for return payloads."""

    return_range: bool = True
    return_tau: bool = True
    materialize: bool = False  # default: generator


def compute_sat_sat_visibility(
    sat_dicts: List[Dict[str, any]],
    cfg: CoverageConfig,
    *,
    opts: Optional[SatSatVisibilityOpts] = None,
    epsilon_m: float = 1.0,
) -> Union[
    Tuple[
        Iterator[Tuple[float, np.ndarray, Optional[np.ndarray], Optional[np.ndarray]]],
        Dict[str, any],
    ],
    Tuple[
        Tuple[np.ndarray, Optional[np.ndarray], Optional[np.ndarray]],
        np.ndarray,
        Dict[str, any],
    ],
]:
    """
    Sat↔sat LOS feasibility over time using a spherical lunar occluder.

    Generator mode (default, opts.materialize=False):
      Returns (iterator, meta). Iterator yields:
        (t_rel_s, feasible[S,S] bool, range_km[S,S] or None, tau_s[S,S] or None)

    Materialize mode (opts.materialize=True):
      Returns ((feasible[T,S,S], range_km[T,S,S] or None, tau_s[T,S,S] or None), t_grid[T], meta)

    Conventions:
      - symmetric feasible matrix, self-links False
      - pure LOS + spherical occlusion only; no pointing/max-range
      - time axis is seconds since meta["epoch_iso"] (relative)
    """
    if opts is None:
        opts = SatSatVisibilityOpts()

    t_grid = _time_grid(cfg)
    T = t_grid.shape[0]
    epoch_iso = datetime.now(timezone.utc).isoformat()

    sat_ids = satellite_ids(sat_dicts)
    r_km, _ = get_states(sat_dicts, t_grid, epoch_et=0.0)  # (T,S,3)
    S = r_km.shape[1]
    eps_km = float(epsilon_m) * 1e-3

    meta: Dict[str, any] = {
        "epoch_iso": epoch_iso,
        "timestep_s": float(cfg.step_s),
        "duration_lunar_days": float(cfg.duration_lunar_days),
        "sat_ids": sat_ids,
        "moon_radius_km": float(MOON_RADIUS_KM),
        "units": {"distance": "km", "time": "s", "angle": "deg", "rate": "bps"},
        "shape": {"T": int(T), "S": int(S)},
        "generator": not opts.materialize,
        "notes": f"Pure LOS with spherical occluder; symmetric; self-links false; epsilon={epsilon_m} m (log & skip).",
    }

    if not opts.materialize:

        def _iter() -> Iterator[
            Tuple[float, np.ndarray, Optional[np.ndarray], Optional[np.ndarray]]
        ]:
            for ti in range(T):
                R_t = r_km[ti]
                feasible, rng = _pairwise_visibility_one_step(
                    R_t, float(MOON_RADIUS_KM), eps_km
                )
                tau = (
                    (rng * 1e3) / float(C) if opts.return_tau else None
                )
                rng_out = rng if opts.return_range else None
                yield float(t_grid[ti]), feasible, rng_out, tau

        return _iter(), meta

    # materialize
    feas_all = np.zeros((T, S, S), dtype=bool)
    rng_all = np.zeros((T, S, S), dtype=float) if opts.return_range else None
    tau_all = np.zeros((T, S, S), dtype=float) if opts.return_tau else None

    for ti in range(T):
        R_t = r_km[ti]
        feasible, rng = _pairwise_visibility_one_step(
            R_t, float(MOON_RADIUS_KM), eps_km
        )
        feas_all[ti, :, :] = feasible
        if rng_all is not None:
            rng_all[ti, :, :] = rng
        if tau_all is not None:
            tau_all[ti, :, :] = (rng * 1e3) / float(C)

    return (feas_all, rng_all, tau_all), t_grid, meta


# -------------------------
# NPZ export (for power.py and network.py)
# -------------------------
def export_isl_primitives(
    sat_dicts: List[Dict[str, any]],
    cfg: CoverageConfig,
    out_npz_path: str,
    *,
    include_feasible: bool = True,
    include_range: bool = True,
    include_tau: bool = True,
    epsilon_m: float = 1.0,
    extra_meta: Optional[Dict[str, any]] = None,
) -> Dict[str, any]:
    """
    Writes NPZ with:
      - t_grid[T]
      - feasible[T,S,S] (optional)
      - degree[T,S]
      - range_km[T,S,S] (optional)
      - tau_s[T,S,S] (optional)
      - meta_json (string) and sidecar '<path>.meta.json'
    """
    opts = SatSatVisibilityOpts(
        return_range=include_range, return_tau=include_tau, materialize=True
    )
    (feas_all, rng_all, tau_all), t_grid, meta = compute_sat_sat_visibility(
        sat_dicts, cfg, opts=opts, epsilon_m=epsilon_m
    )

    meta.update(extra_meta or {})
    degree = feas_all.sum(axis=2, dtype=np.int32)

    payload = {"t_grid": t_grid.astype(np.float64), "degree": degree.astype(np.int32)}
    if include_feasible:
        payload["feasible"] = feas_all
    if include_range and rng_all is not None:
        payload["range_km"] = rng_all.astype(np.float32)
    if include_tau and tau_all is not None:
        payload["tau_s"] = tau_all.astype(np.float64)

    meta_json = json.dumps(meta, indent=2, sort_keys=True)
    payload["meta_json"] = np.array(meta_json)

    os.makedirs(os.path.dirname(out_npz_path) or ".", exist_ok=True)
    # Write then rename, so an interrupted run never leaves a partial file behind
    tmp_path = f"{out_npz_path}.{os.getpid()}.tmp.npz"
    try:
        np.savez_compressed(tmp_path, **payload)
        os.replace(tmp_path, out_npz_path)
    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)

    with open(out_npz_path + ".meta.json", "w", encoding="utf-8") as f:
        f.write(meta_json)

    logger.info(
        "ISL primitives saved: %s (keys=%s) | T=%d S=%d",
        out_npz_path,
        list(payload.keys()),
        meta["shape"]["T"],
        meta["shape"]["S"],
    )
    return meta