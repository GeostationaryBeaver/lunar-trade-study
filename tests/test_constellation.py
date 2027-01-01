"""The config format: orbits, shells, sweeps, variants, labels and the mistakes it must catch."""

import copy

import numpy as np
import pytest
import yaml

from constellation import load_from_yaml_auto, low_periapsis_warning
from orbits import phase_to_true_anomaly, true_anomaly_to_phase
from test_links import CONFIG

ORBIT = {"sma_km": 6540.0, "ecc": 0.6, "inc_deg": 56.0, "raan_deg": 10.0, "argp_deg": 90.0}


def config(**changes):
    cfg = yaml.safe_load(CONFIG.read_text())
    cfg["spacecraft"][0].update(crosslink_comms="optical", crosslink_terminals=3)  # tests expect or vary these
    cfg["orbits"] = {"frozen": dict(ORBIT), "low": {"sma_km": 2237.4, "ecc": 0, "inc_deg": 90}}
    cfg["shells"] = [{"name": "A", "orbit": "frozen", "spacecraft": "SAT_1", "phases": [0, 0.25]}]
    return {**cfg, **changes}


@pytest.fixture
def load(tmp_path):
    def _load(cfg):
        path = tmp_path / "c.yaml"
        path.write_text(yaml.safe_dump(copy.deepcopy(cfg)))
        out = load_from_yaml_auto(path)
        return out if isinstance(out, list) else [out]
    return _load


def shell(**changes):
    return [{**config()["shells"][0], **changes}]


# ---------- positions ----------


@pytest.mark.parametrize("ecc", [0.0, 0.3, 0.9])
def test_phase_and_true_anomaly_are_inverse(ecc):
    for nu in (0.0, 1e-9, 30.0, 180.0, 359.999):
        phase = true_anomaly_to_phase(nu, ecc)
        assert 0.0 <= phase < 1.0
        assert phase_to_true_anomaly(phase, ecc) == pytest.approx(nu, abs=1e-6)
    assert true_anomaly_to_phase(-1e-18, ecc) == 0.0
    # A quarter period past periapsis, from Kepler's equation
    E = np.radians(0)
    for _ in range(200):
        E = np.pi / 2 + ecc * np.sin(E)
    x, y = np.cos(E) - ecc, np.sqrt(1 - ecc**2) * np.sin(E)
    assert phase_to_true_anomaly(0.25, ecc) == pytest.approx(np.degrees(np.arctan2(y, x)) % 360)


def test_satellites_get_their_orbits_elements(load):
    planes = [{"phases": [0.0]}, {"raan_offset_deg": 355, "true_anomalies_deg": [40, 200]}]
    cfg = config()
    cfg["shells"] = [{"name": "A", "orbit": "frozen", "spacecraft": "SAT_1", "planes": planes}]
    (c,) = load(cfg)
    sats = c.to_satellite_dicts()
    assert [s["name"] for s in sats] == ["A_p0_s0", "A_p1_s0", "A_p1_s1"]
    assert [s["raan_deg"] for s in sats] == [10.0, 5.0, 5.0]
    assert [s["true_anomaly_deg"] for s in sats] == pytest.approx([0, 40, 200])
    for s in sats:
        assert s["altitude_km"] == pytest.approx(6540 - 1737.4)
        assert (s["eccentricity"], s["inclination_deg"], s["arg_perigee_deg"]) == (0.6, 56.0, 90.0)
        assert s["meta"]["crosslink_comms"] == "optical" and s["spacecraft_id"] == "SAT_1"


def test_only_circular_shells_are_spherical(load):
    cfg = config()
    cfg["shells"].append({"name": "B", "orbit": "low", "spacecraft": "SAT_1", "phases": [0]})
    frozen, low = load(cfg)[0].shells
    assert low.is_spherical and low.shape == "spherical: altitude 500.0 km"
    assert not frozen.is_spherical and frozen.shape == "NOT spherical: altitude 878.6 to 8,726.6 km"


