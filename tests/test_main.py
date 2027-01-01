"""
Runs main.py end to end.

The expected numbers are worked out here from the stored reference geometry (see
test_reference.py), with this file's own link budget, failure draws, routing and
position-error formula. Only the hardware presets come from the source.
"""

import csv
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest
import yaml

import main
import network_performance as net
from constants import LUNAR_DAY_SECONDS
from constellation import load_from_yaml_auto
from presets import CROSSLINK_PRESETS, DTE_PRESETS, PNT_PRESETS, PROXIMITY_PRESETS
from test_links import CONFIG
from test_reference import REF

ROOT = Path(__file__).resolve().parents[1]
DTE_EMIN_DEG = 30.0
SEED = 27

# The planes of the reference 3x5 Walker constellation, one spacecraft type per plane.
# 14 terminals reach every other satellite, so link selection plays no part here.
FLEET = [
    dict(proximity_comms="x_band", crosslink_comms="optical", dte_comms="none", pnt_payload="gnss_5m"),
    dict(proximity_comms="none", crosslink_comms="optical", dte_comms="ka_lunar_dte", pnt_payload="gnss_10m"),
    dict(proximity_comms="x_band_compact", crosslink_comms="ka_band", dte_comms="ka_lunar_dte", pnt_payload="none"),
]
FAILURES = dict(spacecraft=0.1, prox=0.15, isl=0.3, dte=0.3, pnt=0.15)


REQUIREMENTS = [  # limits that split the samples of this fleet
    dict(id=i, name=i, category="test", metrics=m, unit=u, availability_pct=95, source="test", placeholder=True, **limit)
    for i, m, u, limit in [
        ("COMM-01", ["u2u_mbps", "u2d_mbps"], "Mbps", {"at_least": 100}),
        ("COMM-02", ["dte_mbps"], "Mbps", {"at_least": 250}),
        ("PNT-01", ["pnt_m"], "m", {"at_most": 30}),
    ]
]


def _config(dte_emin_deg=DTE_EMIN_DEG):
    cfg = yaml.safe_load(CONFIG.read_text())
    cfg["sim_settings"].update(
        # The scene and times of the reference geometry, whatever the shipped config has
        epoch="2024-01-01T00:00:00", site_lat_deg=-85.0, site_lon_deg_e=0.0, ROI=500.0, emin_deg=15.0,
        duration_lunar_days=2.3e6 / LUNAR_DAY_SECONDS, step_s=150000,
        prox_losses=[2.0, 1.0], isl_losses=[20.0, 12.0],
    )
    cfg["dte_settings"].update(
        emin_deg=dte_emin_deg, selection_rule="best_link", losses=[3.0]
    )
    cfg["monte_carlo"].update(
        enabled=True, n_samples=5, random_seed=SEED,
        **{f"prob_{k}_failure": p for k, p in FAILURES.items()},
    )
    cfg["spacecraft"] = [
        {"id": f"SC{k}", "bus": "xl", "crosslink_terminals": 14, **sc} for k, sc in enumerate(FLEET)
    ]
    cfg["orbits"] = {
        f"polar{k}": dict(sma_km=2237.4, ecc=0.001, inc_deg=85, raan_deg=120 * k, argp_deg=0) for k in range(3)
    }
    cfg["shells"] = [
        dict(name=f"P{k}", orbit=f"polar{k}", spacecraft=f"SC{k}",
             true_anomalies_deg=[120 * k + 72 * j for j in range(5)])
        for k in range(3)
    ]
    return cfg


def _write(workdir, cfg, name="fleet", requirements=REQUIREMENTS):
    """Save this config and its requirements file; return the config's path."""
    limits = workdir / "requirements.yaml"
    limits.write_text(yaml.safe_dump({"requirements": requirements}))
    path = workdir / f"{name}.yaml"
    path.write_text(yaml.safe_dump({**cfg, "requirements": str(limits)}))
    return path


def _run(monkeypatch, workdir, cfg, name="fleet", module=main, output="main_runs", args=(), requirements=REQUIREMENTS):
    """Run a CLI on this config inside workdir and return the rows of its CSV."""
    workdir.mkdir(exist_ok=True)
    path = _write(workdir, cfg, name, requirements)
    monkeypatch.setattr("sys.argv", ["prog", str(path), *args])
    monkeypatch.chdir(workdir)  # results/ is relative to the working directory
    module.main()
    return _rows(workdir, output)


