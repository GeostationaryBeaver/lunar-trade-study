"""A satellite is an Earth relay only while its DTE payload works and it sees Earth."""

import yaml
import numpy as np
import pytest

import network_performance as net
from constellation import load_from_yaml_auto
from dte_performance import earth_visibility_mask
from roi_coverage import CoverageConfig
from test_links import CHAIN, CONFIG, PROX_MBPS, _run_line


def test_hidden_relay_blocks_dte_but_not_user_links(monkeypatch):
    assert _run_line(monkeypatch, CHAIN, 2) == pytest.approx((PROX_MBPS, PROX_MBPS))
    assert _run_line(monkeypatch, CHAIN, 2, earth_hidden=[2]) == pytest.approx((PROX_MBPS, 0.0))


def test_earth_view_without_dte_hardware_is_not_a_relay(monkeypatch):
    no_dte = {2: {"dte_comms": "none"}}
    assert _run_line(monkeypatch, CHAIN, 2, spacecraft=no_dte)[1] == 0.0


def test_visibility_is_matched_by_name_not_position(monkeypatch):
    for hidden, expected in (([0], PROX_MBPS), ([2], 0.0)):
        got = _run_line(monkeypatch, CHAIN, 2, earth_hidden=hidden, isl_order=[2, 0, 1])
        assert got[1] == pytest.approx(expected)


@pytest.mark.parametrize("emin", [0.0, 20.0])
def test_real_geometry_follows_the_only_relay(monkeypatch, tmp_path, emin):
    """With one DTE satellite, gating must zero exactly the steps where it cannot see Earth."""
    raw = yaml.safe_load(CONFIG.read_text())
    raw["sim_settings"].update(duration_lunar_days=0.05, step_s=600)
    path = tmp_path / "one_relay.yaml"
    path.write_text(yaml.safe_dump(raw))
    constel = load_from_yaml_auto(path)
    constel = constel[0] if isinstance(constel, list) else constel
    sats = constel.to_satellite_dicts()
    relay = 2  # plane 0 points at Earth, so the Moon hides Earth on every orbit
    raw["satellite_overrides"] = {
        s["name"]: {"dte_comms": "none"} for k, s in enumerate(sats) if k != relay
    }
    cov = CoverageConfig.from_yaml(str(path))
    sees_earth = earth_visibility_mask(sats, cov, emin)[:, relay]
    assert sees_earth.any() and not sees_earth.all()
    monkeypatch.chdir(tmp_path)  # keep the ISL cache out of results/

    def u2d():
        m = net.run_network_throughput_for_constellation(
            cfg_path=path, constel=constel, raw_cfg=raw, cov_cfg=cov,
            u2u_threshold_mbps=10.0, u2d_threshold_mbps=10.0, dte_emin_deg=emin,
        )
        return m.user_to_dte_samples_mbps.reshape(len(sees_earth), -1)

    gated = u2d()
    monkeypatch.setattr(net, "earth_visibility_mask",
                        lambda s, c, e: np.ones((len(sees_earth), len(s)), bool))
    ungated = u2d()
    assert ungated[~sees_earth].any()
    np.testing.assert_array_equal(gated, np.where(sees_earth[:, None], ungated, 0.0))
