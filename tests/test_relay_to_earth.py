"""widest_path_dte.py on real lunar geometry: hop rates, the Sun rule, failures and output."""
import csv
import math
import sys
from dataclasses import replace
from types import SimpleNamespace

import numpy as np
import pytest
import spiceypy as sp
import yaml

import network_performance as net
import widest_path_dte as wp
from constellation import load_from_yaml_auto
from dte_performance import DteSettings, earth_visibility_mask, run_dte_for_constellation
from ephemeris import get_states
from monte_carlo import MonteCarloSettings, ScenarioEvents
from presets import CROSSLINK_PRESETS
from roi_coverage import CoverageConfig
from test_links import CONFIG

NO_SUN_RULE = 0.0


def _config(**spacecraft):
    """15 satellites for about 8 hours; spacecraft values replace the shipped ones."""
    cfg = yaml.safe_load(CONFIG.read_text())
    cfg["sim_settings"].update(duration_lunar_days=0.012, step_s=300, isl_losses=[])
    cfg["dte_settings"].update(emin_deg=0, selection_rule="best_link", losses=[])
    cfg["monte_carlo"].update(enabled=False, n_samples=6, random_seed=3)
    cfg["spacecraft"][0].update(
        {"crosslink_comms": "optical", "crosslink_terminals": 3, "dte_comms": "ka_lunar_dte", **spacecraft}
    )
    return cfg


@pytest.fixture
def setup(tmp_path, monkeypatch):
    """Save a config and load what the module needs. ISL files stay out of the repo's results/."""
    monkeypatch.chdir(tmp_path)

    def _setup(cfg):
        path = tmp_path / "c.yaml"
        path.write_text(yaml.safe_dump(cfg))
        designs = load_from_yaml_auto(str(path))
        constel = designs[0] if isinstance(designs, list) else designs
        return SimpleNamespace(
            path=path, constel=constel, raw=cfg, cov=CoverageConfig.from_yaml(str(path)),
            dte=DteSettings.from_yaml(path), sats=constel.to_satellite_dicts(),
            names=[s["name"] for s in constel.to_satellite_dicts()],
        )

    return _setup


def _hops(s, exclusion_deg=NO_SUN_RULE):
    return wp.HopRates(s.constel, s.raw, s.cov, s.dte, exclusion_deg)


def _run(s, **settings):
    return wp.run_for_constellation(s.constel, s.raw, s.cov, s.dte, wp.RouteSettings(**settings))


# ---------------------------- Against the rest of the model ----------------------------


@pytest.mark.parametrize("dte, losses, emin", [("ka_lunar_dte", [], 0), ("optical", [2.0, 1.5], 10)])
def test_best_direct_rate_matches_the_dte_module(setup, dte, losses, emin):
    cfg = _config(dte_comms=dte)
    cfg["dte_settings"].update(losses=losses, emin_deg=emin)
    s = setup(cfg)
    want = run_dte_for_constellation(s.constel, s.raw, s.cov, s.dte).samples_mbps
    caches = list(_hops(s))
    got = [max(c.get((n, wp.EARTH), 0.0) for n in s.names) / 1e6 for c in caches]
    np.testing.assert_allclose(got, want, rtol=1e-12)
    assert min(want) > 0
    # Every satellite, not only the best: a hop to Earth exists exactly when it can see Earth
    sees_earth = earth_visibility_mask(s.sats, s.cov, emin)
    assert [[(n, wp.EARTH) in c for n in s.names] for c in caches] == sees_earth.tolist()
    assert 0.5 < sees_earth.mean() < 0.95


