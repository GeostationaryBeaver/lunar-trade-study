"""Every spacecraft must state all four payloads, with 'none' for one it does not have."""

import importlib

import pytest
import yaml

import network_performance as net
from constellation import load_from_yaml_auto, resolve_for_crosslink
from power import run_power_for_constellation
from roi_coverage import CoverageConfig
from test_links import CONFIG

PAYLOADS = ("proximity_comms", "crosslink_comms", "dte_comms", "pnt_payload")


def write(tmp_path, *missing, unused=False, **changes):
    """The baseline config, where one spacecraft lacks the `missing` keys."""
    cfg = yaml.safe_load(CONFIG.read_text())
    craft = {k: v for k, v in cfg["spacecraft"][0].items() if k not in missing}
    craft.update(changes)
    cfg["spacecraft"] = [*cfg["spacecraft"], {**craft, "id": "SPARE"}] if unused else [craft]
    path = tmp_path / "c.yaml"
    path.write_text(yaml.safe_dump(cfg))
    return path


@pytest.mark.parametrize("key", PAYLOADS)
@pytest.mark.parametrize("unused, name", [(False, "SAT_1"), (True, "SPARE")])
def test_a_missing_payload_key_raises(tmp_path, key, unused, name):
    with pytest.raises(ValueError, match=rf"{name}.*missing \['{key}'\].*'none'"):
        load_from_yaml_auto(write(tmp_path, key, unused=unused))


def test_all_missing_keys_are_named_at_once(tmp_path):
    with pytest.raises(ValueError) as error:
        load_from_yaml_auto(write(tmp_path, *PAYLOADS))
    assert "SAT_1" in str(error.value) and all(key in str(error.value) for key in PAYLOADS)


def test_none_or_a_blank_crosslink_still_loads(tmp_path):
    load_from_yaml_auto(write(tmp_path, "crosslink_terminals", **dict.fromkeys(PAYLOADS, "none")))
    load_from_yaml_auto(write(tmp_path, crosslink_comms=None))


@pytest.mark.parametrize("mode", ["sweep", "variants"])
def test_sweeps_and_variants_are_checked(tmp_path, mode):
    path = write(tmp_path, "dte_comms")
    cfg = {**yaml.safe_load(path.read_text()), "mode": mode}
    if mode == "variants":
        cfg["variants"] = [{"name": "V", "shells": cfg.pop("shells")}]
    path.write_text(yaml.safe_dump(cfg))
    with pytest.raises(ValueError, match=r"SAT_1.*missing \['dte_comms'\]"):
        load_from_yaml_auto(path)


@pytest.mark.parametrize("module", [
    "main", "network_performance", "dte_performance", "pnt_performance", "prox_performance", "power", "cost",
])
def test_every_command_rejects_a_missing_payload_key(tmp_path, monkeypatch, module):
    monkeypatch.setattr("sys.argv", ["prog", str(write(tmp_path, "dte_comms"))])
    with pytest.raises(ValueError, match=r"SAT_1.*missing \['dte_comms'\]"):
        importlib.import_module(module).main()


@pytest.mark.parametrize("key", ["proximity_comms", "dte_comms", "pnt_payload"])
def test_an_empty_payload_name_is_blank(tmp_path, key):
    with pytest.raises(ValueError, match=f"SAT_1.*{key} is blank. Write 'none'"):
        load_from_yaml_auto(write(tmp_path, **{key: ""}))


@pytest.mark.parametrize("key", PAYLOADS)
def test_a_whitespace_payload_name_is_unknown(tmp_path, key):
    with pytest.raises(ValueError, match=f"SAT_1.*unknown {key} '  '"):
        load_from_yaml_auto(write(tmp_path, **{key: "  "}))


def test_every_reader_takes_an_empty_crosslink_as_none(tmp_path):
    def read(name):
        # A bad terminal count is only allowed without an ISL payload
        path = write(tmp_path, crosslink_comms=name, crosslink_terminals=None)
        raw, constel = yaml.safe_load(path.read_text()), load_from_yaml_auto(path)
        isls = [s["resolved"]["crosslink_comms"] for s in resolve_for_crosslink(constel.to_satellite_dicts())]
        power = run_power_for_constellation(constel, raw, path, CoverageConfig.from_yaml(str(path)), {})
        return isls, net._per_sat_modes(constel, raw)[1], net._isl_terminals_by_sat(constel, raw), power

    assert read("") == read("none")
