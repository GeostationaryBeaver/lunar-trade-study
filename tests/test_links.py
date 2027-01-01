"""Hand-worked checks of link capacities, the ISL graph and the dust guard."""

import sys
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from constellation import load_from_yaml_auto
from dte_performance import _copy_with_margin
from monte_carlo import MonteCarloSettings, sample_failures_for_satellites
import network_performance as net
import power
from roi_coverage import CoverageConfig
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


def test_rf_cap_is_applied_after_losses():
    assert rate(1e6, KA, 1.0) == KA.max_rate_bps


def test_every_preset_has_the_agreed_cap_or_none():
    caps = {
        (family, name): p.max_rate_bps
        for family, presets in [
            ("prox", PROXIMITY_PRESETS), ("isl", CROSSLINK_PRESETS), ("dte", DTE_PRESETS)
        ]
        for name, p in presets.items()
    }
    assert caps == {
        ("prox", "uhf_electra"): None,
        ("prox", "x_band"): None,
        ("prox", "ka_band"): 1e9,
        ("prox", "ka_band_compact"): 1e9,
        ("prox", "x_band_compact"): None,
        ("prox", "optical"): None,
        ("isl", "ka_band"): 1e9,
        ("isl", "optical"): 10e9,
        ("dte", "ka_band"): 1e9,
        ("dte", "optical"): 1e9,
        ("dte", "optical_100"): 1e9,
        ("dte", "ka_lunar_dte"): 1e9,
    }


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


@pytest.mark.parametrize("base", [KA, OPTICAL])
def test_each_term_comes_from_the_right_end(base):
    # Every field differs between the ends, so a term taken from the wrong end shows.
    def scaled(k):
        changes = {
            f: getattr(base, f) * k
            for f in ("tx_power_w", "tx_effective_aperture_m2", "rx_effective_aperture_m2",
                      "derating_factor_linear", "noise_temp_K", "required_ebn0_db",
                      "photons_per_bit", "max_rate_bps")
            if getattr(base, f) is not None
        }
        return replace(base, wavelength_m=base.wavelength_m * (1 + (k - 1) / 100), **changes)

    tx, rx = scaled(2), scaled(3)
    got = combine_link_params(tx, rx)
    for f in ("tx_power_w", "tx_effective_aperture_m2", "wavelength_m", "derating_factor_linear"):
        assert getattr(got, f) == getattr(tx, f), f
    for f in ("rx_effective_aperture_m2", "noise_temp_K", "required_ebn0_db", "photons_per_bit"):
        assert getattr(got, f) == getattr(rx, f), f
    assert got.max_rate_bps == tx.max_rate_bps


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
    assert combine_link_params(KA, replace(KA, wavelength_m=KA.wavelength_m * 1.06)) is None


def test_rf_and_optical_never_link_even_at_equal_wavelengths():
    optical_at_ka = replace(OPTICAL, wavelength_m=KA.wavelength_m)
    assert combine_link_params(KA, optical_at_ka) is None
    assert combine_link_params(optical_at_ka, KA) is None


# ---------------------------- ISL terminal limit ----------------------------


def _degrees(links, n):
    deg = [0] * n
    for k in links:
        deg[k.i] += 1
        deg[k.j] += 1
    return deg


def _link(i, j, cap, range_km=1000.0, cap_back=None):
    return net.IslLink(i, j, cap, cap if cap_back is None else cap_back, range_km)


def test_links_rank_by_slower_direction_then_range_then_index():
    one_each = [1, 1, 1]
    # 0-1 is fast one way only, so 1-2 wins and leaves satellite 0 without a link.
    assert net._select_isl_links(
        [_link(0, 1, 9.0, cap_back=1.0), _link(1, 2, 2.0)], one_each
    ) == [_link(1, 2, 2.0)]
    assert net._select_isl_links(
        [_link(0, 1, 5.0, 900.0), _link(1, 2, 5.0, 800.0)], one_each
    ) == [_link(1, 2, 5.0, 800.0)]
    assert net._select_isl_links(
        [_link(1, 2, 5.0), _link(0, 1, 5.0)], one_each
    ) == [_link(0, 1, 5.0)]


