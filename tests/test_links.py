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
from throughput import combine_link_params, estimate_data_rate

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


# ---------------------------- Mixed terminals ----------------------------


def test_identical_terminals_reproduce_the_single_preset():
    for p in CROSSLINK_PRESETS.values():
        assert combine_link_params(p, p) == p


def test_direction_uses_receiver_aperture_and_noise():
    big = replace(
        KA, tx_effective_aperture_m2=1.0, rx_effective_aperture_m2=1.0,
        noise_temp_K=100.0, required_ebn0_db=1.0, max_rate_bps=None,
    )
    small = replace(
        KA, tx_effective_aperture_m2=0.1, rx_effective_aperture_m2=0.2,
        noise_temp_K=400.0, required_ebn0_db=1.0, max_rate_bps=None,
    )
    base = rate(1e7, small)  # Tx 0.1 m2, Rx 0.2 m2, 400 K
    # small -> big: 5x the receive aperture and a quarter of the noise.
    assert rate(1e7, combine_link_params(small, big)) == pytest.approx(20 * base)
    # big -> small: 10x the transmit aperture into the small receiver.
    assert rate(1e7, combine_link_params(big, small)) == pytest.approx(10 * base)


def test_optical_direction_uses_receiver_sensitivity():
    dull = replace(OPTICAL, photons_per_bit=230.0, max_rate_bps=None)
    sharp = replace(OPTICAL, max_rate_bps=None)
    assert rate(1e9, combine_link_params(sharp, dull)) == pytest.approx(rate(1e9, sharp) / 10)
    assert rate(1e9, combine_link_params(dull, sharp)) == pytest.approx(rate(1e9, sharp))


def test_cap_is_the_lower_end():
    slow, none = replace(OPTICAL, max_rate_bps=2e9), replace(OPTICAL, max_rate_bps=None)
    assert combine_link_params(OPTICAL, slow).max_rate_bps == 2e9
    assert combine_link_params(slow, OPTICAL).max_rate_bps == 2e9
    assert combine_link_params(none, slow).max_rate_bps == 2e9
    assert combine_link_params(none, none).max_rate_bps is None


def test_incompatible_bands_have_no_link():
    x_band = replace(KA, wavelength_m=0.0357)
    for a, b in [(KA, OPTICAL), (KA, x_band)]:
        assert combine_link_params(a, b) is None
        assert combine_link_params(b, a) is None
    assert combine_link_params(KA, replace(KA, wavelength_m=KA.wavelength_m * 1.04))
