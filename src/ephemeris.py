# ephemeris.py
"""
Satellite states: the one place the trade study gets positions and velocities.

Coverage, ISL, DTE and PNT all call `get_states`, so a different source of orbits
(for example SPICE SPK files) only has to be added here. The current backend is
two-body Kepler motion about a point-mass Moon.

Frames:
  - All states are Moon-centred, in J2000 axes.
  - Surface points are fixed in SPICE's IAU_MOON frame (z = lunar north pole,
    x = lunar prime meridian, which faces Earth on average).
  - Orbital elements are measured in the IAU_MOON axes frozen at the epoch. So
    inclination is from the lunar equator, and RAAN is the lunar longitude of the
    ascending node at the epoch.

SPICE kernel loading also lives here because every geometry module depends on it.
"""

from __future__ import annotations

import math
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import numpy as np
import spiceypy as sp

from constants import MOON_RADIUS_KM

INERTIAL_FRAME = "J2000"
MOON_FIXED_FRAME = "IAU_MOON"

# Moon GM (km^3/s^2): BODY301_GM in NAIF's gm_de440.tpc, to match the DE440 ephemeris.
MOON_MU_KM3_S2 = 4902.8001184575496

# Part of the persistent ISL cache key. Change it whenever the same inputs would
# give different satellite states or ISL geometry.
GEOMETRY_VERSION = "kepler-moon-iaumoon-at-epoch-v2"


# ---------------------------- SPICE kernels ----------------------------

# Module-level flag to track SPICE initialization
_SPICE_INITIALIZED = False

# SPICE kernel configuration
SPICE_DIR = Path("spice")
SPICE_KERNELS = {
    "naif0012.tls": "https://naif.jpl.nasa.gov/pub/naif/generic_kernels/lsk/naif0012.tls",
    "pck00011.tpc": "https://naif.jpl.nasa.gov/pub/naif/generic_kernels/pck/pck00011.tpc",
    "de440s.bsp": "https://naif.jpl.nasa.gov/pub/naif/generic_kernels/spk/planets/de440s.bsp",
}


def _download_kernel(name: str, url: str, dest: Path) -> None:
    """Download a SPICE kernel from NAIF if not present."""
    import urllib.request
    import sys

    if dest.exists():
        return

    print(f"[spice] Downloading SPICE kernel: {name} (first run only)")
    dest.parent.mkdir(parents=True, exist_ok=True)

    try:
        with urllib.request.urlopen(url, timeout=120) as response:
            total_size = response.getheader("Content-Length")
            total_size = int(total_size) if total_size else None

            downloaded = 0
            chunk_size = 64 * 1024  # 64 KB chunks

            with open(dest, "wb") as f:
                while True:
                    chunk = response.read(chunk_size)
                    if not chunk:
                        break
                    f.write(chunk)
                    downloaded += len(chunk)

                    if total_size:
                        pct = 100 * downloaded / total_size
                        mb_down = downloaded / (1024 * 1024)
                        mb_total = total_size / (1024 * 1024)
                        sys.stdout.write(
                            f"\r[spice]   {mb_down:.1f}/{mb_total:.1f} MB ({pct:.0f}%)"
                        )
                        sys.stdout.flush()

            if total_size:
                print()  # Newline after progress
        print(f"[spice] Saved: {dest}")
    except Exception as e:
        # Clean up partial download
        if dest.exists():
            dest.unlink()
        raise RuntimeError(f"Failed to download {name} from {url}: {e}")


def ensure_spice_initialized() -> None:
    """Load SPICE kernels, downloading from NAIF if not present."""
    global _SPICE_INITIALIZED
    if _SPICE_INITIALIZED:
        return

    # Download any missing kernels
    for name, url in SPICE_KERNELS.items():
        dest = SPICE_DIR / name
        _download_kernel(name, url, dest)

    # Load kernels
    try:
        sp.furnsh(str(SPICE_DIR / "naif0012.tls"))  # Leapseconds
        sp.furnsh(str(SPICE_DIR / "pck00011.tpc"))  # Planetary constants
        sp.furnsh(str(SPICE_DIR / "de440s.bsp"))  # Ephemeris
        _SPICE_INITIALIZED = True
    except Exception as e:
        raise RuntimeError(f"Failed to load SPICE kernels: {e}")


# ---------------------------- Time grid ----------------------------


