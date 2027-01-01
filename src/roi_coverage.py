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
  - Time grid is uniform; sites are fixed in IAU_MOON and rotated to J2000 at each time.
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
  - Frames: vectors are Moon-centered J2000; angles in local ENU at the site.
  - Azimuth measured clockwise from North (0deg=N, 90deg=E).
  - Off-nadir at satellite: angle between spacecraft nadir (âˆ’r_sat_hat) and satâ†’site.
"""

from __future__ import annotations

from dataclasses import dataclass, fields
from typing import Any, Dict, Iterable, List, Optional, Tuple, Union

import math
import re

import numpy as np
from astropy.time import Time, TimeDelta

from constants import MOON_RADIUS_KM, LUNAR_DAY_SECONDS
from ephemeris import (
    get_states,
    grid_steps,
    moon_fixed_to_j2000,
    normalize_epoch_utc,
    satellite_ids,
    time_grid,
    utc_to_et,
)

# ============================
# Config
# ============================


_TIME_KEYS = ("epoch", "duration_lunar_days", "step_s")


def reject_stray_time_keys(raw: Dict[str, Any]) -> None:
    """Raise if the config sets the time grid anywhere but the three sim_settings keys."""

    def time_like(section: str) -> List[str]:
        keys = map(str, raw.get(section) or {})
        return [k for k in keys if re.search("epoch|duration|step|time", k.lower())]

    grid = "sim_settings.epoch, sim_settings.duration_lunar_days and sim_settings.step_s"
    stale = time_like("dte_settings")
    if stale:
        raise ValueError(f"Remove {stale} from dte_settings: every module now uses {grid}.")
    unknown = [k for k in time_like("sim_settings") if k not in _TIME_KEYS]
    if unknown:
        raise ValueError(f"Unknown sim_settings time keys {unknown}: use {grid}.")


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
        reject_stray_time_keys(raw)
        sim = raw.get("sim_settings") or {}
        req = {f.name for f in fields(cls)}
        missing = sorted(k for k in req if sim.get(k) is None)
        if missing:
            raise ValueError(f"Missing required sim_settings keys: {missing}")
        cfg = cls(**{k: sim[k] for k in req})
        if cfg.n_steps < 2:
            raise ValueError(
                f"sim_settings.step_s ({float(cfg.step_s):.10g} s) must be shorter than the run "
                f"({cfg.duration_s:.10g} s), or only one instant is checked. Reduce step_s or "
                "raise sim_settings.duration_lunar_days."
            )
        return cfg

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


def _enu_axes(lat_deg: float, lon_deg_e: float) -> np.ndarray:
    """
    Rows are the unit east, north and up vectors at a site, in Moon-fixed axes.

    North points along the site's own meridian toward the lunar north pole. That
    keeps it defined at a pole, where the configured longitude picks the meridian:
    at -90 deg latitude, north points along that longitude.
    """
    lat, lon = math.radians(lat_deg), math.radians(lon_deg_e)
    slat, clat, slon, clon = math.sin(lat), math.cos(lat), math.sin(lon), math.cos(lon)
    return np.array(
        [
            [-slon, clon, 0.0],
            [-slat * clon, -slat * slon, clat],
            [clat * clon, clat * slon, slat],
        ]
    )


def _direct_geodesic(
    lat0_deg: float,
    lon0_deg_e: float,
    bearing_deg: float,
    distance_km: float,
    radius_km: float,
) -> Tuple[float, float]:
    """(lat, lon) reached by a great circle from a site, bearing clockwise from north."""
    # In vector form this also holds at a pole, where the usual formula loses the bearing.
    east, north, up = _enu_axes(lat0_deg, lon0_deg_e)
    brng = _deg2rad(bearing_deg)
    ang = distance_km / radius_km
    x, y, z = math.cos(ang) * up + math.sin(ang) * (
        math.cos(brng) * north + math.sin(brng) * east
    )
    return _rad2deg(math.atan2(z, math.hypot(x, y))), _wrap_lon(_rad2deg(math.atan2(y, x)))


def roi_user_points(cfg: CoverageConfig) -> List[Tuple[float, float]]:
    """The site, then three points at the ROI radius on bearings 0, 120 and 240 deg."""
    lat0, lon0 = cfg.site_lat_deg, cfg.site_lon_deg_e
    pts = [(lat0, lon0)]
    for b in (0.0, 120.0, 240.0):
        pts.append(_direct_geodesic(lat0, lon0, b, cfg.ROI, MOON_RADIUS_KM))
    return pts


# ============================
# Geometry helpers
# ============================


def _site_states(
    points: List[Tuple[float, float]], times_et: np.ndarray
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """
    Surface points in J2000 at each time.

    Returns:
        r_site (T, U, 3) km, v_site (T, U, 3) km/s, and enu (T, U, 3, 3), whose rows
        are the unit east, north and up vectors
    """
    enu_fixed = np.array([_enu_axes(lat, lon) for lat, lon in points])  # (U, 3, 3)
    r_fixed = MOON_RADIUS_KM * enu_fixed[:, 2]
    rot, rot_dot = moon_fixed_to_j2000(times_et)
    rot_t = rot.transpose(0, 2, 1)
    return (
        r_fixed @ rot_t,
        r_fixed @ rot_dot.transpose(0, 2, 1),
        enu_fixed[None] @ rot_t[:, None],
    )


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
      meta: dict with helpers (user_points, sat_meta, per-step ENU axes, ...)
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

    # ----------- site states -----------
    r_site, v_site, enu = _site_states(user_pts, times_et)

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
            east, north, up = enu[ti, ui]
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
        "enu": enu,  # (T, U, 3, 3): rows are east, north, up in J2000
        "sat_meta": sat_meta_full,
        "epoch": epoch,
        "step_s": float(cfg.step_s),
    }

    return vis, times, meta


# End of file