# ---------- sweeps and variants ----------


def test_sweep_runs_every_combination_with_its_own_label(load):
    cfg = config(mode="sweep")
    cfg["orbits"]["frozen"].update(argp_deg=[0, 90, 270], raan_deg=[0, 45])
    cfg["shells"] = shell(orbit=["frozen", "low"])
    designs = load(cfg)
    assert len(designs) == 3 * 2 + 1
    assert len({c.identifier for c in designs}) == 7


def test_an_orbit_shared_by_two_shells_varies_once(load):
    cfg = config(mode="sweep")
    cfg["orbits"]["frozen"]["argp_deg"] = [0, 90]
    cfg["shells"] = shell() + shell(name="B", phases=[0.5])
    designs = load(cfg)
    assert [[sh.orbit.argp_deg for sh in c.shells] for c in designs] == [[0, 0], [90, 90]]


def test_sweeping_raan_turns_every_plane(load):
    cfg = config(mode="sweep")
    cfg["orbits"]["frozen"]["raan_deg"] = [0, 30]
    cfg["shells"] = [{"name": "A", "orbit": "frozen", "spacecraft": "SAT_1",
                      "planes": [{"phases": [0]}, {"raan_offset_deg": 90, "phases": [0]}]}]
    got = [[s["raan_deg"] for s in c.to_satellite_dicts()] for c in load(cfg)]
    assert got == [[0, 90], [30, 120]]


def test_variants_may_mix_isl_types(load):
    cfg = config(mode="variants")
    cfg["spacecraft"].append({**cfg["spacecraft"][0], "id": "KA", "crosslink_comms": "ka_band"})
    shells = shell() + shell(name="B", orbit="low", spacecraft="KA")
    del cfg["shells"]
    cfg["variants"] = [{"name": "mixed", "shells": shells}]
    assert [c.name for c in load(cfg)] == ["mixed"]
    cfg["spacecraft_sweep"] = ["SAT_1", "KA"]
    swept = load(cfg)
    assert [c.name for c in swept] == ["mixed_SAT_1", "mixed_KA"]
    assert [{sh.spacecraft_id for sh in c.shells} for c in swept] == [{"SAT_1"}, {"KA"}]


# ---------- labels ----------


def test_label_depends_on_the_design_and_not_on_how_it_is_written(load):
    (base,) = load(config())
    assert base.identifier.startswith("frozen_2xSAT_1-")
    nu = phase_to_true_anomaly(0.25, 0.6)
    renamed = config(shells=[{"name": "Z", "orbit": "frozen", "spacecraft": "SAT_1", "true_anomalies_deg": [0, nu]}])
    assert load(renamed)[0].identifier == base.identifier
    for key, value in (("sma_km", 6541), ("ecc", 0.61), ("inc_deg", 57), ("raan_deg", 11), ("argp_deg", 91)):
        cfg = config()
        cfg["orbits"]["frozen"][key] = value
        assert load(cfg)[0].identifier != base.identifier, key
    assert load(config(shells=shell(phases=[0, 0.26])))[0].identifier != base.identifier
    cfg = config()
    cfg["spacecraft"][0]["crosslink_terminals"] = 2
    assert load(cfg)[0].identifier != base.identifier


# ---------- periapsis limits ----------


def _with_periapsis(alt_km, ecc):
    cfg = config()
    cfg["orbits"]["frozen"].update(ecc=ecc, sma_km=(1737.4 + alt_km) / (1 - ecc))
    return cfg


@pytest.mark.parametrize("ecc", [0.0, 0.3, 0.85])
def test_periapsis_limits(load, capsys, ecc):
    for alt in (-171.0, 11.99):
        with pytest.raises(ValueError, match="'frozen'.*rejected"):
            load(_with_periapsis(alt, ecc))
    for alt, low in ((12.0, True), (19.99, True), (20.0, False), (100.0, False)):
        capsys.readouterr()
        (c,) = load(_with_periapsis(alt, ecc))
        out = capsys.readouterr().out
        assert c.has_low_periapsis is low
        assert ("WARNING: LOW PERIAPSIS" in out and "frozen" in out) is low
        assert bool(low_periapsis_warning([c])) is low