def test_degree_never_exceeds_each_satellites_terminals():
    rng = np.random.default_rng(0)
    for _ in range(200):
        n = 8
        terminals = [int(x) for x in rng.integers(0, 4, n)]
        links = [
            _link(i, j, float(rng.integers(1, 4)), float(rng.uniform(1, 9)))
            for i in range(n)
            for j in range(i + 1, n)
            if rng.random() < 0.7
        ]
        chosen = net._select_isl_links(links, terminals)
        deg = _degrees(chosen, n)
        assert all(d <= t for d, t in zip(deg, terminals))
        # No link that could still be formed is left out.
        for k in set(links) - set(chosen):
            assert deg[k.i] == terminals[k.i] or deg[k.j] == terminals[k.j]


def _n_groups(links, nodes):
    group = {x: {x} for x in nodes}
    for k in links:
        merged = group[k.i] | group[k.j]
        for x in merged:
            group[x] = merged
    return len({frozenset(g) for g in group.values()})


def _by_range(pairs_km):
    """Links that all sit at the rate cap, so only range separates them."""
    return [_link(i, j, 1e10, float(d)) for (i, j), d in pairs_km.items()]


def test_two_clusters_get_a_bridge():
    # Two tight groups of four, 100 km links inside, joined only by one 2,000 km link.
    # Taking the fastest links first uses all 3 terminals inside each group.
    pairs = {(i, j): 100 + i + j for g in (range(4), range(4, 8)) for i in g for j in g if i < j}
    links = _by_range({**pairs, (3, 4): 2000})
    ordered = sorted(links, key=net._link_priority)
    fastest_only = net._fill_free_terminals([], ordered, [3] * 8, only_joining=False)
    assert _n_groups(fastest_only, range(8)) == 2
    chosen = net._select_isl_links(links, [3] * 8)
    assert _n_groups(chosen, range(8)) == 1
    assert max(_degrees(chosen, 8)) <= 3


@pytest.mark.parametrize(
    "pairs, terminals",
    [
        # Taking 2-3 then 1-2 fills satellite 2 and strands 0; the chain 0-2-3-1 works.
        ({(2, 3): 748, (1, 2): 1100, (1, 3): 1253, (0, 2): 1405}, [2, 2, 2, 2]),
        # Mixed counts: 0-1 uses up both single-terminal satellites, which must instead
        # each connect to the relay 2.
        ({(0, 1): 100, (0, 2): 200, (1, 2): 300}, [1, 1, 2]),
    ],
)
def test_swap_joins_a_satellite_the_first_pass_strands(pairs, terminals):
    links, n = _by_range(pairs), len(terminals)
    ordered = sorted(links, key=net._link_priority)
    first_pass = net._fill_free_terminals([], ordered, terminals, only_joining=True)
    assert _n_groups(first_pass, range(n)) == 2
    chosen = net._select_isl_links(links, terminals)
    assert _n_groups(chosen, range(n)) == 1
    assert all(d <= t for d, t in zip(_degrees(chosen, n), terminals))


# Satellite 0 uses both terminals on 1 and 2, stranding 3, which sees only 0. Dropping
# either link lets 3 in, because 1-2 can take its place.
STRANDED = {(0, 1): 100, (0, 2): 200, (1, 2): 300, (0, 3): 400}


def _pairs(links):
    return {(k.i, k.j) for k in links}


def test_swap_gives_up_the_slowest_link_first():
    chosen = net._select_isl_links(_by_range(STRANDED), [2] * 4)
    assert _pairs(chosen) == {(0, 1), (1, 2), (0, 3)}  # gave up 0-2, not 0-1


def test_swaps_repeat_until_none_helps():
    # Two copies that cannot see each other, each needing its own swap.
    copy = {(i + 4, j + 4): d + 50 for (i, j), d in STRANDED.items()}
    chosen = net._select_isl_links(_by_range({**STRANDED, **copy}), [2] * 8)
    assert _n_groups(chosen, range(8)) == 2


def test_spare_terminals_go_to_the_fastest_links():
    # The chain 0-1-2-3 leaves each satellite one terminal. The two fastest of 0-2, 1-3
    # and 0-3 fit together; starting with the slowest, 0-3, would block both.
    links = _by_range({(0, 1): 1, (1, 2): 2, (2, 3): 3, (0, 2): 4, (1, 3): 5, (0, 3): 6})
    chosen = net._select_isl_links(links, [2, 3, 3, 2])
    assert _pairs(chosen) == {(0, 1), (1, 2), (2, 3), (0, 2), (1, 3)}