@pytest.mark.parametrize("terminals", [2, 3])
def test_links_and_rates_match_the_network_module(setup, monkeypatch, terminals):
    """Same links as the main model at every step, and the same best rate from its own routing code."""
    s = setup(_config(crosslink_terminals=terminals))
    chosen, real = [], net._update_isl_links

    def record(*args):
        chosen.append({(s.names[k.i], s.names[k.j]) for k in real(*args)})
        return real(*args)

    monkeypatch.setattr(net, "_update_isl_links", record)
    net.run_network_throughput_for_constellation(
        cfg_path=s.path, constel=s.constel, raw_cfg=s.raw, cov_cfg=s.cov,
        u2u_threshold_mbps=10.0, u2d_threshold_mbps=10.0, dte_emin_deg=0.0,
    )
    caches = list(_hops(s))
    assert len(caches) == len(chosen) > 50
    n, relayed = len(s.names), 0
    for cache, links in zip(caches, chosen):
        assert {hop for hop in cache if wp.EARTH not in hop} == links | {(b, a) for a, b in links}
        neighbours = {i: [(j, cache[a, b]) for j, b in enumerate(s.names) if (a, b) in cache] for i, a in enumerate(s.names)}
        to_earth = {i: cache[a, wp.EARTH] for i, a in enumerate(s.names) if (a, wp.EARTH) in cache}
        for i, a in enumerate(s.names):
            want = net._widest_path_to_user({i: math.inf}, neighbours, to_earth, n)
            rate, _ = wp.widest_path_rate_bps(cache, [a], s.names, [wp.EARTH], max_relays=n)
            assert rate == want
            relayed += rate > to_earth.get(i, 0.0)
    assert relayed > 100


def test_isl_losses_slow_only_the_crosslinks(setup, monkeypatch):
    """Two losses of 20 dB together divide an uncapped rate by 10,000."""
    monkeypatch.setitem(CROSSLINK_PRESETS, "ka_band", replace(CROSSLINK_PRESETS["ka_band"], max_rate_bps=None))
    plain = list(_hops(setup(_config(crosslink_comms="ka_band"))))[0]
    cfg = _config(crosslink_comms="ka_band")
    cfg["sim_settings"]["isl_losses"] = [20.0, 20.0]
    lossy = list(_hops(setup(cfg)))[0]
    for hop in plain:
        assert lossy[hop] == pytest.approx(plain[hop] / (1 if wp.EARTH in hop else 1e4))


# ---------------------------- Sun rule ----------------------------


def test_sun_angle_is_the_smaller_of_the_two_ends():
    a, b = np.array([0.0, 0, 0]), np.array([1.0, 0, 0])
    assert wp.sun_separation_deg(a, b, np.array([2.0, 0, 0])) == pytest.approx(0.0)
    assert wp.sun_separation_deg(a, b, np.array([0.0, 1, 0])) == pytest.approx(45.0)  # seen from b
    assert wp.sun_separation_deg(b, a, np.array([0.0, 1, 0])) == pytest.approx(45.0)
    assert wp.sun_separation_deg(a, b, np.array([0.5, 1e9, 0])) == pytest.approx(90.0)


def _sun_angle(s, t, a, b):
    """Worked out from separate SPICE calls. a and b are satellite names or EARTH."""
    _, times, epoch = s.cov.time_grid()
    r = get_states(s.sats, times[[t]], epoch_et=epoch)[0][0]
    at = lambda x: sp.spkezr("EARTH", times[t], "J2000", "LT+S", "MOON")[0][:3] if x == wp.EARTH else r[s.names.index(x)]  # noqa: E731
    p, q = np.array(at(a)), np.array(at(b))
    sun = np.array(sp.spkezr("SUN", times[t], "J2000", "LT+S", "MOON")[0][:3])
    return math.degrees(min(sp.vsep(q - p, sun - p), sp.vsep(p - q, sun - q)))


@pytest.mark.parametrize("dte, crosslink", [("optical", "optical"), ("ka_lunar_dte", "ka_band"), ("ka_lunar_dte", "optical")])
def test_sun_rule_stops_optical_hops_only(setup, dte, crosslink):
    s = setup(_config(dte_comms=dte, crosslink_comms=crosslink))
    open_hops = _hops(s)
    limit = 60.0  # far wider than the real rule, so both outcomes are common
    strict = _hops(s, limit)
    stopped = {"earth": 0, "isl": 0}
    for t in range(0, s.cov.n_steps, 12):
        for i, a in enumerate(s.names):
            if open_hops.sees_earth[t, i]:
                clear = dte != "optical" or _sun_angle(s, t, a, wp.EARTH) >= limit
                assert strict.sees_earth[t, i] == clear
                stopped["earth"] += not clear
            for j in range(i + 1, len(s.names)):
                if open_hops.isl_in_view[t, i, j]:
                    clear = crosslink != "optical" or _sun_angle(s, t, a, s.names[j]) >= limit
                    assert strict.isl_in_view[t, i, j] == strict.isl_in_view[t, j, i] == clear
                    stopped["isl"] += not clear
    assert (stopped["isl"] > 0) == (crosslink == "optical")
    for cache in strict:  # a stopped hop is never used
        assert all(rate > 0 for rate in cache.values())


