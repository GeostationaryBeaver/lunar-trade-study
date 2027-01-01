import numpy as np
import pytest
import yaml
import spiceypy as sp

from constants import LUNAR_DAY_SECONDS, MOON_RADIUS_KM
from dte_performance import _earth_positions_km, _earth_visibility, earth_visibility_mask
from pnt_performance import _covariance_ENU
from ephemeris import get_states, moon_fixed_to_j2000, utc_to_et
from roi_coverage import (
    CoverageConfig,
    _direct_geodesic,
    _site_states,
    roi_user_points,
    simulate_visible_ephemerides_roi,
)
from test_links import CONFIG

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


def cov(**changes):
    base = dict(
        emin_deg=15.0,
        duration_lunar_days=0.02,
        step_s=200.0,
        site_lat_deg=-85.0,
        site_lon_deg_e=0.0,
        ROI=500.0,
        epoch=EPOCH,
    )
    return CoverageConfig(**{**base, **changes})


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
    r, v, _ = _site_states(points, times)
    ahead, behind = (_site_states(points, times + s * h)[0] for s in (1, -1))
    np.testing.assert_allclose((ahead - behind) / (2 * h), v, atol=1e-9)
    np.testing.assert_allclose(np.linalg.norm(r, axis=2), MOON_RADIUS_KM)
    lat, lon = lat_lon_deg(r[:, 2], times)
    np.testing.assert_allclose(lat, 30.0)
    np.testing.assert_allclose(lon % 360, 200.0)


# ---------- local axes ----------

SITES = [(-85.0, 0.0), (-90.0, 0.0), (90.0, 30.0), (0.0, 180.0), (40.0, 250.0)]


def test_local_axes_follow_the_site(et0):
    times = et0 + np.linspace(0, LUNAR_DAY_SECONDS, 50)
    r, _, enu = _site_states(SITES, times)
    east, north, up = enu[:, :, 0], enu[:, :, 1], enu[:, :, 2]
    np.testing.assert_allclose(up, r / MOON_RADIUS_KM, atol=1e-12)
    np.testing.assert_allclose(enu @ enu.transpose(0, 1, 3, 2), np.broadcast_to(np.eye(3), enu.shape), atol=1e-12)
    np.testing.assert_allclose(np.cross(east, north), up, atol=1e-12)
    pole = np.array([sp.pxform("IAU_MOON", "J2000", et)[:, 2] for et in times])
    np.testing.assert_allclose(np.einsum("tuk,tk->tu", east, pole), 0.0, atol=1e-12)
    assert np.all(np.einsum("tuk,tk->tu", north, pole) > -1e-12)


@pytest.mark.parametrize("lat", [-90.0, 90.0])
def test_perimeter_points_are_120_deg_apart_at_a_pole(lat):
    pts = roi_user_points(cov(site_lat_deg=lat, site_lon_deg_e=10.0))[1:]
    lats, lons = np.array(pts).T
    np.testing.assert_allclose(np.abs(lats), 90 - np.degrees(500 / MOON_RADIUS_KM))
    gaps = np.diff(np.sort(lons % 360))
    np.testing.assert_allclose(gaps, 120.0)
    vis, _, _ = simulate_visible_ephemerides_roi([sat(inc=90)], cov(site_lat_deg=lat))
    entries = [e for user in vis for step in user for e in step]
    assert entries and all(np.isfinite([e["az_deg"], e["elev_deg"]]).all() for e in entries)


def test_geodesic_known_answers():
    quarter = MOON_RADIUS_KM * np.pi / 2
    assert _direct_geodesic(0, 0, 90, quarter, MOON_RADIUS_KM) == pytest.approx((0, 90))
    assert _direct_geodesic(0, 0, 0, quarter / 2, MOON_RADIUS_KM) == pytest.approx((45, 0))
    lat, lon = _direct_geodesic(-85, 0, 120, 500, MOON_RADIUS_KM)
    # spherical law of cosines, and the sine rule for the longitude
    ang = 500 / MOON_RADIUS_KM
    s = np.sin(np.radians(-85)) * np.cos(ang) + np.cos(np.radians(-85)) * np.sin(ang) * np.cos(np.radians(120))
    assert np.sin(np.radians(lat)) == pytest.approx(s)
    assert np.sin(np.radians(lon)) == pytest.approx(np.sin(np.radians(120)) * np.sin(ang) / np.cos(np.radians(lat)))