def test_swap_may_separate_satellites_to_get_fewer_groups():
    # The example in _select_isl_links: 1 and 2 start joined and end apart.
    links = [_link(1, 2, 10.0), _link(2, 3, 5.0), _link(0, 1, 1.0)]
    assert _pairs(net._select_isl_links(links, [4, 1, 1, 2])) == {(2, 3), (0, 1)}


@pytest.mark.parametrize("blank", [None, ""])
def test_blank_crosslink_needs_the_same_power_as_none(tmp_path, blank):
    def power_of(mode):
        cfg = yaml.safe_load(CONFIG.read_text())
        cfg["sim_settings"]["step_s"] = 100000
        cfg["spacecraft"][0]["crosslink_comms"] = mode
        path = tmp_path / "power.yaml"
        path.write_text(yaml.safe_dump(cfg))
        return power.run_power_for_constellation(
            load_from_yaml_auto(path), cfg, path, CoverageConfig.from_yaml(str(path)), {}
        )

    assert power_of(blank) == power_of("none")


def test_unreachable_and_zero_terminal_satellites_are_left_alone():
    # 0-1 and 2-3 cannot see each other; 4 sees everyone but has no terminal.
    links = _by_range({(0, 1): 100, (2, 3): 100, (0, 4): 50, (1, 4): 50, (2, 4): 50})
    chosen = net._select_isl_links(links, [3, 3, 3, 3, 0])
    assert {(k.i, k.j) for k in chosen} == {(0, 1), (2, 3)}
    assert net._select_isl_links([], [3, 3]) == []


def test_choice_does_not_depend_on_input_order_or_labels():
    rng = np.random.default_rng(3)
    for _ in range(100):
        n = 8
        terminals = [int(x) for x in rng.integers(1, 4, n)]
        links = [
            _link(i, j, 1e10, float(rng.uniform(100, 5000)))  # no exact ties
            for i in range(n)
            for j in range(i + 1, n)
            if rng.random() < 0.6
        ]
        want = {frozenset((k.i, k.j)) for k in net._select_isl_links(links, terminals)}
        new = [int(x) for x in rng.permutation(n)]
        renamed = [
            _link(*sorted((new[k.i], new[k.j])), 1e10, k.range_km)
            for k in (links[x] for x in rng.permutation(len(links)))
        ]
        moved = [0] * n
        for old in range(n):
            moved[new[old]] = terminals[old]
        got = net._select_isl_links(renamed, moved)
        assert {frozenset((k.i, k.j)) for k in got} == {
            frozenset(new[x] for x in pair) for pair in want
        }


# Whole-network runs on a hand-made geometry: every satellite sees every other one,
# user A sees only satellite 0 and user B only the last. Only the last has DTE.


def _run_network(monkeypatch, ranges, terminals, failed=(), spacecraft=None, blocked=(),
                 earth_hidden=(), isl_order=None, **losses):
    """Metrics for the line above. ranges maps (i, j) to km; blocked pairs lack line of sight.

    isl_order lists the satellites in the order the ISL file stores them."""
    from constellation import Constellation, Shell

    n = 1 + max(max(k) for k in ranges)
    default = {"proximity_comms": "x_band", "crosslink_comms": "optical"}
    if terminals is not None:
        default["crosslink_terminals"] = terminals
    shells = [
        Shell(name=f"S{i}", altitude_km=500.0, eccentricity=0.0, inclination_deg=90.0,
              raan_deg=0.0, arg_perigee_deg=0.0, true_anomaly_deg=0.0, spacecraft_id=f"SC{i}")
        for i in range(n)
    ]
    ids = [f"S{i}_p0_s0" for i in range(n)]
    cfg = {
        "spacecraft": [
            {"id": f"SC{i}", "dte_comms": "ka_lunar_dte" if i == n - 1 else "none",
             **default, **(spacecraft or {}).get(i, {})}
            for i in range(n)
        ],
        "satellite_overrides": {ids[i]: {"crosslink_comms": "none"} for i in failed},
    }
    feasible = np.zeros((1, n, n), bool)
    range_km = np.zeros((1, n, n))
    for (i, j), d in ranges.items():
        feasible[0, i, j] = feasible[0, j, i] = (i, j) not in blocked
        range_km[0, i, j] = range_km[0, j, i] = d
    order = list(isl_order or range(n))
    vis = [[[{"sat_id": ids[k], "rho_km": 1000.0}]] for k in (0, n - 1)]
    monkeypatch.setattr(net, "simulate_visible_ephemerides_roi",
                        lambda *a, **k: (vis, None, {"user_points": [0, 1]}))
    monkeypatch.setattr(net, "_ensure_isl_npz",
                        lambda *a, **k: (feasible[:, order][:, :, order], range_km[:, order][:, :, order],
                                         {"sat_ids": [ids[k] for k in order]}))
    visible = np.array([[i not in earth_hidden for i in range(n)]])
    monkeypatch.setattr(net, "earth_visibility_mask", lambda *a, **k: visible)
    return net.run_network_throughput_for_constellation(
        cfg_path=None, constel=Constellation(shells=shells), raw_cfg=cfg,
        cov_cfg=SimpleNamespace(duration_lunar_days=1.0, step_s=1.0), threshold_mbps=1.0,
        dte_emin_deg=0.0, **losses,
    )


