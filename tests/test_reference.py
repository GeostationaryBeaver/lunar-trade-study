"""
End-to-end checks against values computed without this repository's code.

tests/data/geometry_reference.npz was made independently from SPICE's own two-body
propagator (conics), spherical trigonometry and ray/sphere intercepts. It holds 16
instants, 150000 s apart, for the constellation in simple_lunar_config.yaml plus
three other orbits, seen from the site at 85 deg S with a 500 km ROI.
"""

from pathlib import Path

import numpy as np
import pytest
import yaml

import cost
import dte_performance as dte
import main
from constants import LUNAR_DAY_SECONDS, MOON_RADIUS_KM
from constellation import Constellation, Plane, Shell, Spacecraft
from ephemeris import get_states
from orbits import KeplerOrbit, true_anomaly_to_phase
from isl_performance import SatSatVisibilityOpts, compute_sat_sat_visibility
import power
from pnt_performance import run_pnt_for_constellation
from roi_coverage import CoverageConfig, simulate_visible_ephemerides_roi

with np.load(Path(__file__).parent / "data" / "geometry_reference.npz") as z:
    REF = dict(z)

SC = {"id": "SC", "dte_comms": "ka_lunar_dte", "pnt_payload": "gnss_10m"}
RAW = {"spacecraft": [SC]}


def cov(emin_deg=15.0):
    return CoverageConfig(
        emin_deg=emin_deg,
        duration_lunar_days=2.3e6 / LUNAR_DAY_SECONDS,  # 15.3 steps, so 16 samples
        step_s=150000.0,
        site_lat_deg=-85.0,
        site_lon_deg_e=0.0,
        ROI=500.0,
        epoch="2024-01-01T00:00:00",
    )


def shell(name, altitude_km, eccentricity, inclination_deg, raan_deg, arg_perigee_deg, true_anomaly_deg, planes=1, per_plane=1):
    """Planes 360/planes apart; each one's satellites start that much further along too."""
    step = 360.0 / planes
    layout = tuple(
        Plane(k * step, tuple(
            true_anomaly_to_phase(true_anomaly_deg + k * step + 360.0 * j / per_plane, eccentricity)
            for j in range(per_plane)))
        for k in range(planes)
    )
    elements = KeplerOrbit(name, MOON_RADIUS_KM + altitude_km, eccentricity, inclination_deg, raan_deg, arg_perigee_deg)
    return Shell(name, elements, layout, "SC")


def constellation(*shells):
    return Constellation(
        shells=[shell(**s) for s in shells],
        spacecraft_catalog=[Spacecraft("SC", meta={k: v for k, v in SC.items() if k != "id"})],
    )


def orbit(name, alt, e, inc, raan=0.0, argp=0.0, nu=0.0, **layout):
    return dict(
        name=name, altitude_km=alt, eccentricity=e, inclination_deg=inc,
        raan_deg=raan, arg_perigee_deg=argp, true_anomaly_deg=nu, **layout,
    )


WALKER = orbit("W", 500, 0.001, 85, planes=3, per_plane=5)
# The order of the columns in the reference Earth-visibility arrays
FLEET = constellation(
    WALKER,
    orbit("near_halo_like", 35000, 0.9, 90, 0, 90, 180),
    orbit("elliptic_e07", 8000, 0.7, 57, 120, 270, 180),
    orbit("llo_polar", 100, 0.0, 90, 30, 0, 45),
)


# ---------- states ----------


def test_states_match_spice_conics():
    names = REF["names"].tolist()
    orbits = {
        "config_like": orbit("a", 500, 0.001, 85),
        "elliptic_e07": orbit("b", 8000, 0.7, 57, 120, 270, 180),
        "wrap_725": orbit("c", 1500, 0.1, 60, 725, 400, 500),
        "retro_ecc": orbit("d", 3000, 0.3, 180, 70, 80, 90),
    }
    _, times_et, epoch_et = cov().time_grid()
    r, v = get_states(list(orbits.values()), times_et, epoch_et)
    cols = [names.index(n) for n in orbits]
    np.testing.assert_allclose(r, REF["states_r"][:, cols], rtol=0, atol=1e-5)
    np.testing.assert_allclose(v, REF["states_v"][:, cols], rtol=0, atol=1e-8)


# ---------- coverage ----------