def test_azimuth_is_clockwise_from_lunar_north():
    # Equatorial orbit seen from a site north of it: always to the south, moving west to east
    vis, _, _ = simulate_visible_ephemerides_roi(
        [sat(inc=0, alt=2000)], cov(site_lat_deg=20.0, emin_deg=5.0, step_s=60.0, ROI=0.0)
    )
    az = [step[0]["az_deg"] for step in vis[0] if step]
    assert az and min(az) > 90 and max(az) < 270
    assert np.median(np.diff(az)) < 0  # from west (270) toward east (90)


# ---------- Earth visibility ----------

EARTH = np.array([[384400.0, 0.0, 0.0]])


def one(r_sat, emin=0.0):
    visible, rng = _earth_visibility(np.array([[r_sat]], float), EARTH, MOON_RADIUS_KM, emin)
    return bool(visible[0, 0]), float(rng[0, 0])


def test_70000_km_case_worked_by_hand():
    # Side-on: Pythagoras gives the range, not the Moon-Earth distance
    assert one([0, 70000, 0]) == (True, pytest.approx(390721.59, abs=0.01))
    # Near and far apolune: 384400 -/+ 70000
    assert one([70000, 0, 0]) == (True, pytest.approx(314400.0))
    assert one([-70000, 0, 0]) == (False, pytest.approx(454400.0))
    # The shadow is a cone from Earth touching the Moon: asin(1737.4/384400) = 0.25897 deg,
    # so 70000 km behind the Moon its radius is 454400 * tan(0.25897 deg) = 2053.8 km.
    assert not one([-70000, 2050, 0])[0]
    assert one([-70000, 2058, 0])[0]
    # A parallel-ray test would have a 1737.4 km radius shadow and call this visible
    assert not one([-70000, 1900, 0])[0]
    # Unused with _los_mask_spherical, which is commented out in dte_performance.py:
    # old = _los_mask_spherical(np.array([[-70000.0, 1900, 0]]), np.array([1.0, 0, 0]), MOON_RADIUS_KM, 0.0)
    # assert old[0]


def test_margin_is_an_angle_above_the_limb():
    # Side-on at 70000 km: Earth is 79.68 deg from nadir and the limb 1.42 deg, so 78.26 deg
    margin = np.degrees(np.arctan2(384400, 70000) - np.arcsin(MOON_RADIUS_KM / 70000))
    assert margin == pytest.approx(78.26, abs=0.01)
    assert one([0, 70000, 0], emin=margin - 1e-9)[0]
    assert not one([0, 70000, 0], emin=margin + 1e-9)[0]
    for y in (2050, 2058):
        assert one([-70000, y, 0], emin=-30)[0] == one([-70000, y, 0], emin=0)[0]


def test_matches_a_direct_segment_sphere_test():
    rng = np.random.default_rng(0)
    d = rng.normal(size=(20000, 3)) * [1, 0.3, 0.3]
    r = d / np.linalg.norm(d, axis=1, keepdims=True) * rng.uniform(1740, 90000, (20000, 1))
    seg = EARTH[0] - r
    t = np.clip(-np.sum(r * seg, axis=1) / np.sum(seg**2, axis=1), 0, 1)
    clear = np.linalg.norm(r + t[:, None] * seg, axis=1) > MOON_RADIUS_KM
    visible, _ = _earth_visibility(r[None], EARTH, MOON_RADIUS_KM, 0.0)
    np.testing.assert_array_equal(visible[0], clear)
    assert 0 < (~clear).sum() < len(clear)


