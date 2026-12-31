import numpy as np
import pytest
import spiceypy as sp

from constants import LUNAR_DAY_SECONDS, MOON_RADIUS_KM
from ephemeris import get_states, moon_fixed_to_j2000, utc_to_et
from roi_coverage import _site_states

EPOCH = "2024-01-01T00:00:00"


def sat(alt=500.0, e=0.0, inc=85.0, raan=0.0, argp=0.0, nu=0.0, name="s0"):
    return {
        "name": name,
        "altitude_km": alt,
        "eccentricity": e,
        "inclination_deg": inc,
        "raan_deg": raan,
        "arg_perigee_deg": argp,
        "true_anomaly_deg": nu,
    }


@pytest.fixture(scope="module")
def et0():
    return utc_to_et(EPOCH)


def lat_lon_deg(r_j2000, times_et):
    """Selenographic latitude and longitude, using SPICE directly."""
    fixed = np.array(
        [sp.pxform("J2000", "IAU_MOON", et) @ r for et, r in zip(times_et, r_j2000)]
    )
    lat = np.degrees(np.arcsin(fixed[:, 2] / np.linalg.norm(fixed, axis=1)))
    return lat, np.degrees(np.arctan2(fixed[:, 1], fixed[:, 0]))


# ---------- Moon-fixed frame ----------


def test_inclination_is_measured_from_the_lunar_equator(et0):
    t = et0 + np.arange(0, 3 * 9000.0, 5.0)
    for inc in (90.0, 60.0, 0.0):
        r, _ = get_states([sat(inc=inc, raan=70)], t)
        lat, _ = lat_lon_deg(r[:, 0], t)
        assert lat.max() == pytest.approx(inc, abs=0.2)
        assert lat.min() == pytest.approx(-inc, abs=0.2)


def test_raan_is_the_lunar_longitude_of_the_node_at_epoch(et0):
    r, v = get_states([sat(inc=85, raan=40)], np.array([et0]))
    lat, lon = lat_lon_deg(r[:, 0], [et0])
    assert (lat[0], lon[0]) == pytest.approx((0.0, 40.0), abs=1e-9)
    north = sp.pxform("IAU_MOON", "J2000", et0)[:, 2]
    assert v[0, 0] @ north > 0  # ascending


def test_earth_stays_near_the_middle_of_the_near_side(et0):
    times = et0 + np.linspace(0, 13 * LUNAR_DAY_SECONDS, 2000)
    earth = np.array([sp.spkpos("EARTH", et, "J2000", "NONE", "MOON")[0] for et in times])
    rot, _ = moon_fixed_to_j2000(times)
    fixed = np.einsum("tji,tj->ti", rot, earth)
    lat = np.degrees(np.arcsin(fixed[:, 2] / np.linalg.norm(fixed, axis=1)))
    lon = np.degrees(np.arctan2(fixed[:, 1], fixed[:, 0]))
    assert 4.0 < np.abs(lon).max() < 8.5  # libration in longitude
    assert 5.5 < np.abs(lat).max() < 7.0  # libration in latitude


def test_site_velocity_is_the_derivative_of_its_position(et0):
    points = [(-85.0, 0.0), (0.0, 90.0), (30.0, 200.0), (-90.0, 0.0)]
    times = et0 + np.array([0.0, 1e6])
    h = 10.0
    r, v = _site_states(points, times)
    ahead, behind = (_site_states(points, times + s * h)[0] for s in (1, -1))
    np.testing.assert_allclose((ahead - behind) / (2 * h), v, atol=1e-9)
    np.testing.assert_allclose(np.linalg.norm(r, axis=2), MOON_RADIUS_KM)
    lat, lon = lat_lon_deg(r[:, 2], times)
    np.testing.assert_allclose(lat, 30.0)
    np.testing.assert_allclose(lon % 360, 200.0)