@pytest.mark.parametrize("emin", [0.0, 15.0, 22.0, 30.0, 45.0])
def test_coverage_geometry(emin):
    sats = constellation(WALKER).to_satellite_dicts()
    vis, _, meta = simulate_visible_ephemerides_roi(sats, cov(emin))
    column = {s["name"]: j for j, s in enumerate(sats)}
    found = np.zeros_like(REF["elev_deg"], dtype=bool)
    for u, steps in enumerate(vis):
        for t, entries in enumerate(steps):
            for e in entries:
                j = column[e["sat_id"]]
                found[u, t, j] = True
                assert e["elev_deg"] == pytest.approx(REF["elev_deg"][u, t, j], abs=1e-6)
                assert e["rho_km"] == pytest.approx(REF["rho_km"][u, t, j], abs=2e-5)
                assert e["rho_dot_km_s"] == pytest.approx(REF["rho_dot_km_s"][u, t, j], abs=1e-7)
                turn = (e["az_deg"] - REF["az_deg"][u, t, j] + 180) % 360 - 180
                assert abs(turn) < 1e-4
                # Sine rule in the triangle Moon centre - site - satellite
                sine = MOON_RADIUS_KM * np.cos(np.radians(e["elev_deg"])) / np.linalg.norm(REF["walker_r"][t, j])
                assert e["off_nadir_deg"] == pytest.approx(np.degrees(np.arcsin(sine)), abs=1e-4)
    np.testing.assert_array_equal(found, REF["elev_deg"] >= emin)


# ---------- PNT ----------


def test_pnt_error_per_user_and_time():
    m = run_pnt_for_constellation(constellation(WALKER), RAW, cov(), threshold_m=10.0)
    got = m.sigma2d_samples_m.reshape(REF["sigma2d_m"].shape)
    tolerance = np.maximum(1e-6, 1e-14 * REF["sigma2d_cond"]) * REF["sigma2d_m"]
    assert np.all(np.abs(got - REF["sigma2d_m"]) <= tolerance)


def test_failed_pnt_payloads_are_not_used():
    constel = constellation(WALKER)
    names = [s["name"] for s in constel.to_satellite_dicts()]
    raw = {**RAW, "satellite_overrides": {n: {"pnt_payload": "none"} for n in names[1:]}}
    m = run_pnt_for_constellation(constel, raw, cov(), threshold_m=10.0)
    assert np.all(m.sigma2d_samples_m == 1e6)  # one satellite can never give a fix
    seen = 100.0 * np.mean(REF["elev_deg"][:, :, 0] >= 15.0)
    assert (m.n1_pct, m.n0_pct) == pytest.approx((seen, 100.0 - seen))


# ---------- ISL ----------


def test_isl_line_of_sight_and_range():
    opts = SatSatVisibilityOpts(materialize=True)
    sats = constellation(WALKER).to_satellite_dicts()
    (feasible, range_km, _), _, _ = compute_sat_sat_visibility(sats, cov(), opts=opts)
    np.testing.assert_array_equal(feasible, REF["isl_feasible"])
    r = REF["walker_r"]
    expected = np.linalg.norm(r[:, :, None] - r[:, None, :], axis=3)
    np.testing.assert_allclose(range_km, expected, rtol=0, atol=2e-5)


# ---------- DTE ----------


def test_earth_position_includes_light_time_and_aberration():
    _, times_et, _ = cov().time_grid()
    np.testing.assert_allclose(dte._earth_positions_km(times_et), REF["r_earth"], rtol=0, atol=1e-3)


@pytest.mark.parametrize("emin", [-5.0, 0.0, 5.0, 30.0])
def test_dte_uses_each_satellites_own_visibility_and_range(monkeypatch, emin):
    # With "rate" = range, each selection rule returns a sum or maximum of known ranges
    monkeypatch.setattr(
        dte, "estimate_data_rate", lambda distance_m, p: {"data_rate_bps": distance_m * 1e3}
    )
    visible = REF["earth_margin_deg"] >= max(emin, 0.0)
    ranges = np.where(visible, REF["earth_range_km"], 0.0)
    for rule, expected in (
        ("sum", ranges.sum(axis=1)),
        ("per_sat", ranges.sum(axis=1)),
        ("best_link", ranges.max(axis=1)),
    ):
        settings = dte.DteSettings(emin, rule, [], 10.0)
        m = dte.run_dte_for_constellation(FLEET, RAW, cov(), settings)
        np.testing.assert_allclose(m.samples_mbps, expected, rtol=0, atol=2e-3)

    # One surviving DTE payload: the result is that satellite's own range
    names = [s["name"] for s in FLEET.to_satellite_dicts()]
    for j in (0, 7, 17):
        dead = {n: {"dte_comms": "none"} for k, n in enumerate(names) if k != j}
        m = dte.run_dte_for_constellation(FLEET, {**RAW, "satellite_overrides": dead}, cov(), settings)
        np.testing.assert_allclose(m.samples_mbps, ranges[:, j], rtol=0, atol=1e-4)