def test_sun_rule_does_not_change_the_saved_isl_file(setup):
    s = setup(_config())
    before = net._ensure_isl_npz(s.sats, s.cov)[0].copy()
    assert _hops(s, 90.0).isl_in_view.sum() < before.sum()
    np.testing.assert_array_equal(net._ensure_isl_npz(s.sats, s.cov)[0], before)


# ---------------------------- Mixed fleets ----------------------------


def test_radios_decide_which_hops_exist(setup):
    cfg = _config()
    base = cfg["spacecraft"][0]
    cfg["spacecraft"] = [
        {**base, "id": "FULL"},
        {**base, "id": "NO_DTE", "dte_comms": "none"},
        {**base, "id": "NO_ISL", "crosslink_comms": "none", "dte_comms": "optical"},
        {**base, "id": "RADIO_ISL", "crosslink_comms": "ka_band"},
    ]
    cfg["orbits"] = {"o": dict(sma_km=5000, ecc=0, inc_deg=80, raan_deg=90, argp_deg=0)}
    cfg["shells"] = [
        dict(name=sc["id"], orbit="o", spacecraft=sc["id"], phases=[k / 8, k / 8 + 0.5])
        for k, sc in enumerate(cfg["spacecraft"])
    ]
    s = setup(cfg)
    kind = {n: n.rsplit("_p", 1)[0] for n in s.names}
    seen = {(kind[a], "EARTH" if b == wp.EARTH else kind[b]) for cache in _hops(s) for a, b in cache}
    assert ("FULL", "NO_DTE") in seen and ("NO_DTE", "FULL") in seen  # both optical
    assert {a for a, b in seen if b == "EARTH"} == {"FULL", "NO_ISL", "RADIO_ISL"}
    assert all(b == "EARTH" for a, b in seen if a == "NO_ISL")
    assert not any({a, b} in ({"RADIO_ISL", "FULL"}, {"RADIO_ISL", "NO_DTE"}) for a, b in seen)
    steps, summary = _run(s)
    relayed = [r for r in steps if kind[r["satellite"]] == "NO_DTE" and r["best_mbps"] > 0]
    assert relayed and all(r["direct_mbps"] == 0 and r["relays_used"] >= 1 for r in relayed)
    assert all(r["most_relays_used"] == 0 for r in summary if kind[r["satellite"]] == "NO_ISL")


def test_each_direction_of_a_crosslink_has_its_own_rate(setup, monkeypatch):
    ka = CROSSLINK_PRESETS["ka_band"]
    monkeypatch.setitem(CROSSLINK_PRESETS, "strong", replace(ka, tx_power_w=10 * ka.tx_power_w, max_rate_bps=None))
    monkeypatch.setitem(CROSSLINK_PRESETS, "weak", replace(ka, max_rate_bps=None))
    cfg = _config()
    base = cfg["spacecraft"][0]
    cfg["spacecraft"] = [{**base, "id": k, "crosslink_comms": k} for k in ("weak", "strong")]
    cfg["shells"] = [
        dict(name=k, orbit="low_polar", spacecraft=k, phases=[p]) for k, p in (("weak", 0.0), ("strong", 0.1))
    ]
    cache = list(_hops(setup(cfg)))[0]
    weak, strong = "weak_p0_s0", "strong_p0_s0"
    assert cache[strong, weak] == pytest.approx(10 * cache[weak, strong])


# ---------------------------- Relay limit and choice ----------------------------


