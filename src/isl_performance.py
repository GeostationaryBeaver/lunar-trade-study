# isl_performance.py
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Iterable, Iterator, List, Optional, Tuple, Union
import logging, math, os, json, hashlib, tempfile
from multiprocessing import cpu_count
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import datetime, timezone

import numpy as np

# === Strict imports (no numeric literals) ===
from constants import MOON_RADIUS_KM, LUNAR_DAY_SECONDS, C
from orbit_utils import create_orbit
from roi_coverage import CoverageConfig

logger = logging.getLogger(__name__)
if not logger.handlers:
    logging.basicConfig(level=logging.INFO)

# -------------------------
# Small ephemeris cache (by orbital signature and time grid)
# -------------------------
_CACHE_DIR = os.path.join(tempfile.gettempdir(), "moon_2body_isl_ephem_cache_v2")
os.makedirs(_CACHE_DIR, exist_ok=True)


def _sat_signature(s: Dict[str, any]) -> tuple:
    """Only fields that affect propagation."""
    return (
        round(float(s["altitude_km"]), 9),
        round(float(s.get("eccentricity", 0.0)), 9),
        round(float(s["inclination_deg"]), 9),
        round(float(s.get("raan_deg", 0.0)), 9),
        round(float(s.get("arg_perigee_deg", 0.0)), 9),
        round(float(s.get("true_anomaly_deg", 0.0)), 9),
    )


def _make_cache_key(sat_dicts: Iterable[Dict[str, any]], step_s: float, T: int) -> str:
    sats_list = sorted([_sat_signature(s) for s in sat_dicts])
    key_obj = {"v": "isl-moon-2body-v2", "sats": sats_list, "step_s": float(step_s), "T": int(T)}
    return hashlib.sha1(json.dumps(key_obj, sort_keys=True).encode()).hexdigest()


def _states_path(key: str) -> str:
    return os.path.join(_CACHE_DIR, f"{key}_states.npz")  # r_sat, v_sat (T,U,3)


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
# State propagation (dedupe + cache)
# -------------------------
def _auto_workers(n_sats: int, n_steps: int) -> int:
    W = n_sats * n_steps
    if W < 200_000:
        return 0
    if W < 1_000_000:
        return min(4, max(1, cpu_count() - 1))
    return max(1, cpu_count() - 1)


def _propagate_positions_km(
    sat_dicts: List[Dict[str, any]],
    t_grid_s: np.ndarray,
    *,
    n_workers: Union[int, str] = "auto",
    dtype: str = "float32",
) -> Tuple[np.ndarray, List[str]]:
    """Return R_km: (S,T,3) and sat_ids list."""
    sats = list(sat_dicts)
    if not sats:
        raise ValueError("sat_dicts is empty")

    # dedupe identical orbits
    sig_to_idxs: Dict[tuple, List[int]] = {}
    for i, s in enumerate(sats):
        sig_to_idxs.setdefault(_sat_signature(s), []).append(i)

    unique_sigs: List[tuple] = list(sig_to_idxs.keys())
    rep_idxs: List[int] = [idxs[0] for idxs in sig_to_idxs.values()]
    sats_unique = [sats[i] for i in rep_idxs]
    U = len(sats_unique)
    T = len(t_grid_s)

    key = _make_cache_key(
        sats_unique,
        float(np.mean(np.diff(t_grid_s)))
        if T > 1
        else float(t_grid_s[0] if T else 0.0),
        T,
    )
    states_path = _states_path(key)

    loaded = False
    if os.path.exists(states_path):
        try:
            z = np.load(states_path)
            r_sat_unique = z["r_sat"]
            v_sat_unique = z["v_sat"]
            loaded = r_sat_unique.shape == (T, U, 3) and v_sat_unique.shape == (T, U, 3)
        except Exception:
            loaded = False

    if not loaded:

        def _prop_one(s: Dict[str, any]) -> Tuple[np.ndarray, np.ndarray]:
            """Propagate one satellite over the time grid; return (R,T,3) and (V,T,3) in km / km/s."""
            from astropy.time import TimeDelta
            from astropy import units as u

            # Build params dict expected by orbit_utils.create_orbit
            params = {
                "altitude_km": float(s["altitude_km"]),
                "eccentricity": float(s.get("eccentricity", 0.0)),
                "inclination_deg": float(s["inclination_deg"]),
                "raan_deg": float(s.get("raan_deg", 0.0)),
                "arg_perigee_deg": float(s.get("arg_perigee_deg", 0.0)),
                "true_anomaly_deg": float(s.get("true_anomaly_deg", 0.0)),
            }

            orb = create_orbit(params)

            R = np.zeros((T, 3), dtype=dtype)
            V = np.zeros((T, 3), dtype=dtype)
            for ti, tsec in enumerate(t_grid_s):
                dt = TimeDelta(float(tsec), format="sec")
                ss = orb.propagate(dt)
                R[ti, :] = ss.r.to(u.km).value
                V[ti, :] = ss.v.to(u.km / u.s).value
            return R, V

        W = _auto_workers(U, T) if n_workers == "auto" else int(n_workers)
        if W and W > 0:
            r_list: List[np.ndarray] = [None] * U  # type: ignore
            v_list: List[np.ndarray] = [None] * U  # type: ignore
            with ProcessPoolExecutor(max_workers=W) as ex:
                futs = {ex.submit(_prop_one, s): k for k, s in enumerate(sats_unique)}
                for fut in as_completed(futs):
                    k = futs[fut]
                    R, V = fut.result()
                    r_list[k] = R
                    v_list[k] = V
            r_sat_unique = np.stack(r_list, axis=1)
            v_sat_unique = np.stack(v_list, axis=1)
        else:
            r_chunks, v_chunks = [], []
            for s in sats_unique:
                R, V = _prop_one(s)
                r_chunks.append(R)
                v_chunks.append(V)
            r_sat_unique = np.stack(r_chunks, axis=1)
            v_sat_unique = np.stack(v_chunks, axis=1)

        try:
            np.savez_compressed(states_path, r_sat=r_sat_unique, v_sat=v_sat_unique)
        except Exception:
            pass

    # expand to all satellites
    R_km_full = np.zeros((len(sats), T, 3), dtype=r_sat_unique.dtype)
    sig_to_u = {sig: ui for ui, sig in enumerate(unique_sigs)}
    for sig, idxs in sig_to_idxs.items():
        u = sig_to_u[sig]
        for i in idxs:
            R_km_full[i, :, :] = r_sat_unique[:, u, :]

    sat_ids = [str(s.get("name", f"sat_{i}")) for i, s in enumerate(sats)]
    return R_km_full, sat_ids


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
    n_workers: Union[int, str] = "auto",
    dtype: str = "float32",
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

    R_km_ST3, sat_ids = _propagate_positions_km(
        sat_dicts, t_grid, n_workers=n_workers, dtype=dtype
    )
    S = R_km_ST3.shape[0]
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
                R_t = R_km_ST3[:, ti, :]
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
        R_t = R_km_ST3[:, ti, :]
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
    n_workers: Union[int, str] = "auto",
    dtype: str = "float32",
    epsilon_m: float = 1.0,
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
        sat_dicts, cfg, n_workers=n_workers, dtype=dtype, opts=opts, epsilon_m=epsilon_m
    )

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
    np.savez_compressed(out_npz_path, **payload)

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