# ---------- mistakes ----------


@pytest.mark.parametrize(
    "change, message",
    [
        (dict(sheels=[]), "unknown keys"),
        (dict(shells=[]), "non-empty 'shells'"),
        (dict(orbits={}), "'orbits' section"),
        (dict(shells=shell(orbit="nope")), "no orbit named 'nope'"),
        (dict(shells=shell(spacecraft="nope")), "no spacecraft with id 'nope'"),
        (dict(shells=shell(phase=[0])), "unknown keys"),
        (dict(shells=shell(phases=[0, 1.0])), "from 0 up to 1"),
        (dict(shells=shell(phases=[0.5, 0.5])), "same p"),
        (dict(shells=shell(phases=[])), "non-empty list"),
        (dict(shells=shell(true_anomalies_deg=[0])), "exactly one"),
        (dict(shells=shell() * 2), "names must be unique"),
        (dict(shells=shell(orbit=["frozen", "low"])), "only modes 'sweep'"),
        (dict(shells=[{"name": "A", "altitude_km": 500, "planes": 3}]), "old Walker format"),
        (dict(mode="variants", shells=None), "non-empty 'variants'"),
    ],
)
def test_mistakes_raise(load, change, message):
    with pytest.raises(ValueError, match=message):
        load(config(**change))


@pytest.mark.parametrize(
    "change, message",
    [
        (dict(type="spk"), "not supported yet"),
        (dict(eccentricity=0.1), "unknown keys"),
        (dict(ecc=1.0), "ecc < 1"),
        (dict(inc_deg=190), "0 to 180"),
        (dict(sma_km=float("nan")), "finite"),
        (dict(argp_deg=[0, 90]), "only modes 'sweep'"),
    ],
)
def test_bad_orbits_raise(load, change, message):
    cfg = config()
    cfg["orbits"]["frozen"].update(change)
    with pytest.raises(ValueError, match=message):
        load(cfg)


@pytest.mark.parametrize("section", ["spacecraft", "sim_settings", "dte_settings", "monte_carlo"])
def test_misspelled_settings_raise(load, section):
    cfg = config()
    (cfg[section][0] if section == "spacecraft" else cfg[section])["dte_coms"] = "none"
    with pytest.raises(ValueError, match="dte_coms"):
        load(cfg)


@pytest.mark.parametrize(
    "where, key, value",
    [
        ("sim_settings", "emin_deg", float("nan")),
        ("sim_settings", "prox_losses", [float("nan")]),
        ("sim_settings", "ROI", "500"),
        ("sim_settings", "ROI", -500),
        ("sim_settings", "site_lat_deg", 200),
        ("sim_settings", "emin_deg", 120),
        ("sim_settings", "prox_losses", 3),
        ("monte_carlo", "n_samples", 0),
        ("monte_carlo", "enabled", "false"),
        ("monte_carlo", "prob_isl_failure", 5),
        ("monte_carlo", "prob_isl_failure", float("nan")),
    ],
)
def test_settings_that_would_give_meaningless_scores_raise(load, where, key, value):
    cfg = config()
    cfg[where][key] = value
    with pytest.raises(ValueError, match=key):
        load(cfg)


@pytest.mark.parametrize(
    "section, key",
    [
        ("sim_settings", "local_throughput_threshold_mbps"),
        ("sim_settings", "positional_accuracy_threshold_m"),
        ("dte_settings", "dte_throughput_threshold_mbps"),
    ],
)
def test_old_threshold_settings_point_to_the_requirements_file(load, section, key):
    cfg = config()
    cfg[section][key] = 10
    with pytest.raises(ValueError, match=f"{key}.*moved to the requirements file"):
        load(cfg)