def test_relay_limit_holds_and_is_in_every_row(setup):
    s = setup(_config(crosslink_terminals=2))
    best = {}
    for limit in (0, 1, 2, wp.MAX_RELAYS):
        steps, summary = _run(s, max_relays=limit)
        assert {r["max_relays"] for r in [*steps, *summary]} == {limit}
        assert max(r["relays_used"] for r in steps) == max(r["most_relays_used"] for r in summary) <= limit
        assert all(r["relays_used"] == max(len(r["route"].split("->")) - 2, 0) for r in steps)
        best[limit] = np.array([r["best_mbps"] for r in steps])
        if limit == 0:
            assert all(r["best_mbps"] == r["direct_mbps"] for r in steps)
    assert np.all(best[0] <= best[1]) and np.all(best[1] <= best[2]) and np.all(best[2] <= best[6])
    assert best[0].sum() < best[1].sum() < best[2].sum()


def test_only_the_named_satellites_relay(setup):
    s = setup(_config())
    allowed = tuple(s.names[:2])
    steps, _ = _run(s, relays=allowed)
    used = {n for r in steps for n in r["route"].split("->")[1:-1]}
    assert used == set(allowed)
    assert {r["satellite"] for r in steps} == set(s.names)  # the others are still reported
    assert all(r["relays_used"] == 0 for r in _run(s, relays=())[0])


@pytest.mark.parametrize("bad", [{"max_relays": -1}, {"exclusion_deg": -1}, {"exclusion_deg": math.nan}])
def test_bad_options_raise(bad):
    with pytest.raises(ValueError, match=next(iter(bad))):
        wp.RouteSettings(**bad)


# ---------------------------- Failures ----------------------------


def _mc(n_samples=1, **probs):
    zero = {f"prob_{k}_failure": 0.0 for k in ("spacecraft", "prox", "isl", "dte", "pnt")}
    return MonteCarloSettings(True, n_samples, 0, **{**zero, **{f"prob_{k}_failure": v for k, v in probs.items()}})


def test_each_kind_of_failure_stops_only_its_own_hops():
    hops = {("a", "b"): 5.0, ("b", "a"): 5.0, ("b", "c"): 5.0, ("c", "b"): 5.0, ("b", "EARTH"): 3.0, ("c", "EARTH"): 4.0}
    before = dict(hops)
    none = dict(failed_satellites=[], failed_prox=[], failed_isl=[], failed_dte=[], failed_pnt=[])

    def best(source, **failed):
        working = wp._without_failures(hops, ScenarioEvents(**{**none, **failed}))
        return wp.widest_path_rate_bps(working, [source], ["a", "b", "c"], ["EARTH"])

    assert best("a") == (4.0, "a->b->c->EARTH")
    assert best("a", failed_dte=["b"]) == (4.0, "a->b->c->EARTH")  # b still passes data on
    assert best("a", failed_dte=["c"]) == (3.0, "a->b->EARTH")
    assert best("a", failed_isl=["b"]) == (0.0, "none")
    assert best("b", failed_isl=["b"]) == (3.0, "b->EARTH")  # and still reaches Earth itself
    assert best("a", failed_satellites=["c"]) == (3.0, "a->b->EARTH")
    assert best("c", failed_satellites=["c"]) == (0.0, "none")
    assert best("a", failed_prox=["b"], failed_pnt=["b"]) == (4.0, "a->b->c->EARTH")
    assert hops == before


