"""
roi_coverage.py -- ROI Ephemerides
-----------------------------------------------------------------------------
Purpose
  Compute, for a lunar constellation and an ROI (landing site + 3 perimeter points),
  which satellites are in view at each timestep and *return rich ephemerides/geometry*
  per visible satellite:

    per visible sat fields:
      - ids: sat_id, group_id, plane_index, sat_index, shell_name
      - vectors (Moon-centered inertial): r_sat_km[3], v_sat_km_s[3], r_site_km[3]
      - LOS & kinematics: e_hat[3], rho_km, rho_dot_km_s
      - angles: elev_deg, az_deg (clockwise from North), off_nadir_deg

Key decisions
  - Keep ROI expansion exactly as before (site + 3 bearings at ROI radius).
  - Time grid is uniform; site rotates with the Moon (Moon-centered inertial frame for vectors).
  - Satellite states come from ephemeris.get_states.
  - No legacy count-only APIs.

Public API
  - CoverageConfig.from_yaml(path)
  - simulate_visible_ephemerides_roi(sat_dicts, cfg, *, store_vectors=True, return_times=True) -> (vis, times, meta)

    vis: List[List[List[dict]]]
      vis[user_idx][t_idx] = list of per-satellite dicts (fields above)
    times: astropy Time array (len=T) if return_times, else None
    meta: dict with helpers (e.g., sat_index->sat_id mapping)

Notes
  - Frames: vectors are Moon-centered inertial; angles in local ENU at the site.
  - Azimuth measured clockwise from North (0deg=N, 90deg=E).
  - Off-nadir at satellite: angle between spacecraft nadir (âˆ’r_sat_hat) and satâ†’site.
"""

from __future__ import annotations

from dataclasses import dataclass, fields
from typing import Any, Dict, Iterable, List, Optional, Tuple, Union

import math

import numpy as np
from astropy.time import Time, TimeDelta

from constants import MOON_RADIUS_KM, LUNAR_DAY_SECONDS, MOON_ROT_RATE_RAD_S
from ephemeris import (
    get_states,
    grid_steps,
    normalize_epoch_utc,
    satellite_ids,
    time_grid,
    utc_to_et,
)

# ============================
# Config
# ============================


_MOVED_DTE_KEYS = ("epoch", "duration_lunar_days", "steps_lunar_days")


def reject_moved_time_keys(raw: Dict[str, Any]) -> None:
    """Raise if the config still sets a separate DTE time grid."""
    stale = [k for k in _MOVED_DTE_KEYS if k in (raw.get("dte_settings") or {})]
    if stale:
        raise ValueError(
            f"Remove {stale} from dte_settings: every module now uses "
            "sim_settings.epoch, sim_settings.duration_lunar_days and sim_settings.step_s."
        )


@dataclass(frozen=True)
class CoverageConfig:
    """The sim_settings that define the geometry: time grid, site and elevation mask."""

    emin_deg: float  # min elevation mask (deg)
    duration_lunar_days: float  # simulation duration (lunar sidereal days)
    step_s: float  # time step (seconds)
    site_lat_deg: float  # landing site latitude (deg)
    site_lon_deg_e: float  # landing site longitude East (deg)
    ROI: float  # ROI radius (km)
    epoch: str  # start of the time grid (ISO UTC); orbital elements hold here

    def __post_init__(self) -> None:
        for name in ("duration_lunar_days", "step_s"):
            value = float(getattr(self, name))
            if not (math.isfinite(value) and value > 0.0):
                raise ValueError(f"sim_settings.{name} must be > 0, got {value}")
        object.__setattr__(self, "epoch", normalize_epoch_utc(self.epoch))

    @classmethod
    def from_yaml(cls, path: str) -> "CoverageConfig":
        import yaml

        with open(path, "r") as f:
            raw = yaml.safe_load(f) or {}
        reject_moved_time_keys(raw)
        sim = raw.get("sim_settings") or {}
        req = {f.name for f in fields(cls)}
        missing = sorted(k for k in req if sim.get(k) is None)
        if missing:
            raise ValueError(f"Missing required sim_settings keys: {missing}")
        return cls(**{k: sim[k] for k in req})

    @property
    def duration_s(self) -> float:
        return float(self.duration_lunar_days) * LUNAR_DAY_SECONDS

    @property
    def n_steps(self) -> int:
        return grid_steps(self.duration_s, float(self.step_s))

    def time_grid(self) -> Tuple[np.ndarray, np.ndarray, float]:
        """(seconds since epoch (T,), SPICE ET (T,), ET of the epoch)."""
        t_rel_s = time_grid(self.duration_s, float(self.step_s))
        epoch_et = utc_to_et(self.epoch)
        return t_rel_s, epoch_et + t_rel_s, epoch_et


