import json
from pathlib import Path

import numpy as np
import pytest
import yaml

import isl_performance as isl
import network_performance as net
from constants import LUNAR_DAY_SECONDS
from dte_performance import DteSettings
from ephemeris import MOON_MU_KM3_S2, _kepler_states, get_states, grid_steps, time_grid, utc_to_et
from isl_performance import SatSatVisibilityOpts, compute_sat_sat_visibility
from main import _compute_timesteps
from roi_coverage import CoverageConfig, simulate_visible_ephemerides_roi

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
        epoch="2024-01-01T00:00:00",
    )
    return CoverageConfig(**{**base, **changes})


PAIR = [sat(name="a"), sat(name="b", nu=60)]


def test_isl_key_covers_every_geometry_input(monkeypatch):
    a, b = PAIR
    keys = [
        net._isl_cache_key(PAIR, cov()),
        net._isl_cache_key([a, sat(name="b", nu=61)], cov()),
        net._isl_cache_key([a, sat(name="b", nu=60, argp=1)], cov()),
        net._isl_cache_key([a, sat(name="b", nu=60, raan=1)], cov()),
        net._isl_cache_key([a, sat(name="b", nu=60, e=0.002)], cov()),
        net._isl_cache_key([a, sat(name="b", nu=60, alt=501)], cov()),
        net._isl_cache_key([a, sat(name="b", nu=60, inc=86)], cov()),
        net._isl_cache_key([a, sat(name="c", nu=60)], cov()),
        net._isl_cache_key([b, a], cov()),
        net._isl_cache_key(PAIR, cov(epoch="2024-01-01T00:00:01")),
        net._isl_cache_key(PAIR, cov(step_s=200.4)),
        net._isl_cache_key(PAIR, cov(duration_lunar_days=0.0101)),
    ]
    for constant in ("GEOMETRY_VERSION", "MOON_RADIUS_KM", "MOON_MU_KM3_S2"):
        with monkeypatch.context() as m:
            m.setattr(net, constant, 1.0)
            keys.append(net._isl_cache_key(PAIR, cov()))
    assert len(set(keys)) == len(keys)


def test_isl_key_ignores_payload_and_site():
    loaded = [dict(s, spacecraft_id="OTHER", meta={"dte_comms": "x"}) for s in PAIR]
    key = net._isl_cache_key(PAIR, cov())
    assert net._isl_cache_key(loaded, cov()) == key
    assert net._isl_cache_key(PAIR, cov(site_lat_deg=10.0, emin_deg=0.0)) == key


def count_exports(monkeypatch):
    calls = []
    real = net.export_isl_primitives

    def export(**kwargs):
        calls.append(1)
        return real(**kwargs)

    monkeypatch.setattr(net, "export_isl_primitives", export)
    return calls


