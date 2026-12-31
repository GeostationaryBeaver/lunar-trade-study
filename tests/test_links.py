"""Hand-worked checks of link capacities, the ISL graph and the dust guard."""

import sys
from dataclasses import replace
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from constellation import load_from_yaml_auto
from dte_performance import _copy_with_margin
from monte_carlo import MonteCarloSettings
from presets import CROSSLINK_PRESETS, DTE_PRESETS, PROXIMITY_PRESETS
from throughput import estimate_data_rate

CONFIG = ROOT / "configurations" / "simple_lunar_config.yaml"
KA = CROSSLINK_PRESETS["ka_band"]
OPTICAL = CROSSLINK_PRESETS["optical"]


def rate(d_m, p, loss_db=0.0):
    return estimate_data_rate(d_m, p, loss_db)["data_rate_bps"]


# ---------------------------- Dust guard ----------------------------


def _cfg_with_dust(dust):
    cfg = yaml.safe_load(CONFIG.read_text())
    cfg["monte_carlo"]["dust"] = dust
    return cfg


@pytest.mark.parametrize("dust", [{"enabled": True}, {"prob_global_storm": 0.3}])
def test_enabled_dust_raises_at_load(dust, tmp_path):
    cfg = _cfg_with_dust(dust)
    with pytest.raises(ValueError, match="dust"):
        MonteCarloSettings.from_yaml_dict(cfg)
    path = tmp_path / "dusty.yaml"
    path.write_text(yaml.safe_dump(cfg))
    with pytest.raises(ValueError, match="dust"):
        load_from_yaml_auto(path)


@pytest.mark.parametrize(
    "dust", [None, {}, {"enabled": False, "storm_multiplier": 2.0}, {"prob_global_storm": 0}]
)
def test_disabled_dust_is_ignored(dust, tmp_path):
    cfg = _cfg_with_dust(dust)
    MonteCarloSettings.from_yaml_dict(cfg)
    path = tmp_path / "clear.yaml"
    path.write_text(yaml.safe_dump(cfg))
    assert len(load_from_yaml_auto(path)) == 15


# ---------------------------- Rate caps ----------------------------


@pytest.mark.parametrize("p", [KA, OPTICAL])
def test_cap_applies_only_when_budget_exceeds_it(p):
    uncapped = replace(p, max_rate_bps=None)
    assert rate(1e6, p) == p.max_rate_bps < rate(1e6, uncapped)
    assert rate(1e9, p) == rate(1e9, uncapped) < p.max_rate_bps


def test_cap_is_applied_after_losses():
    # 1 dB of loss on a budget far above the cap must not reduce the capped rate.
    assert rate(1e6, OPTICAL, 1.0) == OPTICAL.max_rate_bps


def test_dte_margin_copy_keeps_cap_and_other_fields():
    p = DTE_PRESETS["ka_band"]
    assert _copy_with_margin(p, 7.0) == replace(p, derating_factor_linear=7.0)
    assert rate(384.4e6, _copy_with_margin(p, 7.0)) == p.max_rate_bps


def test_presets_without_an_agreed_cap_stay_uncapped():
    for name in ("uhf_electra", "x_band", "x_band_compact", "optical"):
        assert PROXIMITY_PRESETS[name].max_rate_bps is None