def normalize_epoch_utc(epoch: Any) -> str:
    """
    ISO UTC string without an offset, from a string or a YAML date/time.

    A time without an offset is taken as UTC; one with an offset is converted.
    """
    if isinstance(epoch, str):
        try:
            epoch = datetime.fromisoformat(epoch.strip())
        except ValueError as e:
            raise ValueError(f"epoch is not an ISO date/time: {epoch!r}") from e
    elif isinstance(epoch, date) and not isinstance(epoch, datetime):
        epoch = datetime(epoch.year, epoch.month, epoch.day)
    elif not isinstance(epoch, datetime):
        raise ValueError(f"epoch must be an ISO UTC date/time, got {epoch!r}")
    if epoch.tzinfo is not None:
        epoch = epoch.astimezone(timezone.utc).replace(tzinfo=None)
    return epoch.isoformat()


def grid_steps(duration_s: float, step_s: float) -> int:
    """Number of time steps, ceil(duration / step), ignoring floating-point noise."""
    ratio = duration_s / step_s
    nearest = round(ratio)
    if nearest >= 1 and math.isclose(ratio, nearest, rel_tol=1e-9):
        return nearest
    return math.ceil(ratio)


def time_grid(duration_s: float, step_s: float) -> np.ndarray:
    """
    Seconds since the epoch: 0, step, 2*step, ... up to but not including `duration_s`.

    Every module uses this grid, so index k means the same instant everywhere.
    """
    return np.arange(grid_steps(duration_s, step_s)) * float(step_s)


def utc_to_et(epoch_utc: str) -> float:
    """SPICE ET (seconds past J2000 TDB) of a UTC epoch."""
    ensure_spice_initialized()
    return float(sp.utc2et(epoch_utc))


# ---------------------------- Moon-fixed frame ----------------------------


