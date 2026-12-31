import json
from pathlib import Path

import numpy as np
import pytest

import network_performance as net
from constants import LUNAR_DAY_SECONDS
from ephemeris import MOON_MU_KM3_S2, _kepler_states, get_states
from roi_coverage import CoverageConfig

REFERENCE = json.loads(
    (Path(__file__).parent / "data" / "kepler_reference_states.json").read_text()
)


def sat(alt=500.0, e=0.001, inc=85.0, raan=0.0, argp=0.0, nu=0.0, name="s0"):
    return {
        "name": name,
        "altitude_km": alt,
        "eccentricity": e,
        "inclination_deg": inc,
        "raan_deg": raan,
        "arg_perigee_deg": argp,
        "true_anomaly_deg": nu,
    }


# ---------- propagation ----------


@pytest.mark.parametrize("ref", REFERENCE)
def test_matches_stored_poliastro_states(ref):
    r, v = _kepler_states([ref["sat"]], np.array([ref["t"]]))
    assert np.linalg.norm(r[0, 0] - ref["r"]) < 1e-3  # km
    assert np.linalg.norm(v[0, 0] - ref["v"]) < 1e-6  # km/s


@pytest.mark.parametrize("e", [0.0, 0.001, 0.6, 0.95, 0.999])
def test_obeys_equation_of_motion_and_conserves_energy(e):
    alt = 5000.0 / (1 - e)
    s = [sat(alt=alt, e=e, argp=40, nu=170, raan=20)]
    h = 0.5
    t = np.linspace(0, LUNAR_DAY_SECONDS, 200)
    r0, v0 = _kepler_states(s, t - h)
    r, v = _kepler_states(s, t)
    r1, v1 = _kepler_states(s, t + h)
    rn = np.linalg.norm(r, axis=2, keepdims=True)
    accel = -MOON_MU_KM3_S2 * r / rn**3
    np.testing.assert_allclose((r1 - r0) / (2 * h), v, atol=1e-6, rtol=1e-5)
    np.testing.assert_allclose((v1 - v0) / (2 * h), accel, atol=1e-8, rtol=1e-5)
    energy = 0.5 * np.sum(v**2, axis=2) - MOON_MU_KM3_S2 / rn[..., 0]
    np.testing.assert_allclose(energy, -MOON_MU_KM3_S2 / (2 * (1737.4 + alt)), rtol=1e-9)


def test_shape_dtype_and_element_epoch():
    times = 1e8 + np.arange(50) * 200.0
    r, v = get_states([sat(), sat(raan=90, name="s1")], times, epoch_et=times[0])
    assert r.shape == v.shape == (50, 2, 3)
    assert r.dtype == v.dtype == np.float64
    part, _ = get_states([sat(), sat(raan=90, name="s1")], times[20:30], epoch_et=times[0])
    np.testing.assert_array_equal(part, r[20:30])


@pytest.mark.parametrize("bad", [dict(e=1.0), dict(e=-0.1), dict(alt=-2000.0), dict(nu=float("nan"))])
def test_rejects_unusable_elements(bad):
    with pytest.raises(ValueError):
        get_states([sat(**bad)], np.array([0.0]))


# ---------- persistent ISL cache ----------


def cov(**changes):
    base = dict(
        emin_deg=15.0,
        duration_lunar_days=0.01,
        step_s=200.0,
        site_lat_deg=-85.0,
        site_lon_deg_e=0.0,
        ROI=500.0,
    )
    return CoverageConfig(**{**base, **changes})


PAIR = [sat(name="a"), sat(name="b", nu=60)]


def test_isl_key_covers_every_geometry_input():
    a, b = PAIR
    keys = [
        net._isl_cache_key(PAIR, cov()),
        net._isl_cache_key([a, sat(name="b", nu=61)], cov()),
        net._isl_cache_key([a, sat(name="b", nu=60, argp=1)], cov()),
        net._isl_cache_key([a, sat(name="b", nu=60, raan=1)], cov()),
        net._isl_cache_key([a, sat(name="c", nu=60)], cov()),
        net._isl_cache_key([b, a], cov()),
        net._isl_cache_key(PAIR, cov(step_s=200.4)),
        net._isl_cache_key(PAIR, cov(duration_lunar_days=0.0101)),
    ]
    assert len(set(keys)) == len(keys)


def test_isl_key_ignores_payload_and_site():
    loaded = [dict(s, spacecraft_id="OTHER", meta={"dte_comms": "x"}) for s in PAIR]
    key = net._isl_cache_key(PAIR, cov())
    assert net._isl_cache_key(loaded, cov()) == key
    assert net._isl_cache_key(PAIR, cov(site_lat_deg=10.0, emin_deg=0.0)) == key


def test_isl_cache_reuses_good_files_and_replaces_bad_ones(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    calls = []
    real = net.export_isl_primitives
    monkeypatch.setattr(
        net, "export_isl_primitives", lambda **k: (calls.append(1), real(**k))
    )
    feasible, range_km, meta = net._ensure_isl_npz(PAIR, cov())
    net._ensure_isl_npz(PAIR, cov())
    assert len(calls) == 1 and meta["sat_ids"] == ["a", "b"]

    path = net._isl_npz_path_for(net._isl_cache_key(PAIR, cov()))
    good = path.read_bytes()
    damaged = [b"", b"not a zip", good[: len(good) // 2]]
    with np.load(path) as z:
        arrays = dict(z)
    for blob in damaged:
        path.write_bytes(blob)
        again, _, _ = net._ensure_isl_npz(PAIR, cov())
        np.testing.assert_array_equal(again, feasible)
    # A valid file made from other inputs must not be trusted either
    arrays["meta_json"] = np.array(json.dumps({**meta, "cache_key": "other"}))
    np.savez_compressed(path, **arrays)
    net._ensure_isl_npz(PAIR, cov())
    assert len(calls) == 5


def test_duplicate_names_are_rejected():
    twins = [sat(name="a"), sat(name="a", nu=60)]
    with pytest.raises(ValueError, match="Duplicate satellite names"):
        net._isl_cache_key(twins, cov())