# ============================
# ROI helpers
# ============================


def _deg2rad(x: float) -> float:
    return math.pi * x / 180.0


def _rad2deg(x: float) -> float:
    return 180.0 * x / math.pi


def _wrap_lon(lon_deg_e: float) -> float:
    w = lon_deg_e % 360.0
    return w if w >= 0 else w + 360.0


def _direct_geodesic(
    lat0_deg: float,
    lon0_deg_e: float,
    bearing_deg: float,
    distance_km: float,
    radius_km: float,
) -> Tuple[float, float]:
    lat0 = _deg2rad(lat0_deg)
    lon0 = _deg2rad(lon0_deg_e)
    brng = _deg2rad(bearing_deg)
    ang = distance_km / radius_km
    sin_lat = math.sin(lat0) * math.cos(ang) + math.cos(lat0) * math.sin(
        ang
    ) * math.cos(brng)
    lat = math.asin(max(-1.0, min(1.0, sin_lat)))
    y = math.sin(brng) * math.sin(ang) * math.cos(lat0)
    x = math.cos(ang) - math.sin(lat0) * math.sin(lat)
    dlon = math.atan2(y, x)
    lon = lon0 + dlon
    return _rad2deg(lat), _wrap_lon(_rad2deg(lon))


def roi_user_points(cfg: CoverageConfig) -> List[Tuple[float, float]]:
    lat0, lon0 = cfg.site_lat_deg, cfg.site_lon_deg_e
    roi_km = cfg.ROI
    bearings = (0.0, 120.0, 240.0)
    pts = [(lat0, lon0)]
    for b in bearings:
        lat, lon = _direct_geodesic(lat0, lon0, b, roi_km, MOON_RADIUS_KM)
        pts.append((lat, lon))
    return pts


# ============================
# Geometry helpers
# ============================

_ZHAT = np.array([0.0, 0.0, 1.0], dtype=float)


def _site_vector_inertial(t_sec: float, lat_deg: float, lon_deg_e: float) -> np.ndarray:
    lat = math.radians(lat_deg)
    lon0 = math.radians(lon_deg_e)
    lon_t = lon0 + MOON_ROT_RATE_RAD_S * t_sec
    clat = math.cos(lat)
    return np.array(
        [
            MOON_RADIUS_KM * clat * math.cos(lon_t),
            MOON_RADIUS_KM * clat * math.sin(lon_t),
            MOON_RADIUS_KM * math.sin(lat),
        ],
        dtype=float,
    )


def _site_velocity_inertial(r_site: np.ndarray) -> np.ndarray:
    # omega x r_site ; omega along +Z
    return np.cross(MOON_ROT_RATE_RAD_S * _ZHAT, r_site)


def _enu_basis_at_site(r_site: np.ndarray) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    # up (U): radial
    up = r_site / np.linalg.norm(r_site)
    # north (N): projection of Z onto tangent plane
    k_proj = _ZHAT - np.dot(_ZHAT, up) * up
    nrm = np.linalg.norm(k_proj)
    if nrm < 1e-12:
        # At poles, define north arbitrarily along X in tangent plane
        north = np.array([1.0, 0.0, 0.0])
    else:
        north = k_proj / nrm
    east = np.cross(north, up)
    east = east / np.linalg.norm(east)
    return east, north, up

def _off_nadir_deg(r_sat: np.ndarray, r_site: np.ndarray) -> float:
    nadir_hat = -r_sat / np.linalg.norm(r_sat)
    site_from_sat = r_site - r_sat
    site_from_sat_hat = site_from_sat / np.linalg.norm(site_from_sat)
    x = float(np.dot(nadir_hat, site_from_sat_hat))
    x = max(-1.0, min(1.0, x))
    return math.degrees(math.acos(x))


# ============================
# Main API
# ============================