def test_near_side_sees_earth_and_far_side_does_not():
    cfg = cov(duration_lunar_days=1e-6)  # the epoch only
    lons = {"near": 0.0, "far": 180.0}
    sats = [sat(inc=0, raan=lon, name=name) for name, lon in lons.items()]
    assert earth_visibility_mask(sats, cfg, 0.0).tolist() == [[True, False]]


# Unused with _los_mask_spherical, which is commented out in dte_performance.py:
# def test_low_orbit_nearly_agrees_with_parallel_rays(et0):
#     cfg = cov(duration_lunar_days=1.0, step_s=600.0)
#     sats = [sat(raan=60 * k, nu=72 * k, name=str(k)) for k in range(5)]
#     _, times, _ = cfg.time_grid()
#     r, _ = get_states(sats, times, epoch_et=times[0])
#     earth = _earth_positions_km(times)
#     old = np.array(
#         [_los_mask_spherical(a, b / np.linalg.norm(b), MOON_RADIUS_KM, 0.0) for a, b in zip(r, earth)]
#     )
#     new = earth_visibility_mask(sats, cfg, 0.0)
#     assert new.shape == old.shape == (cfg.n_steps, 5)
#     assert 0 < np.mean(new != old) < 0.005


# ---------- PNT with too little geometry ----------


def los(az, el):
    az, el = np.radians([az, el])
    return np.array([np.sin(az) * np.cos(el), np.cos(az) * np.cos(el), np.sin(el)])


@pytest.mark.parametrize("sigma_range", [1e-3, 10.0, 1e4])
@pytest.mark.parametrize("sigma_up", [1e-2, 10.0, 1e4])
def test_no_fix_when_satellites_share_a_vertical_plane(sigma_range, sigma_up):
    for sky in (
        [(0, 45), (0, 45)],
        [(37, 50), (37, 50)],
        [(37, 50), (37, 20)],
        [(37, 50), (217, 20), (37, 80)],
        [(0, 90), (0, 90)],
    ):
        s2d, s3d, n = _covariance_ENU([los(*p) for p in sky], sigma_range, sigma_up)
        assert (s2d, s3d, n) == (1e6, 1e6, len(sky))


def test_weak_but_real_geometry_still_gives_a_fix():
    # Low satellites 90 deg apart in azimuth: horizontal error is sqrt(2) * sigma
    s2d, _, _ = _covariance_ENU([los(0, 0), los(90, 0)], 10.0, 10.0)
    assert s2d == pytest.approx(10 * np.sqrt(2))
    # 0.1 deg apart: about sqrt(2) * sigma / angle
    s2d, _, _ = _covariance_ENU([los(0, 0), los(0.1, 0)], 10.0, 10.0)
    assert s2d == pytest.approx(10 * np.sqrt(2) / np.radians(0.1), rel=1e-3)


def test_a_weak_fix_never_reports_worse_than_no_fix():
    # 1e-5 rad apart in azimuth: the true error is about 1.4e6 m
    s2d, s3d, _ = _covariance_ENU([los(0, 0), los(np.degrees(1e-5), 0)], 10.0, 10.0)
    assert (s2d, s3d) == (1e6, 1e6)
    s2d, _, _ = _covariance_ENU([los(0, 0), los(np.degrees(1e-4), 0)], 10.0, 10.0)
    assert s2d == pytest.approx(10 * np.sqrt(2) / 1e-4, rel=1e-3)


@pytest.mark.parametrize("km", [0.0, 50.0, 500.0])
def test_user_radius_comes_from_the_config(tmp_path, km):
    raw = yaml.safe_load(CONFIG.read_text())
    raw["sim_settings"]["ROI"] = km
    path = tmp_path / "c.yaml"
    path.write_text(yaml.safe_dump(raw))
    lat, lon = np.radians(roi_user_points(CoverageConfig.from_yaml(str(path)))).T
    up = np.column_stack([np.cos(lat) * np.cos(lon), np.cos(lat) * np.sin(lon), np.sin(lat)])
    chord = np.linalg.norm(up[1:] - up[0], axis=1)
    np.testing.assert_allclose(2 * np.arcsin(chord / 2) * MOON_RADIUS_KM, km, atol=1e-6)