def moon_fixed_to_j2000(times_et: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    """
    Rotation from IAU_MOON to J2000 at each time, and its time derivative.

    Returns:
        (rot, rot_dot), each (T, 3, 3). For a point p fixed to the Moon, the J2000
        position is rot @ p and the velocity is rot_dot @ p.
    """
    ensure_spice_initialized()
    xform = np.array(
        [sp.sxform(MOON_FIXED_FRAME, INERTIAL_FRAME, float(et)) for et in times_et]
    )
    return xform[:, :3, :3], xform[:, 3:, :3]


# ---------------------------- Satellites ----------------------------


def satellite_ids(sats: Sequence[Dict[str, Any]]) -> List[str]:
    """
    Satellite names, in order.

    Results are looked up by name throughout the study, so two satellites that
    share a name would be silently merged. Raises ValueError instead.
    """
    ids = [str(s.get("name", s.get("sat_id", f"sat_{i}"))) for i, s in enumerate(sats)]
    if len(set(ids)) != len(ids):
        dupes = sorted({x for x in ids if ids.count(x) > 1})
        raise ValueError(
            f"Duplicate satellite names: {dupes[:5]}. Give every shell a unique 'name'."
        )
    return ids


def orbit_elements(sat: Dict[str, Any]) -> Tuple[float, float, float, float, float, float]:
    """(altitude_km, eccentricity, inclination, raan, arg_perigee, true_anomaly), angles in deg."""
    return (
        float(sat["altitude_km"]),
        float(sat.get("eccentricity", 0.0)),
        float(sat["inclination_deg"]),
        float(sat.get("raan_deg", 0.0)),
        float(sat.get("arg_perigee_deg", 0.0)),
        float(sat.get("true_anomaly_deg", 0.0)),
    )


# ---------------------------- State reader ----------------------------


def get_states(
    sats: Sequence[Dict[str, Any]],
    times_et: np.ndarray,
    epoch_et: Optional[float] = None,
) -> Tuple[np.ndarray, np.ndarray]:
    """
    Satellite states at the requested times.

    Args:
        sats: satellite dicts from Constellation.to_satellite_dicts()
        times_et: (T,) times in SPICE ET seconds
        epoch_et: time at which the orbital elements in `sats` hold, and at which
            their Moon-aligned axes are frozen. Defaults to times_et[0], so pass the simulation epoch explicitly whenever
            times_et may be a slice of a longer grid.

    Returns:
        (r, v): float64 arrays of shape (T, N, 3), in km and km/s, Moon-centred J2000
    """
    times_et = np.asarray(times_et, dtype=float)
    if times_et.ndim != 1 or times_et.size == 0:
        raise ValueError("times_et must be a non-empty 1-D array")
    if len(sats) == 0:
        raise ValueError("sats is empty")
    if epoch_et is None:
        epoch_et = float(times_et[0])

    groups: Dict[str, List[int]] = {}
    for j, sat in enumerate(sats):
        groups.setdefault(orbit_type(sat), []).append(j)
    r, v = np.empty((2, len(times_et), len(sats), 3))
    for kind, columns in groups.items():
        r[:, columns], v[:, columns] = STATE_SOURCES[kind]([sats[j] for j in columns], times_et, epoch_et)
    return r, v


def orbit_type(sat: Dict[str, Any]) -> str:
    kind = sat.get("orbit_type", "kepler")
    if kind not in STATE_SOURCES:
        raise ValueError(f"No state source for orbit type {kind!r}. Available: {sorted(STATE_SOURCES)}.")
    return kind


def _kepler_source(
    sats: Sequence[Dict[str, Any]], times_et: np.ndarray, epoch_et: float
) -> Tuple[np.ndarray, np.ndarray]:
    r, v = _kepler_states(sats, times_et - epoch_et)
    rot = moon_fixed_to_j2000([epoch_et])[0][0]
    return r @ rot.T, v @ rot.T


# One function per orbit type. Each takes (sats, times_et, epoch_et) and returns (r, v) as
# get_states does. It must raise if it has no data for some of the times.
STATE_SOURCES: Dict[str, Callable[..., Tuple[np.ndarray, np.ndarray]]] = {"kepler": _kepler_source}


def _solve_kepler(M: np.ndarray, e: np.ndarray) -> np.ndarray:
    """Eccentric anomaly from mean anomaly M (rad) for 0 <= e < 1."""
    M = np.remainder(M + np.pi, 2.0 * np.pi) - np.pi
    m = np.abs(M)  # odd symmetry: solve on [0, pi], restore the sign at the end
    # f(E) = E - e sin E - m is convex on [0, pi] and f(m + e) >= 0, so Newton
    # from this start decreases monotonically to the root for every e < 1.
    E = np.minimum(m + e, np.pi)
    for _ in range(60):
        dE = (E - e * np.sin(E) - m) / (1.0 - e * np.cos(E))
        E = E - dE
        if np.max(np.abs(dE)) < 1e-13:
            return np.copysign(E, M)
    raise RuntimeError("Kepler's equation did not converge")


def _kepler_states(
    sats: Sequence[Dict[str, Any]], dt_s: np.ndarray
) -> Tuple[np.ndarray, np.ndarray]:
    """Two-body states `dt_s` seconds after the element epoch, in the element axes."""
    el = np.array([orbit_elements(s) for s in sats], dtype=float)
    if not np.all(np.isfinite(el)):
        raise ValueError("Orbital elements must be finite numbers")
    a = MOON_RADIUS_KM + el[:, 0]
    e = el[:, 1]
    inc, raan, argp, nu0 = np.deg2rad(el[:, 2:]).T
    if np.any(a <= 0.0) or np.any(e < 0.0) or np.any(e >= 1.0):
        raise ValueError("Kepler orbits need semi-major axis > 0 and 0 <= eccentricity < 1")

    b_over_a = np.sqrt(1.0 - e**2)
    n = np.sqrt(MOON_MU_KM3_S2 / a**3)
    E0 = np.arctan2(b_over_a * np.sin(nu0), e + np.cos(nu0))
    M = (E0 - e * np.sin(E0)) + n * dt_s[:, None]  # (T, N)
    E = _solve_kepler(M, e)
    cosE, sinE = np.cos(E), np.sin(E)

    # Perifocal components along periapsis (p) and 90 deg ahead of it (q)
    x, y = a * (cosE - e), a * b_over_a * sinE
    edot = n / (1.0 - e * cosE)
    vx, vy = -a * sinE * edot, a * b_over_a * cosE * edot

    cO, sO, ci, si = np.cos(raan), np.sin(raan), np.cos(inc), np.sin(inc)
    cw, sw = np.cos(argp), np.sin(argp)
    p_hat = np.stack([cO * cw - sO * sw * ci, sO * cw + cO * sw * ci, sw * si], axis=1)
    q_hat = np.stack([-cO * sw - sO * cw * ci, -sO * sw + cO * cw * ci, cw * si], axis=1)

    r = x[..., None] * p_hat + y[..., None] * q_hat
    v = vx[..., None] * p_hat + vy[..., None] * q_hat
    return r, v