def _rows(workdir, output="main_runs"):
    (out,) = (workdir / "results" / output).glob("*.csv")
    with out.open() as f:
        return list(csv.DictReader(f))


# ---------------------------- Independent expectation ----------------------------


def _rate_mbps(tx, rx, d_km, loss_db):
    """Friis link budget: transmitter power, aperture and losses; receiver aperture and noise."""
    received_w = (
        tx.tx_power_w * tx.tx_effective_aperture_m2 * rx.rx_effective_aperture_m2
        / (tx.wavelength_m * d_km * 1e3) ** 2
        / tx.derating_factor_linear / 10 ** (loss_db / 10)
    )
    if rx.photons_per_bit is not None:
        joules_per_bit = rx.photons_per_bit * 6.62607015e-34 * 299792458.0 / tx.wavelength_m
    else:
        joules_per_bit = 1.380649e-23 * rx.noise_temp_K * 10 ** (rx.required_ebn0_db / 10)
    return min(received_w / joules_per_bit, tx.max_rate_bps or np.inf, rx.max_rate_bps or np.inf) / 1e6


def _draw_working(rng=None):
    """Preset names of each satellite's working payloads in one sample; no rng, no failures."""
    fleet = []
    for sat in range(15):
        payloads = {k.split("_")[0]: v for k, v in FLEET[sat // 5].items() if v != "none"}
        if rng is not None and rng.random() < FAILURES["spacecraft"]:
            payloads = {}
        elif rng is not None:
            for kind, key in (("prox", "proximity"), ("isl", "crosslink"), ("dte", "dte"), ("pnt", "pnt")):
                if rng.random() < FAILURES[kind]:
                    payloads.pop(key, None)
        fleet.append(payloads)
    return fleet


def _best_routes(isl):
    """Widest-path capacity between every pair of satellites, by brute-force relaxation."""
    best = isl.copy()
    np.fill_diagonal(best, np.inf)
    for k in range(len(best)):
        best = np.maximum(best, np.minimum(best[:, k, None], best[None, k, :]))
    return best


def _sigma_2d(el_deg, az_deg, sigmas):
    """Horizontal error from ranging to these satellites plus a 1 m height constraint."""
    if len(el_deg) < 2:
        return 1e6
    el, az = np.radians(el_deg), np.radians(az_deg)
    H = np.column_stack([np.cos(el) * np.sin(az), np.cos(el) * np.cos(az), np.sin(el)])
    C = np.linalg.inv(H.T @ H / max(sigmas) ** 2 + np.diag([0.0, 0.0, 1.0]))
    return min(np.sqrt(C[0, 0] + C[1, 1]), 1e6)


def _expected_sample(fleet, dte_emin_deg):
    """All (u2u, u2d, dte, pnt) values of one sample, over users and timesteps."""
    visible = REF["elev_deg"] >= 15.0
    earth = REF["earth_margin_deg"][:, :15] >= dte_emin_deg
    u2u, u2d, dte, pnt = [], [], [], []
    for t in range(visible.shape[1]):
        r = REF["walker_r"][t]
        isl = np.zeros((15, 15))
        for i, a in enumerate(fleet):
            for j, b in enumerate(fleet):
                same = "crosslink" in a and a["crosslink"] == b.get("crosslink")
                if i != j and same and REF["isl_feasible"][t, i, j]:
                    p = CROSSLINK_PRESETS[a["crosslink"]]
                    isl[i, j] = _rate_mbps(p, p, np.linalg.norm(r[i] - r[j]), 32.0)
        routes = _best_routes(isl)
        user = np.zeros((4, 15))
        for u in range(4):
            for s, sat in enumerate(fleet):
                if "proximity" in sat and visible[u, t, s]:
                    p = PROXIMITY_PRESETS[sat["proximity"]]
                    user[u, s] = _rate_mbps(p, p, REF["rho_km"][u, t, s], 3.0)
        reach = np.array([np.minimum(user[u][:, None], routes).max(axis=0) for u in range(4)])
        relay = np.array(["dte" in sat for sat in fleet]) & earth[t]
        u2d += [max(reach[u][relay], default=0.0) for u in range(4)]
        u2u += [np.minimum(reach[a], user[b]).max() for a in range(4) for b in range(4) if a != b]
        p = DTE_PRESETS["ka_lunar_dte"]
        ranges = REF["earth_range_km"][t, :15][relay]
        dte.append(max((_rate_mbps(p, p, d, 3.0) for d in ranges), default=0.0))
        for u in range(4):
            used = [s for s, sat in enumerate(fleet) if "pnt" in sat and visible[u, t, s]]
            sigmas = [PNT_PRESETS[fleet[s]["pnt"]].sigma_range_m for s in used]
            pnt.append(_sigma_2d(REF["elev_deg"][u, t, used], REF["az_deg"][u, t, used], sigmas))
    return [np.array(x) for x in (u2u, u2d, dte, pnt)]


def _expected_row(dte_emin_deg=DTE_EMIN_DEG):
    rng = np.random.default_rng(SEED)
    samples = [_expected_sample(_draw_working(rng), dte_emin_deg) for _ in range(5)]
    row = {}
    for k, (name, unit, limit) in enumerate(
        [("u2u", "mbps", 100), ("u2d", "mbps", 100), ("dte", "mbps", 250), ("pnt", "m", 30)]
    ):
        met = [100 * np.mean(s[k] <= limit if name == "pnt" else s[k] >= limit) for s in samples]
        row.update({f"{name}_pct_p{p}": np.percentile(met, p) for p in (0, 50, 100)})
        pooled = np.concatenate([s[k] for s in samples])
        row.update({f"{name}_{unit}_p{p}": np.percentile(pooled, p) for p in (5, 50, 95)})
        row[f"{name}_pct_threshold"] = np.mean(met)
    row["avg_p50"] = np.mean([row[f"{n}_pct_p50"] for n in ("u2u", "u2d", "dte", "pnt")])
    return row


def test_monte_carlo_run_matches_independent_results(monkeypatch, tmp_path):
    expected = _expected_row()
    # The case is only useful if samples differ and the DTE mask changes the relays.
    for name in ("u2u", "u2d", "dte", "pnt"):
        p0, p50, p100 = (expected[f"{name}_pct_p{p}"] for p in (0, 50, 100))
        assert p0 < p50 < p100, name
    assert _expected_row(dte_emin_deg=0.0)["u2d_pct_threshold"] > expected["u2d_pct_threshold"] + 1

    (row,) = _run(monkeypatch, tmp_path, _config())
    got = {k: float(row[k]) for k in expected}
    assert got == {k: pytest.approx(v, abs=0.0051, rel=1e-6) for k, v in expected.items()}


def test_network_cli_matches_independent_results(monkeypatch, tmp_path):
    emin = 90.0
    u2u, u2d, _, _ = _expected_sample(_draw_working(), emin)
    assert _expected_sample(_draw_working(), 0.0)[1].mean() > u2d.mean() + 1 > 1
    (row,) = _run(
        monkeypatch, tmp_path, _config(emin), module=net, output="network_runs", args=["--save-csv"]
    )
    for name, values in (("user", u2u), ("dte", u2d)):
        assert float(row[f"user_to_{name}_mean_mbps"]) == pytest.approx(values.mean())
        assert float(row[f"user_to_{name}_pct_ge_threshold"]) == pytest.approx(100 * np.mean(values >= 100))


def test_every_tool_reads_its_own_limit_from_the_requirements_file(monkeypatch, tmp_path):
    import dte_performance
    import pnt_performance
    import prox_performance

    cfg = _config()
    cfg["monte_carlo"]["enabled"] = False
    base = dict(name="x", category="test", availability_pct=95, source="test", placeholder=True)
    limits = [
        dict(base, id="A", metrics=["u2u_mbps"], at_least=1210, unit="Mbps"),
        dict(base, id="B", metrics=["u2d_mbps"], at_least=1500, unit="Mbps"),
        dict(base, id="C", metrics=["dte_mbps"], at_least=250, unit="Mbps"),
        dict(base, id="D", metrics=["pnt_m"], at_most=40, unit="m"),
    ]

    def run(name, module, output, args=("--save-csv",)):
        return _run(monkeypatch, tmp_path / name, cfg, module=module, output=output, args=args, requirements=limits)[0]

    u2u, u2d, dte, pnt = _expected_sample(_draw_working(), DTE_EMIN_DEG)
    share = {"u2u": u2u >= 1210, "u2d": u2d >= 1500, "dte": dte >= 250, "pnt": pnt <= 40}
    share = {k: 100 * np.mean(v) for k, v in share.items()}
    # Only useful if a swapped or old limit would change the answer
    assert share["u2u"] != 100 * np.mean(u2u >= 1500) and share["u2d"] != 100 * np.mean(u2d >= 1210)
    row = run("main", main, "main_runs", ())
    assert {k: float(row[f"{k}_pct_threshold"]) for k in share} == {k: pytest.approx(v, abs=0.0051) for k, v in share.items()}
    row = run("network", net, "network_runs")
    assert float(row["user_to_user_pct_ge_threshold"]) == pytest.approx(share["u2u"])
    assert float(row["user_to_dte_pct_ge_threshold"]) == pytest.approx(share["u2d"])
    assert (float(row["threshold_mbps"]), float(row["u2d_threshold_mbps"])) == (1210, 1500)
    assert float(run("dte", dte_performance, "dte_runs")["threshold_mbps"]) == 250
    assert float(run("pnt", pnt_performance, "pnt_runs")["threshold_m"]) == 40
    assert float(run("prox", prox_performance, "prox_runs")["threshold_mbps"]) == 1210


def test_single_value_metrics_match_their_csv_columns(monkeypatch, tmp_path):
    from requirements import METRICS

    single = {name: m for name, m in METRICS.items() if not m.over_time}
    extra = [
        dict(id=f"ONE-{k}", name=name, category="test", metrics=[name], unit=m.unit, source="test", placeholder=True, at_most=1)
        for k, (name, m) in enumerate(single.items())
    ]
    (row,) = _run(monkeypatch, tmp_path, _config(), requirements=[*REQUIREMENTS, *extra])
    for k, name in enumerate(single):
        assert float(row[f"req_ONE-{k}_score"]) == pytest.approx(float(row[name]), abs=0.051), name


# ---------------------------- Sweeps and variants ----------------------------


def _results(row):
    return {k: v for k, v in row.items() if k != "config_name"}


def _small_config():
    cfg = _config(0.0)
    cfg["monte_carlo"]["enabled"] = False
    cfg["sim_settings"].update(prox_losses=[], isl_losses=[])
    for sc in cfg["spacecraft"]:
        sc["crosslink_comms"] = "optical"
    return cfg


def test_sweep_rows_match_the_same_designs_run_alone(monkeypatch, tmp_path):
    orbit = dict(sma_km=5737.4, ecc=0.5, inc_deg=60)
    cfg = _small_config()
    cfg["shells"] = [dict(name="S", orbit="o", spacecraft="SC0", true_anomalies_deg=[0, 120, 240])]
    alone = [
        _run(monkeypatch, tmp_path / f"{raan}_{argp}",
             {**cfg, "orbits": {"o": {**orbit, "raan_deg": raan, "argp_deg": argp}}})[0]
        for raan in (10, 100) for argp in (0, 90)
    ]
    assert len({(r["u2u_mbps_p95"], r["pnt_m_p5"]) for r in alone}) == 4  # each one matters
    swept = {"o": {**orbit, "raan_deg": [10, 100], "argp_deg": [0, 90]}}
    rows = _run(monkeypatch, tmp_path / "sweep", {**cfg, "mode": "sweep", "orbits": swept})
    assert len({r["constellation_id"] for r in rows}) == 4
    by_value = lambda r: sorted(r.items())  # noqa: E731
    assert sorted(map(_results, rows), key=by_value) == sorted(map(_results, alone), key=by_value)


def test_variant_rows_are_named_and_match_the_same_designs_run_alone(monkeypatch, tmp_path):
    cfg = _small_config()
    cfg["orbits"]["polar1"]["sma_km"] = 4737.4
    low, high = cfg["shells"][:2]

    def shells(low_id, high_id):
        return [{**low, "spacecraft": low_id}, {**high, "spacecraft": high_id}]

    designs_cfg = dict(cfg)
    designs = {
        "mixed_SC0_SC1": shells("SC0", "SC1"),
        "mixed_SC2_SC1": shells("SC2", "SC1"),
        "swapped": shells("SC1", "SC0"),
    }
    variants = [
        {"name": "mixed", "shells": shells(["SC0", "SC2"], "SC1")},
        {"name": "swapped", "shells": shells("SC1", "SC0")},
    ]
    del designs_cfg["shells"]
    rows = _run(monkeypatch, tmp_path / "variants", {**designs_cfg, "mode": "variants", "variants": variants})
    assert [r["config_name"] for r in rows] == list(designs)
    for row in rows:
        name = row["config_name"]
        (alone,) = _run(monkeypatch, tmp_path / name, {**cfg, "shells": designs[name]})
        assert _results(row) == _results(alone)


# ---------------------------- CSV columns ----------------------------


@pytest.mark.parametrize("monte_carlo", [True, False])
def test_each_requirement_adds_two_columns_and_changes_nothing_else(monkeypatch, tmp_path, monte_carlo):
    cfg = _config()
    cfg["monte_carlo"].update(enabled=monte_carlo, n_samples=2)
    base = dict(category="test", source="test", placeholder=True)
    extra = [
        # the same metric again, with a limit every sample meets
        dict(base, id="COMM-09", name="a", metrics=["u2u_mbps"], at_least=0, unit="Mbps", availability_pct=100),
        dict(base, id="MASS-01", name="b", metrics=["total_wet_mass_kg"], at_most=1, unit="kg"),
        dict(base, id="SCI-01", name="c", metrics=["ice_map_m"], at_most=5, unit="m", not_yet_modelled=True),
    ]
    (before,) = _run(monkeypatch, tmp_path / "a", cfg)
    (after,) = _run(monkeypatch, tmp_path / "b", cfg, requirements=[*REQUIREMENTS, *extra])
    assert {k: after[k] for k in before} == before
    assert {k: v for k, v in after.items() if k not in before} == {
        "req_COMM-09_score": "100.0000", "req_COMM-09_status": "pass",
        "req_MASS-01_score": after["req_MASS-01_score"],  # checked below
        "req_MASS-01_status": "fail",
        "req_SCI-01_score": "", "req_SCI-01_status": "not evaluated",
    }
    assert float(after["req_MASS-01_score"]) == pytest.approx(float(after["total_wet_mass_kg"]), abs=0.051)
    # Existing columns agree with the new ones
    worst = min(float(after["u2u_pct_threshold"]), float(after["u2d_pct_threshold"]))
    assert float(after["req_COMM-01_score"]) == pytest.approx(worst, abs=0.0051)
    for name, column in (("COMM-02", "dte"), ("PNT-01", "pnt")):
        assert float(after[f"req_{name}_score"]) == pytest.approx(float(after[f"{column}_pct_threshold"]), abs=0.0051)
        assert after[f"req_{name}_status"] == ("pass" if float(after[f"req_{name}_score"]) >= 95 else "fail")


def test_csv_fits_any_number_of_types_and_describes_each_shell(monkeypatch, tmp_path):
    cfg = _small_config()
    sc = cfg["spacecraft"][0]
    cfg["spacecraft"] = [{**sc, "id": f"T{k}"} for k in range(8)]  # the last one is unused
    cfg["orbits"] = {"low": dict(sma_km=1752.4, ecc=0, inc_deg=90), "high": dict(sma_km=4000, ecc=0.5, inc_deg=60)}
    cfg["shells"] = [
        dict(name=f"S{k}", orbit="high" if k else "low", spacecraft=f"T{k}", phases=[k / 7]) for k in range(7)
    ]
    (row,) = _run(monkeypatch, tmp_path, cfg)
    assert [row[f"spacecraft_{k + 1}_id"] for k in range(7)] == [f"T{k}" for k in range(7)]
    assert "spacecraft_8_id" not in row and "shell_8_name" not in row
    assert row["low_periapsis"] == "True"
    assert (row["shell_1_low_periapsis"], row["shell_2_low_periapsis"]) == ("True", "False")
    assert (row["shell_1_spherical"], row["shell_2_spherical"]) == ("True", "False")
    assert float(row["shell_2_periapsis_alt_km"]) == pytest.approx(2000 - 1737.4)
    assert (row["shell_2_orbit"], float(row["shell_2_argp_deg"])) == ("high", 0.0)


def test_designs_of_different_sizes_share_one_csv(monkeypatch, tmp_path, capsys):
    cfg = _small_config()
    shells = cfg.pop("shells")
    cfg["orbits"]["polar2"] = dict(sma_km=1752.4, ecc=0.001, inc_deg=85, raan_deg=240, argp_deg=7)
    cfg.update(mode="variants", variants=[{"name": "one", "shells": shells[:1]}, {"name": "three", "shells": shells}])
    one, three = _run(monkeypatch, tmp_path, cfg)
    assert (one["shell_3_name"], one["spacecraft_3_id"]) == ("", "")
    assert (three["shell_3_name"], three["spacecraft_3_id"]) == ("P2", "SC2")
    expected = dict(
        orbit="polar2", spacecraft="SC2", n_sats=5, n_planes=1, spherical=False, low_periapsis=True,
        layout="0: " + " ".join(f"{(2 / 3 + j / 5) % 1:.3f}" for j in range(5)), periapsis_alt_km=13.2476, apoapsis_alt_km=16.7524, orbit_type="kepler",
        sma_km=1752.4, ecc=0.001, inc_deg=85.0, raan_deg=240.0, argp_deg=7.0,
    )
    got = expected.pop("layout").split(" ")[1:], three.pop("shell_3_layout").split(" ")[1:]
    np.testing.assert_allclose(*[[float(x) for x in side] for side in got], atol=2e-3)
    assert {k: three[f"shell_3_{k}"] for k in expected} == {k: str(v) for k, v in expected.items()}
    assert "LOW PERIAPSIS in shell P2" in capsys.readouterr().out


# ---------------------------- Errors ----------------------------


@pytest.mark.parametrize(
    "function, call, where",
    [
        ("run_network_throughput_for_constellation", 2, "network evaluation failed for constellation {id}, sample 1"),
        ("run_dte_for_constellation", 2, "DTE evaluation failed for constellation {id}, sample 1"),
        ("run_pnt_for_constellation", 2, "PNT evaluation failed for constellation {id}, sample 1"),
        ("run_cost_for_constellation", 1, "cost evaluation failed for constellation {id}"),
        ("compute_dte_visibility_fractions", 1, "DTE duty factor evaluation failed for constellation {id}"),
    ],
)
def test_an_error_stops_the_run_and_keeps_finished_rows(monkeypatch, tmp_path, function, call, where):
    """Two constellations; `function` fails on its given call for the second one."""
    cfg = _config()
    cfg["mode"] = "sweep"
    cfg["monte_carlo"]["n_samples"] = 2
    cfg["shells"] = [cfg["shells"][1]]
    cfg["orbits"]["polar1"]["sma_km"] = [2237.4, 2337.4]
    real, calls = getattr(main, function), []

    def broken(*args, **kwargs):
        constel = kwargs.get("constel") or args[0]
        if constel.shells[0].orbit.sma_km == 2337.4:
            calls.append(1)
            if len(calls) == call:
                raise KeyError("boom")
        return real(*args, **kwargs)

    monkeypatch.setattr(main, function, broken)
    with pytest.raises(RuntimeError) as error:
        _run(monkeypatch, tmp_path, cfg, args=["--quiet"])
    _write(tmp_path, cfg)
    ids = [c.identifier for c in load_from_yaml_auto(tmp_path / "fleet.yaml")]
    assert ids[0] != ids[1]
    assert str(error.value) == where.format(id=ids[1]) + ": KeyError: 'boom'"
    assert [r["constellation_id"] for r in _rows(tmp_path)] == [ids[0]]


def test_a_failed_run_has_a_nonzero_exit_code(tmp_path):
    cfg = _config()
    cfg["spacecraft"][0]["dte_comms"] = "no_such_radio"
    _write(tmp_path, cfg, "bad")
    (tmp_path / "spice").symlink_to(ROOT / "spice")
    run = subprocess.run(
        [sys.executable, str(ROOT / "src" / "main.py"), "bad.yaml", "--quiet"],
        cwd=tmp_path, capture_output=True, text=True,
    )
    assert run.returncode != 0
    assert "SC0" in run.stderr and "no_such_radio" in run.stderr