def test_a_config_needs_a_valid_requirements_file(load):
    cfg = config()
    del cfg["requirements"]
    with pytest.raises(ValueError, match="needs a requirements file"):
        load(cfg)


@pytest.mark.parametrize(
    "key, value, message",
    [
        ("sma_km", [], "no designs"), ("inc_deg", True, "finite number"), ("sma_km", "6540", "finite number"),
        ("raan_deg", [0, None], "finite number"), ("ecc", -0.1, "ecc"), ("inc_deg", None, "missing"),
    ],
)
def test_bad_orbit_values_raise_in_sweeps(load, key, value, message):
    cfg = config(mode="sweep")
    cfg["orbits"]["frozen"][key] = value
    with pytest.raises(ValueError, match=message):
        load(cfg)


def test_mistakes_in_unused_orbits_raise(load):
    cfg = config()
    cfg["orbits"]["spare"] = {"sma_km": 1740, "ecc": 0, "inc_deg": 0}
    with pytest.raises(ValueError, match="'spare'.*rejected"):
        load(cfg)


@pytest.mark.parametrize(
    "change, message",
    [
        (dict(mode="sweep", shells=shell(orbit=[])), "no designs"),
        (dict(spacecraft_sweep=["SAT_1"]), "ignored"),
        (dict(shells=shell(name=["A", "B"])), "must be text"),
        (dict(shells=shell(phases=[float("nan")])), "finite number"),
        (dict(shells=shell(phases=[True])), "finite number"),
        (dict(shells=shell(phases=None, planes=[{"raan_offset_deg": None, "phases": [0]}])), "finite number"),
        (dict(shells=shell(phases=None, planes=[{"raan": 3, "phases": [0]}])), "unknown keys"),
        (dict(shells=[{"name": "A", "orbit": "frozen", "phases": [0]}]), "missing"),
    ],
)
def test_more_mistakes_raise(load, change, message):
    with pytest.raises(ValueError, match=message):
        load(config(**change))


def test_bad_variants_raise(load):
    cfg = config(mode="variants", variants=[{"name": "v", "shells": shell()}])
    with pytest.raises(ValueError, match="ignored"):
        load(cfg)
    del cfg["shells"]
    assert len(load(cfg)) == 1
    with pytest.raises(ValueError, match="no designs"):
        load({**cfg, "spacecraft_sweep": []})
    with pytest.raises(ValueError, match="unique"):
        load({**cfg, "variants": cfg["variants"] * 2})
    with pytest.raises(ValueError, match="unknown keys"):
        load({**cfg, "variants": [{**cfg["variants"][0], "orbits": {}}]})


@pytest.mark.parametrize("key, value", [("id", 1), ("crosslink_comms", ["optical", "ka_band"])])
def test_payloads_must_be_single_names(load, key, value):
    cfg = config()
    cfg["spacecraft"][0][key] = value
    with pytest.raises(ValueError, match=key):
        load(cfg)
    cfg = config()
    cfg["spacecraft"] *= 2
    with pytest.raises(ValueError, match="ids must be unique"):
        load(cfg)


def test_repeated_yaml_keys_raise(tmp_path):
    text = yaml.safe_dump(config()).replace("  low:\n", "  frozen:\n")
    (tmp_path / "c.yaml").write_text(text)
    with pytest.raises(ValueError, match="repeated keys.*frozen"):
        load_from_yaml_auto(tmp_path / "c.yaml")


