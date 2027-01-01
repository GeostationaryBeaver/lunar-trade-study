"""One study must not contain the same design twice."""

import sys

import pytest
import yaml

import constellation
from test_constellation import ORBIT, config, load, shell  # noqa: F401  (load is a fixture)


def sweep(**orbit):
    cfg = config(mode="sweep")
    cfg["orbits"]["frozen"].update(orbit)
    return cfg


def variants(*variants, **changes):
    cfg = config(mode="variants", variants=list(variants), **changes)
    del cfg["shells"]
    cfg["spacecraft"].append({**cfg["spacecraft"][0], "id": "KA", "crosslink_comms": "ka_band"})
    return cfg


@pytest.mark.parametrize("values, cause", [
    ([0, 360], r"raan_deg: 0 and 360 give the same design"),
    ([0, 90, 0.0], r"raan_deg lists 0 more than once"),
    ([-90, 270.0000000001], r"raan_deg: -90 and 270.0000000001 give"),
])
def test_repeated_orbit_values_are_rejected(load, values, cause):
    with pytest.raises(ValueError, match=r"The sweep .*'frozen_2xSAT_1-\w{8}'\. orbit 'frozen', " + cause):
        load(sweep(raan_deg=values))


def test_only_the_repeated_setting_is_blamed(load):
    with pytest.raises(ValueError) as e:
        load(sweep(raan_deg=[0, 360], argp_deg=[80, 90], ecc=[0.5, 0.6]))
    assert "raan_deg: 0 and 360" in str(e.value)
    assert "argp_deg" not in str(e.value) and "ecc" not in str(e.value)


@pytest.mark.parametrize("change, cause", [
    (dict(orbit=["low", "low"]), "shell 'A', orbit lists 'low' more than once"),
    (dict(spacecraft=["SAT_1", "SAT_1"]), "shell 'A', spacecraft lists 'SAT_1' more than once"),
    (dict(phases=None, fill={"sats": [2, 3, 2]}), "shell 'A', fill sats lists 2 more than once"),
    (dict(phases=None, fill={"sats": 2, "start_phase": [0, 1]}), "fill start_phase: 0 and 1 give"),
    (dict(phases=None, orbit="low", walker={"planes": [2, 2], "sats_per_plane": 2}), "walker planes lists 2"),
])
def test_repeated_shell_values_are_rejected(load, change, cause):
    with pytest.raises(ValueError, match=cause):
        load(config(mode="sweep", shells=shell(**change)))


def test_copies_under_another_name_are_repeats(load):
    cfg = config(mode="sweep", shells=shell(orbit=["frozen", "copy"]))
    cfg["orbits"]["copy"] = dict(ORBIT)
    with pytest.raises(ValueError, match=r"'frozen_2x.*' and 'copy_2x.*only names differ.*orbit: {'frozen': .* and {'copy': "):
        load(cfg)
    cfg = config(mode="sweep", shells=shell(spacecraft=["SAT_1", "TWIN"]))
    cfg["spacecraft"].append({**cfg["spacecraft"][0], "id": "TWIN"})
    with pytest.raises(ValueError, match="spacecraft: 'SAT_1' and 'TWIN'"):
        load(cfg)


def test_repeats_within_one_variant_are_rejected(load):
    cfg = variants({"name": "ok", "shells": shell(orbit="low")}, {"name": "twice", "shells": shell()})
    cfg["orbits"]["frozen"]["raan_deg"] = [0, 360]
    with pytest.raises(ValueError, match="Variant 'twice' .*raan_deg: 0 and 360"):
        load(cfg)


def test_repeated_spacecraft_sweep_ids_are_rejected(load):
    cfg = variants({"name": "v", "shells": shell()}, spacecraft_sweep=["KA", "SAT_1", "KA"])
    with pytest.raises(ValueError, match=r"spacecraft_sweep lists \['KA'\] more than once"):
        load(cfg)
    cfg["spacecraft_sweep"] = ["SAT_1", "TWIN"]
    cfg["spacecraft"].append({**cfg["spacecraft"][0], "id": "TWIN"})
    with pytest.raises(ValueError, match="Variant 'v' .*spacecraft: 'SAT_1' and 'TWIN'"):
        load(cfg)


def test_spacecraft_sweep_entries_must_be_single_ids(load):
    with pytest.raises(ValueError, match="must be a list of single spacecraft ids"):
        load(variants({"name": "v", "shells": shell()}, spacecraft_sweep=["SAT_1", ["SAT_1"]]))


@pytest.mark.parametrize("sweep_id", ["5", 5, [5]])
def test_spacecraft_sweep_may_be_one_id(load, sweep_id):
    cfg = variants({"name": "v", "shells": shell()}, spacecraft_sweep=sweep_id)
    cfg["spacecraft"].append({**cfg["spacecraft"][0], "id": "5"})
    assert [c.name for c in load(cfg)] == ["v_5"]