def test_failures_are_redrawn_at_every_step_in_a_fixed_order(setup, monkeypatch):
    """Recomputed with a separate generator: one stream, every satellite, every sample, every step."""
    cfg = _config()
    probs = dict(spacecraft=0.2, prox=0.1, isl=0.3, dte=0.3, pnt=0.1)
    cfg["monte_carlo"].update(enabled=True, **{f"prob_{k}_failure": v for k, v in probs.items()})
    s = setup(cfg)
    relays = tuple(s.names[3:])  # leaving some out must not change the draws
    steps, _ = _run(s, relays=relays)
    rng = np.random.default_rng(3)
    patterns = []
    for t, cache in enumerate(_hops(s, wp.SUN_EXCLUSION_DEG)):
        rates = np.zeros((6, 15))
        for k in range(6):
            dead = {"isl": set(), "dte": set()}
            for n in s.names:
                if rng.random() < probs["spacecraft"]:
                    dead["isl"].add(n), dead["dte"].add(n)
                    continue
                for radio in ("prox", "isl", "dte", "pnt"):
                    if rng.random() < probs[radio]:
                        dead.setdefault(radio, set()).add(n)
            patterns.append((frozenset(dead["isl"]), frozenset(dead["dte"])))
            for i, n in enumerate(s.names):
                left = {h: r for h, r in cache.items() if (h[0] not in dead["dte"] if h[1] == wp.EARTH else not dead["isl"] & set(h))}
                rates[k, i] = wp.widest_path_rate_bps(left, [n], list(relays), [wp.EARTH])[0] / 1e6
        for i in range(15):
            row = steps[15 * t + i]
            assert row["mc_mean_mbps"] == pytest.approx(rates[:, i].mean(), abs=6e-4)
            assert row["mc_p5_mbps"] == pytest.approx(np.percentile(rates[:, i], 5), abs=6e-4)
            assert row["mc_pct_above_threshold"] == pytest.approx(100 * np.mean(rates[:, i] >= 10), abs=6e-3)
    assert len(set(patterns)) > 0.99 * len(patterns)  # not one draw kept for the run


def test_failures_change_neither_the_links_nor_the_results_without_them(setup):
    off = _run(setup(_config()))[0]
    cfg = _config()
    cfg["monte_carlo"]["enabled"] = True
    on = _run(setup(cfg))[0]
    assert all("mc_mean_mbps" not in r for r in off)
    assert [{k: v for k, v in r.items() if not k.startswith("mc_")} for r in on] == off
    assert any(r["mc_mean_mbps"] < r["best_mbps"] for r in on)


def test_certain_failure_gives_zero():
    hops = {("a", "EARTH"): 5.0}
    rng = np.random.default_rng(0)
    assert wp.run_mc_timestep(hops, ["a"], ["a"], _mc(2, spacecraft=1.0), rng).tolist() == [[0.0], [0.0]]
    assert wp.run_mc_timestep(hops, ["a"], ["a"], _mc(2), rng).tolist() == [[5.0], [5.0]]


def test_relay_limit_applies_to_failure_draws_too(setup):
    cfg = _config(crosslink_terminals=2)
    cfg["monte_carlo"]["enabled"] = True
    for name in cfg["monte_carlo"]:
        if name.startswith("prob_"):
            cfg["monte_carlo"][name] = 0.0
    for limit in (0, 1):
        steps = _run(setup(cfg), max_relays=limit)[0]
        assert all(r["mc_mean_mbps"] == pytest.approx(r["best_mbps"], abs=2e-3) for r in steps)


# ---------------------------- Command line and files ----------------------------


def _cli(monkeypatch, path, *args):
    monkeypatch.setattr(sys, "argv", ["widest_path_dte.py", str(path), *args])
    wp.main()


def _read(folder, name):
    (path,) = folder.glob(f"widest_path_{name}_*.csv")
    with path.open() as f:
        return path, list(csv.DictReader(f))


def test_command_line_shows_the_relay_limit_everywhere(setup, tmp_path, monkeypatch, capsys):
    s = setup(_config())
    _cli(monkeypatch, s.path, "--max-relays", "2", "--out", str(tmp_path / "out"))
    printed = capsys.readouterr().out
    assert "MAX RELAYS PER ROUTE: 2" in printed and "Most relays allowed per route: 2" in printed
    for name, count in (("steps", 15 * s.cov.n_steps), ("summary", 15)):
        path, rows = _read(tmp_path / "out", name)
        assert "max2relays" in path.name and len(rows) == count
        assert {r["max_relays"] for r in rows} == {"2"}