def test_satellites_may_not_start_in_the_same_place(load):
    with pytest.raises(ValueError, match="'A_p0_s0' and 'B_p0_s0'"):
        load(config(shells=shell() + shell(name="B", phases=[0, 0.3])))
    with pytest.raises(ValueError, match="same place"):
        load(config(shells=shell(phases=None, planes=[{"phases": [0]}, {"raan_offset_deg": 360, "phases": [0]}])))
    # On a circular equatorial orbit, turning the plane is the same as moving along it
    cfg = config()
    cfg["orbits"]["low"]["inc_deg"] = 0
    cfg["shells"] = [{"name": "A", "orbit": "low", "spacecraft": "SAT_1",
                      "planes": [{"phases": [0.25]}, {"raan_offset_deg": 90, "phases": [0]}]}]
    with pytest.raises(ValueError, match="same place"):
        load(cfg)


def test_labels_ignore_rounding_but_not_small_changes(load):
    def label(shells=None, **orbit):
        cfg = config()
        cfg["orbits"]["frozen"].update(orbit)
        if shells:
            cfg["shells"] = shells
        return load(cfg)[0].identifier

    assert label(raan_deg=0) == label(raan_deg=-1e-12) == label(raan_deg=360)
    assert label(argp_deg=-232.2) == label(argp_deg=127.8)
    assert len({label(), label(raan_deg=10.01), label(argp_deg=90.01), label(ecc=0.6001)}) == 4
    assert label(shell(phases=[0, 0.25])) != label(shell(phases=[0, 0.2501]))


def test_low_orbits_are_flagged_wherever_they_are(load, capsys):
    cfg = config(mode="sweep")
    cfg["orbits"]["low"].update(sma_km=[2237.4, 1755.4, 1751.4])
    cfg["shells"] = shell() + shell(name="B", orbit="low")
    designs = load(cfg)
    assert [c.has_low_periapsis for c in designs] == [False, True, True]
    out = capsys.readouterr().out
    assert out.count("low: periapsis altitude") == 1 and "14.0 km, the lowest of 2 versions" in out


def test_a_nearly_circular_shell_is_not_spherical(load):
    cfg = config()
    cfg["orbits"]["low"]["ecc"] = 0.001
    cfg["shells"] = shell(orbit="low")
    assert not load(cfg)[0].shells[0].is_spherical


def test_yaml_anchors_and_merge_keys_work(tmp_path):
    cfg = config()
    del cfg["orbits"]
    text = yaml.safe_dump(cfg) + """
orbits:
  frozen: &base {sma_km: 6540.0, ecc: 0.6, inc_deg: 56.0, raan_deg: 10.0, argp_deg: 90.0}
  second: &next {<<: *base, inc_deg: 60}
  third: {<<: [*next], raan_deg: 1.0e+1, ecc: 0.5}
"""
    (tmp_path / "c.yaml").write_text(text.replace("orbit: frozen", "orbit: third"))
    (orbit,) = [sh.orbit for sh in load_from_yaml_auto(tmp_path / "c.yaml").shells]
    assert (orbit.sma_km, orbit.ecc, orbit.inc_deg, orbit.raan_deg) == (6540, 0.5, 60, 10)


def test_ordinary_ways_of_writing_numbers_and_blanks_work(load):
    cfg = config()
    cfg["sim_settings"].update(prox_losses=None, isl_losses=[3], emin_deg=15)
    cfg["dte_settings"].update(emin_deg=100, losses=[])
    cfg["spacecraft"][0]["crosslink_comms"] = None
    cfg["orbits"]["frozen"].update(sma_km=6540, raan_deg=-30)
    assert len(load(cfg)[0]) == 2


@pytest.mark.parametrize("key, value", [("dte_comms", "ka_lunar"), ("pnt_payload", None), ("proximity_comms", None)])
def test_unknown_or_blank_payloads_raise_at_load(load, key, value):
    cfg = config()
    cfg["spacecraft"][0][key] = value
    with pytest.raises(ValueError, match=f"SAT_1.*{key}"):
        load(cfg)


def test_missing_sections_and_bad_modes_raise(load):
    with pytest.raises(ValueError, match="monte_carlo"):
        load(config(monte_carlo=None))
    with pytest.raises(ValueError, match="mode must be"):
        load(config(mode=["sweep"]))