@pytest.mark.parametrize("emin", [0.0, 5.0, 30.0])
def test_earth_visibility_mask_columns(emin):
    mask = dte.earth_visibility_mask(FLEET.to_satellite_dicts(), cov(), emin)
    np.testing.assert_array_equal(mask, REF["earth_margin_deg"] >= emin)


# ---------- duty factors ----------


def test_proximity_duty_factor_averages_over_every_satellite(monkeypatch):
    # At this mask some satellites are never seen; they must still count, as 0
    seen = (REF["elev_deg"] >= 45.0).any(axis=0).mean(axis=0)  # per satellite
    assert np.any(seen == 0) and np.any(seen > 0)
    f = power.compute_proximity_visibility_per_shell_for_constellation(constellation(WALKER), cov(45.0))
    assert f == {"W": pytest.approx(seen.mean())}


def test_dte_duty_factors_belong_to_the_right_satellites():
    f = dte.compute_dte_visibility_fractions(FLEET, cov(), dte.DteSettings(30.0, "sum", [], 10.0))
    names = [s["name"] for s in FLEET.to_satellite_dicts()]
    expected = (REF["earth_margin_deg"] >= 30.0).mean(axis=0)
    assert f == pytest.approx(dict(zip(names, expected)))


@pytest.mark.parametrize("module", [main, power, cost])
def test_sweeps_use_each_constellations_own_dte_duty_factor(module, monkeypatch, tmp_path):
    raw = yaml.safe_load(Path("configurations/simple_lunar_config.yaml").read_text())
    raw["mode"] = "sweep"
    raw["sim_settings"]["duration_lunar_days"] = 0.05
    raw["orbits"]["low_polar"]["sma_km"] = [2237.4, 21737.4]
    del raw["shells"][0]["planes"]
    raw["shells"][0]["phases"] = [0, 0.5]
    path = tmp_path / "sweep.yaml"
    path.write_text(yaml.safe_dump(raw))

    driver = {
        main: "run_monte_carlo_for_constellation",
        power: "run_power_for_constellation",
        cost: "run_cost_for_constellation",
    }[module]
    used = []

    class Done(Exception):
        pass

    def record(**kwargs):
        used.append((kwargs["constel"].shells[0].orbit.sma_km, kwargs["f_dte_by_sat"]))
        if len(used) == 2:
            raise Done
        return real(**kwargs)

    real = getattr(module, driver)
    monkeypatch.setattr(module, driver, record)
    monkeypatch.setattr("sys.argv", ["prog", str(path)])
    if module is main:  # main writes its CSV and ISL cache under the working directory
        monkeypatch.chdir(tmp_path)
    with pytest.raises(Done):
        module.main()

    # The Moon hides a much smaller part of the sky from 20000 km than from 500 km
    assert [alt for alt, _ in used] == [2237.4, 21737.4]
    low, high = (np.mean(list(f.values())) for _, f in used)
    assert low < 0.95 < high


@pytest.mark.parametrize("module", [main, power, cost])
def test_a_failed_dte_duty_factor_stops_the_run(module, monkeypatch, tmp_path):
    def fail(*args):
        raise ValueError("no Earth position")

    config = Path("configurations/simple_lunar_config.yaml").resolve()
    monkeypatch.setattr(module, "compute_dte_visibility_fractions", fail)
    monkeypatch.setattr("sys.argv", ["prog", str(config)])
    monkeypatch.chdir(tmp_path)
    # main wraps the error to add the constellation
    with pytest.raises((ValueError, RuntimeError), match="no Earth position"):
        module.main()


def test_average_power_weights_shells_by_their_satellites(monkeypatch):
    """One type on a shell of 1 and a shell of 3: the duty factor is the mean over satellites."""
    constel = constellation(orbit("a", 500, 0.0, 90), orbit("b", 900, 0.0, 90, per_plane=3))
    monkeypatch.setattr(power, "compute_proximity_visibility_per_shell_for_constellation", lambda *a: {"a": 1.0, "b": 0.2})
    monkeypatch.setattr(power, "compute_dte_visibility_per_shell_for_constellation", lambda *a: {"a": 0.0, "b": 0.8})
    def average(f_prox, f_dte):
        monkeypatch.setattr(power, "compute_proximity_visibility_per_shell_for_constellation", lambda *a: dict.fromkeys("ab", f_prox))
        monkeypatch.setattr(power, "compute_dte_visibility_per_shell_for_constellation", lambda *a: dict.fromkeys("ab", f_dte))
        return run()
    def run():
        raw = {"spacecraft": [{**SC, "bus": "xl", "proximity_comms": "ka_band"}]}
        return power.run_power_for_constellation(constel, raw, None, None, {})["SC"]
    assert run() == average((1.0 + 3 * 0.2) / 4, 3 * 0.8 / 4)