def test_summary_pools_the_steps(setup, tmp_path, monkeypatch):
    cfg = _config(dte_comms="ka_lunar_dte")
    s = setup(cfg)
    _cli(monkeypatch, s.path, "--out", str(tmp_path / "out"))
    _, steps = _read(tmp_path / "out", "steps")
    _, summary = _read(tmp_path / "out", "summary")
    for row in summary:
        mine = [r for r in steps if r["satellite"] == row["satellite"]]
        for kind in ("direct", "best"):
            rates = np.array([float(r[f"{kind}_mbps"]) for r in mine])
            assert float(row[f"{kind}_p50_mbps"]) == pytest.approx(np.percentile(rates, 50), abs=2e-3)
            assert float(row[f"{kind}_pct_above_threshold"]) == pytest.approx(100 * np.mean(rates >= 10), abs=6e-3)
        assert float(row["pct_time_relayed"]) == pytest.approx(100 * np.mean([r["relays_used"] != "0" for r in mine]), abs=6e-3)
        assert row["mc_p50_mbps"] == ""


def test_summary_pools_every_step_and_failure_draw(setup):
    cfg = _config()
    cfg["monte_carlo"].update(enabled=True, n_samples=4, prob_spacecraft_failure=0.3)
    s = setup(cfg)
    steps, summary = _run(s)
    rng = np.random.default_rng(3)
    mc = MonteCarloSettings.from_yaml_dict(cfg)
    draws = np.concatenate(
        [wp.run_mc_timestep(c, s.names, s.names, mc, rng) for c in _hops(s, wp.SUN_EXCLUSION_DEG)]
    ) / 1e6
    assert draws.shape == (4 * s.cov.n_steps, 15)
    for i, row in enumerate(summary):
        assert row["mc_mean_mbps"] == pytest.approx(draws[:, i].mean(), abs=6e-4)
        for p in (5, 50, 95):
            assert row[f"mc_p{p}_mbps"] == pytest.approx(np.percentile(draws[:, i], p), abs=6e-4)
        assert row["mc_pct_above_threshold"] == pytest.approx(100 * np.mean(draws[:, i] >= 10), abs=6e-3)


def test_defaults_and_options_reach_the_run(setup, tmp_path, monkeypatch):
    s = setup(_config())
    for args, want in (
        ([], wp.RouteSettings(6, 5.0, None)),
        (["--exclusion-deg", "20", "--relays", f"{s.names[0]}, {s.names[1]}"], wp.RouteSettings(6, 20.0, tuple(s.names[:2]))),
        (["--relays", "none"], wp.RouteSettings(6, 5.0, ())),
    ):
        seen = []
        monkeypatch.setattr(wp, "run", lambda path, settings, out: seen.append((settings, out)))
        _cli(monkeypatch, s.path, *args)
        assert seen == [(want, wp.DEFAULT_OUT_DIR)]


def test_sun_option_changes_a_real_run(setup):
    s = setup(_config(dte_comms="optical"))
    rule, none = (_run(s, exclusion_deg=x)[0] for x in (60.0, 0.0))
    assert {r["sun_exclusion_deg"] for r in rule} == {60.0}
    assert sum(r["direct_mbps"] for r in rule) < sum(r["direct_mbps"] for r in none)


def test_arrows_in_shell_names_are_rejected(setup, tmp_path):
    cfg = _config()
    cfg["shells"][0]["name"] = "A->B"
    s = setup(cfg)
    with pytest.raises(ValueError, match="->"):
        wp.run(s.path, wp.RouteSettings(), tmp_path / "out")


def test_every_design_of_a_sweep_is_run(setup, tmp_path, monkeypatch):
    cfg = _config()
    cfg["mode"] = "sweep"
    cfg["orbits"]["low_polar"]["inc_deg"] = [80, 85]
    s = setup(cfg)
    _cli(monkeypatch, s.path, "--out", str(tmp_path / "out"))
    _, rows = _read(tmp_path / "out", "summary")
    assert len(rows) == 30 and len({r["constellation_id"] for r in rows}) == 2


@pytest.mark.parametrize("args, error", [(["--relays", "nobody"], "nobody"), (["--max-relays", "-1"], "max_relays")])
def test_bad_command_line_values_stop_the_run(setup, tmp_path, monkeypatch, capsys, args, error):
    s = setup(_config())
    with pytest.raises((ValueError, SystemExit)) as e:
        _cli(monkeypatch, s.path, *args, "--out", str(tmp_path / "out"))
    assert error in str(e.value) + capsys.readouterr().err
    assert not (tmp_path / "out").exists()