def _run_line(*args, **kwargs):
    """(u2u, u2d) of user A in Mbps."""
    m = _run_network(*args, **kwargs)
    return m.user_to_user_samples_mbps[0], m.user_to_dte_samples_mbps[0]


PROX_MBPS = rate(1e6, PROXIMITY_PRESETS["x_band"]) / 1e6
CHAIN = {(0, 1): 1000.0, (1, 2): 1000.0}


def test_chain_needs_two_terminals_on_the_relay(monkeypatch):
    assert _run_line(monkeypatch, CHAIN, 2) == pytest.approx((PROX_MBPS, PROX_MBPS))
    assert _run_line(monkeypatch, CHAIN, 1) == (0.0, 0.0)
    assert _run_line(monkeypatch, CHAIN, 0) == (0.0, 0.0)


def test_each_satellites_own_terminal_count_is_used(monkeypatch):
    relay_has_two = {1: {"crosslink_terminals": 2}}
    assert _run_line(monkeypatch, CHAIN, 1, spacecraft=relay_has_two)[0] > 0.0


def test_missing_terminal_count_means_one(monkeypatch):
    assert _run_line(monkeypatch, {(0, 1): 1000.0}, None)[0] > 0.0
    assert _run_line(monkeypatch, CHAIN, None) == (0.0, 0.0)


@pytest.mark.parametrize("ka", [False, True])
def test_unusable_neighbour_consumes_no_terminal(monkeypatch, ka):
    # Satellite 1 is the nearest neighbour of 0. With one terminal each, 0 reaches 2
    # only if 1 is ignored: because its payload failed, or because it is Ka-band.
    ranges = {(0, 1): 100.0, (0, 2): 1000.0}
    assert _run_line(monkeypatch, ranges, 1) == (0.0, 0.0)
    if ka:
        got = _run_line(monkeypatch, ranges, 1, spacecraft={1: {"crosslink_comms": "ka_band"}})
    else:
        got = _run_line(monkeypatch, ranges, 1, failed=[1])
    assert got == pytest.approx((PROX_MBPS, PROX_MBPS))


@pytest.mark.parametrize("count", [None, "none", 0])
def test_terminal_count_is_ignored_without_an_isl_payload(monkeypatch, count):
    # Satellite 1 has no crosslink. 0 and 2 must still be able to talk.
    no_isl = {1: {"crosslink_comms": "none", "crosslink_terminals": count}}
    got = _run_line(monkeypatch, {(0, 1): 100.0, (0, 2): 1000.0}, 1, spacecraft=no_isl)
    assert got == pytest.approx((PROX_MBPS, PROX_MBPS))


def _load_with_spacecraft(tmp_path, **fields):
    cfg = yaml.safe_load(CONFIG.read_text())
    cfg["spacecraft"][0].update(fields)
    path = tmp_path / "cfg.yaml"
    path.write_text(yaml.safe_dump(cfg))
    return load_from_yaml_auto(path)