def simulate_visible_ephemerides_roi(
    sat_dicts: Iterable[Dict[str, Any]],
    cfg: CoverageConfig,
    *,
    n_workers: Union[int, str] = "auto",  # unused; kept so existing callers still work
    store_vectors: bool = True,
    return_times: bool = True,
) -> Tuple[List[List[List[Dict[str, Any]]]], Optional[Time], Dict[str, Any]]:
    """
    Compute per-user, per-timestep visibility lists with rich ephemerides and geometry.

    Returns
      vis: nested list [U][T] -> list of dicts (one per visible satellite)
      times: astropy Time array (len=T) if return_times else None
      meta: dict with helpers (e.g., sat_index->ids, user_points list)
    """
    # ----------- ingest & basic checks -----------
    sats = list(sat_dicts)
    if not sats:
        raise ValueError("sat_dicts is empty")
    sat_ids = satellite_ids(sats)

    # --- time grid ---
    t_grid, times_et, epoch_et = cfg.time_grid()
    epoch = Time(cfg.epoch, format="isot", scale="utc")
    T = t_grid.shape[0]

    # --- ROI users ---
    user_pts = roi_user_points(cfg)
    U_users = len(user_pts)

    # ----------- satellite states -----------
    r_sat, v_sat = get_states(sats, times_et, epoch_et=epoch_et)

    # ----------- precompute site state arrays -----------
    r_site = np.empty((T, U_users, 3))
    v_site = np.empty((T, U_users, 3))
    for ti, t in enumerate(t_grid):
        for ui, (ulat, ulon) in enumerate(user_pts):
            rs = _site_vector_inertial(float(t), ulat, ulon)
            r_site[ti, ui, :] = rs
            v_site[ti, ui, :] = _site_velocity_inertial(rs)

    # ----------- build visibility & geometry -----------
    vis: List[List[List[Dict[str, Any]]]] = [
        [[] for _ in range(T)] for _ in range(U_users)
    ]
    emin = float(cfg.emin_deg)

    sat_meta_full: List[Dict[str, Any]] = [
        {
            "sat_id": sat_ids[i],
            "group_id": int(s.get("group_id", 0)),
            "plane_index": int(s.get("plane_index", -1)),
            "sat_index": int(s.get("sat_index", i)),
            "shell_name": s.get("shell_name", ""),
        }
        for i, s in enumerate(sats)
    ]

    for ti in range(T):
        rs_t = r_sat[ti]  # (N,3)
        vs_t = v_sat[ti]  # (N,3)
        for ui in range(U_users):
            r_u = r_site[ti, ui]
            v_u = v_site[ti, ui]

            # LOS vector from site to each sat
            rho_vec = rs_t - r_u[None, :]  # (N,3)
            rho = np.linalg.norm(rho_vec, axis=1)  # (N,)
            nz = np.maximum(rho, 1e-9)
            e_hat = rho_vec / nz[:, None]  # (N,3)

            # elevation / azimuth per sat
            east, north, up = _enu_basis_at_site(r_u)
            sin_el = e_hat @ up
            sin_el = np.clip(sin_el, -1.0, 1.0)
            elev = np.degrees(np.arcsin(sin_el))  # (N,)
            # azimuth CW from North
            az = np.degrees(np.arctan2(e_hat @ east, e_hat @ north))
            az = np.where(az < 0, az + 360.0, az)

            # visibility mask
            mask = elev >= emin
            if not np.any(mask):
                continue

            # range-rate along LOS
            rel_v = vs_t - v_u[None, :]
            rho_dot = np.sum(rel_v * e_hat, axis=1)  # (N,)

            # off-nadir at satellite
            sat_r_hat = rs_t / np.linalg.norm(rs_t, axis=1)[:, None]
            nadir_hat = -sat_r_hat
            site_from_sat_hat = -e_hat  # sat->site direction
            x = np.sum(nadir_hat * site_from_sat_hat, axis=1)
            x = np.clip(x, -1.0, 1.0)
            off_nadir = np.degrees(np.arccos(x))

            # build per-sat dicts for those passing the mask
            idxs = np.nonzero(mask)[0]
            out_row: List[Dict[str, Any]] = []
            for j in idxs.tolist():
                meta_j = sat_meta_full[j]
                entry: Dict[str, Any] = {
                    "sat_id": meta_j["sat_id"],
                    "group_id": meta_j["group_id"],
                    "plane_index": meta_j["plane_index"],
                    "sat_index": meta_j["sat_index"],
                    "shell_name": meta_j["shell_name"],
                    "rho_km": float(rho[j]),
                    "rho_dot_km_s": float(rho_dot[j]),
                    "elev_deg": float(elev[j]),
                    "az_deg": float(az[j]),
                    "off_nadir_deg": float(off_nadir[j]),
                }
                if store_vectors:
                    entry.update(
                        {
                            "r_sat_km": rs_t[j].astype(float).tolist(),
                            "v_sat_km_s": vs_t[j].astype(float).tolist(),
                            "r_site_km": r_u.astype(float).tolist(),
                            "e_hat": e_hat[j].astype(float).tolist(),
                        }
                    )
                out_row.append(entry)

            vis[ui][ti] = out_row

    times = (epoch + TimeDelta(t_grid, format="sec")) if return_times else None

    meta = {
        "user_points": user_pts,
        "sat_meta": sat_meta_full,
        "epoch": epoch,
        "step_s": float(cfg.step_s),
    }

    return vis, times, meta


# End of file
