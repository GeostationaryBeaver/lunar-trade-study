"""
Independent lunar geometry: a second opinion on src/. It must import nothing from src/.

It uses different methods from src/ on purpose: SPICE's own two-body propagator, spherical
trigonometry, ray/sphere intercepts. Constants are typed here, not imported.
km, km/s and degrees; states are Moon-centred J2000. T = times, N = satellites, U = users.
"""
import math
from pathlib import Path

import numpy as np
import spiceypy as sp

ROOT = Path(__file__).resolve().parents[2]
R = 1737.4
MU = 4902.79981  # poliastro 0.7.0's Moon GM, not DE440's 4902.800066
LUNAR_DAY = 2_360_591.5
NO_FIX_M = 1e6

for kernel in ("naif0012.tls", "pck00011.tpc", "de440s.bsp"):
    sp.furnsh(str(ROOT / "spice" / kernel))


def states(sats, dt, et0):
    """(T,N,3) r and v, dt seconds after et0. Elements are in IAU_MOON axes frozen at et0."""
    out = np.empty((len(dt), len(sats), 6))
    for j, s in enumerate(sats):
        a, e = R + s["altitude_km"], s.get("eccentricity", 0.0)
        inc, raan, argp, nu = (
            math.radians(s.get(k, 0.0))
            for k in ("inclination_deg", "raan_deg", "arg_perigee_deg", "true_anomaly_deg")
        )
        E = 2 * math.atan2(math.sqrt(1 - e) * math.sin(nu / 2), math.sqrt(1 + e) * math.cos(nu / 2))
        elements = [a * (1 - e), e, inc, raan, argp, E - e * math.sin(E), 0.0, MU]
        out[:, j] = [sp.conics(elements, float(t)) for t in dt]
    # The axes do not rotate, so velocity gets the same constant rotation: no omega x r
    rot = sp.pxform("IAU_MOON", "J2000", et0)
    return out[..., :3] @ rot.T, out[..., 3:] @ rot.T


def write_spk(path, r, v, ets, first_id=-900):
    """Write states as an SPK, one body per satellite: first_id, first_id - 1, ..."""
    handle = sp.spkopn(str(path), "for_agents oracle", 0)
    for j in range(r.shape[1]):
        sp.spkw13(handle, first_id - j, 301, "J2000", ets[0], ets[-1], f"sat {j}", 11,
                  len(ets), np.concatenate([r[:, j], v[:, j]], axis=1), ets)
    sp.spkcls(handle)


def site_states(points, ets):
    """(T,U,3) r and v of (lat, lon) points, from SPICE's full state transform."""
    fixed = [
        np.r_[sp.latrec(R, math.radians(lon), math.radians(lat)), 0, 0, 0] for lat, lon in points
    ]
    out = np.array([[sp.sxform("IAU_MOON", "J2000", float(t)) @ f for f in fixed] for t in ets])
    return out[..., :3], out[..., 3:]


def roi_points(lat, lon, distance_km):
    """The site, then points at bearings 0, 120 and 240 deg. Also well defined at the poles."""
    la, lo, ang = math.radians(lat), math.radians(lon), distance_km / R
    up = np.array([math.cos(la) * math.cos(lo), math.cos(la) * math.sin(lo), math.sin(la)])
    north = np.array([-math.sin(la) * math.cos(lo), -math.sin(la) * math.sin(lo), math.cos(la)])
    east = np.array([-math.sin(lo), math.cos(lo), 0.0])
    out = [(lat, lon % 360)]
    for bearing in np.radians([0, 120, 240]):
        ahead = north * math.cos(bearing) + east * math.sin(bearing)
        _, lg, lt = sp.reclat(up * math.cos(ang) + ahead * math.sin(ang))
        out.append((math.degrees(lt), math.degrees(lg) % 360))
    return out


def elevation(r_sat, r_site):
    """(U,T,N) elevation and range, by the law of cosines."""
    rho = np.linalg.norm(r_sat[None] - r_site.transpose(1, 0, 2)[:, :, None], axis=-1)
    q = np.linalg.norm(r_sat, axis=-1)[None]
    return np.degrees(np.arcsin(np.clip((q**2 - R**2 - rho**2) / (2 * R * rho), -1, 1))), rho


def azimuth(r_sat, points, ets):
    """(U,T,N) bearing to the sub-satellite point, clockwise from lunar north."""
    rot = np.array([sp.pxform("J2000", "IAU_MOON", float(t)) for t in ets])
    b = np.einsum("tij,tnj->tni", rot, r_sat)
    lat, lon = np.arcsin(b[..., 2] / np.linalg.norm(b, axis=-1)), np.arctan2(b[..., 1], b[..., 0])
    out = []
    for la, lo in np.radians(points):
        y = np.sin(lon - lo) * np.cos(lat)
        x = np.cos(la) * np.sin(lat) - np.sin(la) * np.cos(lat) * np.cos(lon - lo)
        out.append(np.degrees(np.arctan2(y, x)) % 360)
    return np.array(out)


def pnt_sigma2d(directions, up, sigma_range, sigma_up):
    """(sigma2D, condition number) from unit vectors to the satellites. Needs no east or north."""
    if len(directions) < 2:
        return NO_FIX_M, 1.0
    J = directions.T @ directions / sigma_range**2 + np.outer(up, up) / sigma_up**2
    C = np.linalg.inv(J)
    return min(math.sqrt(max(np.trace(C) - up @ C @ up, 0)), NO_FIX_M), np.linalg.cond(J)


def segment_blocked(p, q):
    """True if the Moon is between p and q, or p is inside it: SPICE ray/ellipsoid intercept."""
    if np.linalg.norm(p) < R:
        return True
    try:
        hit = sp.surfpt(p, q - p, R, R, R)
    except sp.utils.exceptions.NotFoundError:
        return False
    return bool(np.linalg.norm(hit - p) < np.linalg.norm(q - p))


def earth(ets):
    """(T,3) apparent Earth position, with light time and aberration as in src/."""
    return np.array(sp.spkpos("EARTH", np.asarray(ets, float), "J2000", "LT+S", "MOON")[0])


def limb_margin(r_sat, r_earth):
    """(T,N) angle of Earth above the Moon's limb seen from each satellite, and its range."""
    d = r_earth[:, None] - r_sat
    r, rng = np.linalg.norm(r_sat, axis=-1), np.linalg.norm(d, axis=-1)
    a, b = d / rng[..., None], -r_sat / r[..., None]  # to Earth, to the Moon's centre
    from_nadir = 2 * np.arctan2(np.linalg.norm(a - b, axis=-1), np.linalg.norm(a + b, axis=-1))
    return np.degrees(from_nadir - np.arcsin(np.minimum(R / r, 1))), rng