@pytest.mark.parametrize("count", [None, "three", 2.9, -1, True])
def test_bad_terminal_count_raises_at_load_only_with_an_isl_payload(tmp_path, count):
    with pytest.raises(ValueError, match="SAT_1.*crosslink_terminals"):
        _load_with_spacecraft(tmp_path, crosslink_terminals=count)
    _load_with_spacecraft(tmp_path, crosslink_terminals=count, crosslink_comms="none")


# At 200,000 km an optical ISL is far slower than a 1,000 km X-band user link (no caps
# apply), so these results are set by the ISL. Satellite 0 transmits at twice the power.
FAR = {(0, 1): 200_000.0}
STRONG = replace(OPTICAL, tx_power_w=2 * OPTICAL.tx_power_w)


def _run_isl_limited(monkeypatch, **kwargs):
    monkeypatch.setitem(net.CROSSLINK_PRESETS, "strong", STRONG)
    kwargs.setdefault("spacecraft", {0: {"crosslink_comms": "strong"}})
    return _run_network(monkeypatch, FAR, 1, **kwargs)


def test_isl_limited_rates_differ_by_direction(monkeypatch):
    a_to_b, b_to_a = rate(2e8, STRONG) / 1e6, rate(2e8, OPTICAL) / 1e6
    assert b_to_a < a_to_b < PROX_MBPS
    m = _run_isl_limited(monkeypatch)
    assert m.user_to_user_samples_mbps == pytest.approx([a_to_b, b_to_a])
    # Only satellite 1 has DTE: user A crosses the ISL and user B does not.
    assert m.user_to_dte_samples_mbps == pytest.approx([a_to_b, PROX_MBPS])


def test_isl_losses_reduce_only_the_isl(monkeypatch):
    m = _run_isl_limited(monkeypatch, isl_losses_db=10.0)
    assert m.user_to_user_samples_mbps == pytest.approx(
        [rate(2e8, STRONG) / 1e7, rate(2e8, OPTICAL) / 1e7]
    )
    assert m.user_to_dte_samples_mbps[1] == pytest.approx(PROX_MBPS)


def test_prox_losses_reduce_only_the_user_links(monkeypatch):
    m = _run_isl_limited(monkeypatch, prox_losses_db=3.0)
    assert m.user_to_dte_samples_mbps[1] == pytest.approx(PROX_MBPS / 10**0.3)
    assert m.user_to_user_samples_mbps[0] == pytest.approx(rate(2e8, STRONG) / 1e6)


def test_no_line_of_sight_means_no_isl(monkeypatch):
    assert _run_line(monkeypatch, {(0, 1): 1000.0}, 1, blocked=[(0, 1)]) == (0.0, 0.0)


# ---------------------------- Failure draws ----------------------------


def test_seeded_failure_draws_use_exactly_the_documented_draws():
    # One draw per satellite, then four more if the spacecraft survives, across runs.
    cfg = yaml.safe_load(CONFIG.read_text())
    cfg["monte_carlo"].update({k: 0.3 for k in cfg["monte_carlo"] if k.startswith("prob_")})
    mc = MonteCarloSettings.from_yaml_dict(cfg)
    names = [f"sat{i}" for i in range(15)]
    rng, expected = np.random.default_rng(42), np.random.default_rng(42)
    for _ in range(3):
        events = sample_failures_for_satellites(names, mc, rng)
        want = {k: [] for k in ("satellites", "prox", "isl", "dte", "pnt")}
        for name in names:
            if expected.uniform() < 0.3:
                want["satellites"].append(name)
                continue
            for k in ("prox", "isl", "dte", "pnt"):
                if expected.uniform() < 0.3:
                    want[k].append(name)
        assert {k: getattr(events, f"failed_{k}") for k in want} == want


def test_a_new_isl_type_needs_only_a_preset(monkeypatch):
    """The recipe in presets.py: add an entry, then name it in the config."""
    new = replace(OPTICAL, wavelength_m=2 * OPTICAL.wavelength_m, max_rate_bps=5e6)
    monkeypatch.setitem(CROSSLINK_PRESETS, "new_type", new)
    use = {i: {"crosslink_comms": "new_type"} for i in range(3)}
    assert _run_line(monkeypatch, CHAIN, 2, spacecraft=use) == pytest.approx((5.0, 5.0))
    del use[2]  # the last satellite keeps the incompatible optical type
    assert _run_line(monkeypatch, CHAIN, 2, spacecraft=use) == (0.0, 0.0)