def test_orbits_that_give_different_settings_are_compared(load):
    cfg = config(mode="sweep", shells=shell(orbit=["low", "full"], phases=None, planes=[{"phases": [0, 0.5]}]))
    cfg["orbits"]["full"] = {**cfg["orbits"]["low"], "type": "kepler", "raan_deg": 360, "argp_deg": 0}
    with pytest.raises(ValueError, match="orbit: {'low': .* and {'full': .*'raan_deg': 360"):
        load(cfg)
    cfg["orbits"]["full"]["raan_deg"] = 10
    assert len(load(cfg)) == 2


def test_variants_with_a_spacecraft_sweep_and_swept_orbits(load):
    pair = [{"name": n, "shells": shell(orbit=["frozen", "low"])} for n in ("a", "b")]
    cfg = variants(*pair, spacecraft_sweep=["SAT_1", "KA"])
    cfg["orbits"]["frozen"]["raan_deg"] = [0, 90]
    assert len(load(cfg)) == 2 * 2 * 3
    cfg["orbits"]["frozen"]["raan_deg"] = [0, 360]
    with pytest.raises(ValueError, match="Variant 'a' .*raan_deg: 0 and 360"):
        load(cfg)


def test_two_variants_may_describe_the_same_design(load):
    pair = [{"name": n, "shells": shell()} for n in ("a", "b")]
    one, two = load(variants(*pair))
    assert one.identifier == two.identifier
    assert len(load(variants(*pair, spacecraft_sweep=["SAT_1", "KA"]))) == 4


def test_overlapping_orbits_show_the_value_they_share(load):
    cfg = config(mode="sweep", shells=shell(orbit=["frozen", "other"]))
    cfg["orbits"]["frozen"]["raan_deg"] = [0, 90]
    cfg["orbits"]["other"] = {**ORBIT, "raan_deg": [90, 180]}
    with pytest.raises(ValueError, match=r"{'frozen': {.*'raan_deg': 90.*}} and {'other': {.*'raan_deg': 90.*}} give"):
        load(cfg)


def test_an_orbit_shared_by_two_shells(load):
    cfg = config(mode="sweep", shells=shell() + shell(name="B", phases=[0.5]))
    cfg["orbits"]["frozen"]["argp_deg"] = [0, 360]
    with pytest.raises(ValueError, match=r"argp_deg: 0 and 360 give"):
        load(cfg)


def test_finished_variant_names_must_differ(load):
    """The spacecraft added to one variant's name can turn it into another's."""
    pair = [{"name": "a", "shells": shell(spacecraft=["SAT_1", "KA"])}, {"name": "a_KA", "shells": shell(spacecraft="KA")}]
    with pytest.raises(ValueError, match="Variants 'a' and 'a_KA' both give a design named 'a_KA'"):
        load(variants(*pair))
    pair = [{"name": n, "shells": shell()} for n in ("a", "a_KA")]
    cfg = variants(*pair, spacecraft_sweep=["KA_KA", "KA"])
    cfg["spacecraft"].append({**cfg["spacecraft"][0], "id": "KA_KA"})
    with pytest.raises(ValueError, match="both give a design named 'a_KA_KA'"):
        load(cfg)


def test_different_designs_still_load(load):
    assert len(load(sweep(raan_deg=[0, 120, 240, 359.99], argp_deg=[0, 90]))) == 8


def test_a_chance_hash_match_is_not_a_repeat(load, monkeypatch):
    class SameHash:
        def __init__(self, _):
            pass

        def hexdigest(self):
            return "0" * 64

    monkeypatch.setattr(constellation.hashlib, "sha256", SameHash)
    assert len(load(sweep(raan_deg=[0, 90]))) == 2
    with pytest.raises(ValueError, match="raan_deg lists 90 more than once"):
        load(sweep(raan_deg=[0, 90, 90]))


def test_each_design_is_labelled_once(load, monkeypatch):
    """Labels take most of the loading time."""
    calls = []
    contents = constellation.Constellation.contents.fget
    monkeypatch.setattr(constellation.Constellation, "contents", property(lambda c: calls.append(1) or contents(c)))
    load(sweep(raan_deg=[0, 30, 60]))
    assert len(calls) == 3


@pytest.mark.parametrize("module", [
    "main", "network_performance", "dte_performance", "pnt_performance", "prox_performance", "power", "cost",
])
def test_every_cli_rejects_repeats(module, monkeypatch, tmp_path):
    path = tmp_path / "c.yaml"
    path.write_text(yaml.safe_dump(sweep(raan_deg=[0, 360])))
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "argv", [module, str(path)])
    with pytest.raises(ValueError, match="same design twice"):
        __import__(module).main()
