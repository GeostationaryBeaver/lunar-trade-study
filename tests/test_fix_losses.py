"""A negative loss would act as gain, so every CLI must stop on one before it scores anything."""

import importlib

import pytest
import yaml

from test_constellation import config, load  # noqa: F401  (load is a fixture)

SETTINGS = [("sim_settings", "prox_losses"), ("sim_settings", "isl_losses"), ("dte_settings", "losses")]
CLIS = ["main", "network_performance", "dte_performance", "pnt_performance", "prox_performance", "power", "cost"]


@pytest.mark.parametrize("section, key", SETTINGS)
@pytest.mark.parametrize("losses, bad", [([-20], "-20"), ([3, -0.5], "-0.5")])  # the second has a positive sum
def test_negative_losses_raise(load, section, key, losses, bad):  # noqa: F811
    cfg = config()
    cfg[section][key] = losses
    with pytest.raises(ValueError, match=rf"{section}\.{key} must be 0 dB or more, got {bad}\. Losses are positive dB"):
        load(cfg)


@pytest.mark.parametrize("section, key", SETTINGS)
@pytest.mark.parametrize("losses", [None, [], [0], [0.0, 2.5]])
def test_zero_positive_and_empty_losses_load(load, section, key, losses):  # noqa: F811
    cfg = config()
    cfg[section][key] = losses
    assert len(load(cfg)) == 1


@pytest.mark.parametrize("section, key", SETTINGS)
@pytest.mark.parametrize("cli", CLIS)
@pytest.mark.parametrize("value, message", [([-20], "0 dB or more"), (-20, "a list of dB values")])
def test_every_cli_checks_losses_before_reading_them(monkeypatch, tmp_path, cli, section, key, value, message):
    cfg = config()
    cfg["sim_settings"].update(duration_lunar_days=0.01, step_s=2000)  # keeps a run short if the check is missing
    cfg[section][key] = value
    path = tmp_path / "c.yaml"
    path.write_text(yaml.safe_dump(cfg))
    module = importlib.import_module(cli)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("sys.argv", [cli, str(path)])
    with pytest.raises(ValueError, match=rf"{section}\.{key} must be {message}"):
        module.main()
