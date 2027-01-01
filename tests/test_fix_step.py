"""The time grid needs at least two steps, so step_s must be shorter than the run."""

import importlib
import sys
from pathlib import Path

import pytest
import yaml

from constants import LUNAR_DAY_SECONDS
from roi_coverage import CoverageConfig

CONFIG = Path(__file__).resolve().parents[1] / "configurations" / "simple_lunar_config.yaml"
CLIS = (
    "main", "network_performance", "dte_performance", "pnt_performance", "prox_performance",
    "power", "cost",
)


def write(tmp_path, **sim):
    cfg = yaml.safe_load(CONFIG.read_text())
    cfg["sim_settings"].update(sim)
    path = tmp_path / "c.yaml"
    path.write_text(yaml.safe_dump(cfg))
    return path


@pytest.mark.parametrize("cli", CLIS)
def test_every_cli_rejects_a_step_longer_than_the_run(monkeypatch, tmp_path, cli):
    path = write(tmp_path, duration_lunar_days=1.0, step_s=1e9)
    monkeypatch.setattr(sys, "argv", [cli, str(path)])
    with pytest.raises(ValueError) as error:
        importlib.import_module(cli).main()
    for part in ("sim_settings.step_s (1000000000 s)", f"({LUNAR_DAY_SECONDS:.10g} s)", "Reduce step_s"):
        assert part in str(error.value)


@pytest.mark.parametrize("days", [1.0, 0.1, 7.3])
def test_the_limit_is_two_steps(tmp_path, days):
    run_s = days * LUNAR_DAY_SECONDS

    def load(step_s):
        return CoverageConfig.from_yaml(write(tmp_path, duration_lunar_days=days, step_s=step_s))

    # A step within floating-point noise of the run length also gives a single instant.
    for step_s in (run_s, run_s * (1 - 1e-12), run_s + 1.0):
        with pytest.raises(ValueError, match="shorter than the run"):
            load(step_s)
    assert load(run_s - 1.0).n_steps == 2  # coarse, but allowed
    assert load(run_s / 2).n_steps == 2