def test_isl_cache_reuses_good_files_and_replaces_bad_ones(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    calls = count_exports(monkeypatch)
    feasible, range_km, meta = net._ensure_isl_npz(PAIR, cov())
    cached = net._ensure_isl_npz(PAIR, cov())
    assert len(calls) == 1 and meta["sat_ids"] == ["a", "b"]
    np.testing.assert_array_equal(cached[0], feasible)
    np.testing.assert_array_equal(cached[1], range_km)
    assert cached[2] == meta

    path = net._isl_npz_path_for(net._isl_cache_key(PAIR, cov()))
    good = path.read_bytes()
    with np.load(path) as z:
        arrays = dict(z)
    for blob in [b"", b"not a zip", good[: len(good) // 2]]:
        path.write_bytes(blob)
        again, _, _ = net._ensure_isl_npz(PAIR, cov())
        np.testing.assert_array_equal(again, feasible)
        assert net._load_isl_npz(path, meta["cache_key"]) is not None  # repaired on disk
    # A valid file made from other inputs must not be trusted either
    arrays["meta_json"] = np.array(json.dumps({**meta, "cache_key": "other"}))
    np.savez_compressed(path, **arrays)
    net._ensure_isl_npz(PAIR, cov())
    assert len(calls) == 5


def test_isl_result_survives_the_file_vanishing_after_the_write(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    real = isl.os.replace

    def replace_then_delete(src, dst):
        real(src, dst)
        isl.os.remove(dst)

    monkeypatch.setattr(isl.os, "replace", replace_then_delete)
    feasible, range_km, meta = net._ensure_isl_npz(PAIR, cov())
    assert feasible.shape == range_km.shape == (cov().n_steps, 2, 2)


def test_threads_can_write_the_same_isl_file(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    temp_names = []
    real = isl.os.replace
    monkeypatch.setattr(
        isl.os, "replace", lambda a, b: (temp_names.append(a), real(a, b))
    )
    for _ in range(2):
        isl.export_isl_primitives(PAIR, cov(), "same.npz")
    assert len(set(temp_names)) == 2
    assert not list(tmp_path.glob("*.tmp*"))


def test_duplicate_names_are_rejected():
    twins = [sat(name="a"), sat(name="a", nu=60)]
    with pytest.raises(ValueError, match="Duplicate satellite names"):
        net._isl_cache_key(twins, cov())


# ---------- epoch and time grid ----------

CONFIG = "configurations/simple_lunar_config.yaml"


def test_grid_length_is_exact_for_awkward_steps():
    # 0.1 * 3 / 0.1 is 3.0000000000000004, and arange(0, n*step, step) can gain a point
    assert grid_steps(0.1 * 3, 0.1) == 3
    assert grid_steps(1000.0, 300.0) == 4
    assert grid_steps(10.0, 200.0) == 1
    for step in (0.1, 0.3, 7.7, 200.4):
        for n in (1, 3, 1000, 11803):
            t = time_grid(n * step, step)
            assert len(t) == n and t[-1] == (n - 1) * step


def test_every_module_uses_the_same_grid():
    cfg = cov(duration_lunar_days=0.0123, step_s=133.3)
    vis, times, meta = simulate_visible_ephemerides_roi(PAIR, cfg)
    opts = SatSatVisibilityOpts(materialize=True)
    (feasible, _, _), t_isl, meta_isl = compute_sat_sat_visibility(PAIR, cfg, opts=opts)
    n = _compute_timesteps(cfg)
    assert len(vis[0]) == len(times) == len(t_isl) == len(feasible) == n
    assert times[0].isot == "2024-01-01T00:00:00.000"
    assert meta_isl["epoch_iso"] == "2024-01-01T00:00:00"


def test_utc_epoch_becomes_the_right_ephemeris_time():
    # 8765.5 days from J2000 (2000-01-01 12:00), plus TDB - UTC = 37 + 32.184 s in 2024.
    # The periodic part of TDB stays under 2 ms.
    assert utc_to_et("2024-01-01T00:00:00") == pytest.approx(8765.5 * 86400 + 69.184, abs=2e-3)


def test_equivalent_epochs_are_the_same_epoch():
    assert cov(epoch="2024-01-01T05:00:00+05:00") == cov(epoch="2024-01-01T00:00:00Z") == cov()
    assert cov(epoch=yaml.safe_load("2024-01-01")) == cov()
    for bad in ("soon", 2024, True):
        with pytest.raises(ValueError, match="epoch"):
            cov(epoch=bad)


def test_config_errors_are_clear(tmp_path):
    good = yaml.safe_load(Path(CONFIG).read_text())
    path = tmp_path / "c.yaml"

    def write(section, key, value):
        raw = json.loads(json.dumps(good))
        raw[section][key] = value
        path.write_text(yaml.safe_dump(raw))

    for key in ("epoch", "duration_lunar_days", "steps_lunar_days", "step_s", "duration_sols"):
        write("dte_settings", key, 1)
        for loader in (CoverageConfig, DteSettings):
            with pytest.raises(ValueError, match=f"Remove .*{key}.* from dte_settings"):
                loader.from_yaml(path)
    for key in ("steps_lunar_days", "duration_sols", "time_step_s", "epoch_utc"):
        write("sim_settings", key, 1)
        with pytest.raises(ValueError, match=f"Unknown sim_settings time keys.*{key}"):
            CoverageConfig.from_yaml(path)
    write("sim_settings", "epoch", None)
    with pytest.raises(ValueError, match="Missing required sim_settings keys.*epoch"):
        CoverageConfig.from_yaml(path)
    write("sim_settings", "step_s", 0)
    with pytest.raises(ValueError, match="step_s must be > 0"):
        CoverageConfig.from_yaml(path)
