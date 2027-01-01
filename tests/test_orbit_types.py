"""A new, non-Kepler orbit type must work everywhere once it is registered."""

from dataclasses import dataclass

import numpy as np
import pytest

import ephemeris
import orbits
from test_main import _run, _small_config


@dataclass(frozen=True)
class Table(orbits.Orbit):
    """A made-up path that no set of orbital elements describes."""

    name: str
    size_km: float
    type = "table"
    config_keys = required_keys = ("size_km",)
    periapsis_alt_km = property(lambda self: self.size_km - 1737.4)
    apoapsis_alt_km = property(lambda self: 2 * self.size_km - 1737.4)

    def summary(self):
        return {"size_km": self.size_km}

    def state_inputs(self, phase, raan_offset_deg=0.0):
        return {"size_km": self.size_km, "phase": phase}


def _states(sats, times_et, epoch_et):
    size, phase = (np.array([s["state_inputs"][k] for s in sats]) for k in ("size_km", "phase"))
    w = 2 * np.pi / 500_000.0
    a = w * (times_et - epoch_et)[:, None] + 2 * np.pi * phase
    r = size[:, None] * np.stack([np.cos(a), 0.3 * np.sin(3 * a), -1.2 - 0.5 * np.sin(a)], axis=-1)
    v = size[:, None] * w * np.stack([-np.sin(a), 0.9 * np.cos(3 * a), -0.5 * np.cos(a)], axis=-1)
    return r, v


@pytest.fixture
def table(monkeypatch):
    monkeypatch.setitem(orbits.ORBIT_TYPES, "table", Table)
    monkeypatch.setitem(ephemeris.STATE_SOURCES, "table", _states)


def _mixed():
    cfg = _small_config()
    cfg["orbits"] = {
        "halo_like": {"type": "table", "size_km": 20000},
        "ellipse": {"sma_km": 6540, "ecc": 0.6, "inc_deg": 56, "raan_deg": 33, "argp_deg": 90},
    }
    cfg["shells"] = [
        {"name": "H", "orbit": "halo_like", "spacecraft": "SC0", "fill": {"sats": 2}},
        {"name": "E", "orbit": "ellipse", "spacecraft": "SC1", "phases": [0.1, 0.5]},
        {"name": "H2", "orbit": "halo_like", "spacecraft": "SC1", "phases": [0.25]},
    ]
    return cfg


def test_states_keep_the_satellite_order(table, tmp_path):
    from test_constellation import yaml
    from constellation import load_from_yaml_auto

    (tmp_path / "c.yaml").write_text(yaml.safe_dump(_mixed()))
    sats = load_from_yaml_auto(tmp_path / "c.yaml").to_satellite_dicts()
    et = ephemeris.utc_to_et("2024-01-01T00:00:00")
    t = et + np.arange(5) * 1000.0
    r, v = ephemeris.get_states(sats, t, epoch_et=et)
    for j in range(len(sats)):
        alone = ephemeris.get_states(sats[j : j + 1], t, epoch_et=et)
        np.testing.assert_allclose(r[:, j], alone[0][:, 0], rtol=0, atol=1e-8)
        np.testing.assert_allclose(v[:, j], alone[1][:, 0], rtol=0, atol=1e-11)


def test_mixed_orbit_types_run_end_to_end(table, monkeypatch, tmp_path):
    (row,) = _run(monkeypatch, tmp_path / "a", _mixed())
    assert row["constellation_id"].startswith("halo_like_2xSC0+ellipse_2xSC1+halo_like_1xSC1-")
    assert float(row["u2d_mbps_p5"]) > 0 and float(row["total_wet_mass_kg"]) > 0
    assert (row["shell_1_orbit_type"], row["shell_1_size_km"], row["shell_1_sma_km"]) == ("table", "20000", "")
    assert (row["shell_2_orbit_type"], row["shell_2_size_km"], row["shell_2_sma_km"]) == ("kepler", "", "6540.0")
    # A different path must not reuse the saved ISL geometry or the label
    moved = _mixed()
    moved["shells"][2]["phases"] = [0.75]
    (other,) = _run(monkeypatch, tmp_path / "b", moved)
    assert other["constellation_id"] != row["constellation_id"]
    saved = [next((tmp_path / d / "results" / "isl_runs").glob("*.npz")).name for d in "ab"]
    assert saved[0] != saved[1]


@pytest.mark.parametrize(
    "shell, message",
    [
        ({"true_anomalies_deg": [0]}, "no true anomaly"),
        ({"walker": {"planes": 2, "sats_per_plane": 1}}, "can't be turned"),
        ({"planes": [{"raan_offset_deg": 30, "phases": [0]}]}, "can't be turned"),
    ],
)
def test_kepler_only_options_raise(table, monkeypatch, tmp_path, shell, message):
    cfg = _mixed()
    cfg["shells"] = [{"name": "H", "orbit": "halo_like", "spacecraft": "SC0", **shell}]
    with pytest.raises(ValueError, match=message):
        _run(monkeypatch, tmp_path, cfg)


def test_periapsis_limits_apply_to_every_type(table, monkeypatch, tmp_path):
    cfg = _mixed()
    cfg["orbits"]["halo_like"]["size_km"] = 1745
    with pytest.raises(ValueError, match="rejected"):
        _run(monkeypatch, tmp_path, cfg)


def test_a_sweep_may_mix_orbit_types(table, monkeypatch, tmp_path):
    cfg = _mixed()
    cfg["mode"] = "sweep"
    cfg["shells"] = [{"name": "A", "orbit": ["ellipse", "halo_like"], "spacecraft": "SC1", "fill": {"sats": 2}}]
    rows = _run(monkeypatch, tmp_path, cfg)
    assert [(r["shell_1_orbit_type"], r["shell_1_sma_km"], r["shell_1_size_km"]) for r in rows] == [
        ("kepler", "6540.0", ""), ("table", "", "20000")
    ]


def test_shared_places_are_found_for_every_type(table, monkeypatch, tmp_path):
    cfg = _mixed()
    cfg["shells"][2]["phases"] = [0.5]  # H already has a satellite there
    with pytest.raises(ValueError, match="same place"):
        _run(monkeypatch, tmp_path, cfg)


def test_an_altitude_that_is_not_a_number_is_rejected(table):
    with pytest.raises(ValueError, match="rejected"):
        Table("t", float("nan")).reject_if_too_low()
