"""Every spacecraft must state its bus, and only `bus: auto` picks one from payload power."""

import sys

import pytest
import yaml

import cost
import dte_performance
import main
import network_performance
import pnt_performance
import power
import prox_performance
from constellation import load_from_yaml_auto
from presets import BUS_SPECS
from test_links import CONFIG
from test_main import _run

CLIS = [main, network_performance, dte_performance, pnt_performance, prox_performance, power, cost]
MISSING = object()


def write(tmp_path, bus, **sim_settings):
    """The baseline with this bus; MISSING leaves the key out."""
    cfg = yaml.safe_load(CONFIG.read_text())
    cfg["spacecraft"][0].update(  # these payloads set the power, and so the bus, that the tests expect
        proximity_comms="ka_band", crosslink_comms="optical", crosslink_terminals=3,
        dte_comms="ka_lunar_dte", pnt_payload="gnss_10m",
    )
    cfg["sim_settings"].update(sim_settings)
    del cfg["spacecraft"][0]["bus"]
    if bus is not MISSING:
        cfg["spacecraft"][0]["bus"] = bus
    path = tmp_path / "c.yaml"
    path.write_text(yaml.safe_dump(cfg))
    return path


@pytest.mark.parametrize("bus, problem", [
    (MISSING, "missing or blank"), (None, "missing or blank"), ("", "missing or blank"), (" ", "missing or blank"),
    ("huge", "unknown bus 'huge'"), ("none", "unknown bus 'none'"), ("unknown", "unknown bus 'unknown'"),
])
def test_missing_blank_or_unknown_bus_raises_at_load(tmp_path, bus, problem):
    with pytest.raises(ValueError, match=f"'SAT_1'.*{problem}") as error:
        load_from_yaml_auto(write(tmp_path, bus))
    assert all(repr(name) in str(error.value) for name in [*BUS_SPECS, "auto"])


@pytest.mark.parametrize("bus", [*BUS_SPECS, "XL", "Medium", "auto", "AUTO"])
def test_known_names_load_in_any_case(tmp_path, bus):
    assert len(load_from_yaml_auto(write(tmp_path, bus))) == 15


def test_an_unused_spacecraft_needs_a_bus_too(tmp_path):
    path = write(tmp_path, "XL")
    cfg = yaml.safe_load(path.read_text())
    spare = {k: v for k, v in cfg["spacecraft"][0].items() if k != "bus"}
    cfg["spacecraft"].append({**spare, "id": "SPARE"})
    path.write_text(yaml.safe_dump(cfg))
    with pytest.raises(ValueError, match="'SPARE'.*bus"):
        load_from_yaml_auto(path)


@pytest.mark.parametrize("mode", ["sweep", "variants"])
def test_sweeps_and_variants_need_a_bus_too(tmp_path, mode):
    path = write(tmp_path, MISSING)
    cfg = {**yaml.safe_load(path.read_text()), "mode": mode}
    if mode == "variants":
        cfg["variants"] = [{"name": "V", "shells": cfg.pop("shells")}]
    path.write_text(yaml.safe_dump(cfg))
    with pytest.raises(ValueError, match="'SAT_1'.*bus is missing"):
        load_from_yaml_auto(path)


@pytest.mark.parametrize("cli", CLIS, ids=lambda m: m.__name__)
def test_every_cli_rejects_a_missing_bus(tmp_path, monkeypatch, cli):
    monkeypatch.setattr(sys, "argv", ["cli", str(write(tmp_path, MISSING))])
    with pytest.raises(ValueError, match="'SAT_1'.*bus is missing"):
        cli.main()


@pytest.mark.parametrize("cli", [power, cost], ids=lambda m: m.__name__)
def test_auto_prints_the_bus_it_picks(tmp_path, monkeypatch, capsys, cli):
    """One line says what was picked. The tables then match a config that names that bus."""
    def output(bus):
        monkeypatch.setattr(sys, "argv", ["cli", str(write(tmp_path, bus, duration_lunar_days=0.05))])
        cli.main()
        return [line for line in capsys.readouterr().out.splitlines() if "low_polar_15xSAT_1" not in line]
    auto, small = output("auto"), output("small")
    line = "[power] Auto-selected bus 'small' for spacecraft 'SAT_1' (payload_power=120 W)"
    assert auto.count(line) == 1
    assert [x for x in auto if x != line] == small


@pytest.mark.parametrize("terminals, picked", [(3, "small"), (20, "medium"), (60, "large"), (120, "xl")])
def test_auto_picks_a_bigger_bus_for_more_payload_power(tmp_path, monkeypatch, capsys, terminals, picked):
    path = write(tmp_path, "auto", duration_lunar_days=0.05)
    cfg = yaml.safe_load(path.read_text())
    cfg["spacecraft"][0]["crosslink_terminals"] = terminals
    path.write_text(yaml.safe_dump(cfg))
    monkeypatch.setattr(sys, "argv", ["power", str(path)])
    power.main()
    assert f"Auto-selected bus '{picked}'" in capsys.readouterr().out


def test_auto_csv_row_holds_the_bus_it_picks(tmp_path, monkeypatch):
    def row(bus):
        cfg = yaml.safe_load(write(tmp_path, bus, duration_lunar_days=0.05).read_text())
        return _run(monkeypatch, tmp_path / bus, cfg)[0]
    auto, small = row("auto"), row("small")
    assert auto["spacecraft_1_bus"] == "small"
    assert "auto" not in auto.values() and "auto" not in auto["constellation_id"]
    # The id hashes the config as written, so it differs between "auto" and "small", as it does for "XL" and "xl".
    same = [k for k in auto if k != "constellation_id" and not k.startswith("runtime")]
    assert [auto[k] for k in same] == [small[k] for k in same]
