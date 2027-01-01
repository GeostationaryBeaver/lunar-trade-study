"""
Compare the geometry in src/ with oracle.py. Read-only: temporary files go to a temp directory.

    python for_agents/geometry/check_geometry.py                    built-in awkward orbits
    python for_agents/geometry/check_geometry.py --random 40        plus 40 random orbits
    python for_agents/geometry/check_geometry.py --config FILE      orbits, site and epoch from
                                                                    a YAML, on ~470 of its times

Use it after changing propagation, frames, visibility or PNT, or when adding an orbit source.
tests/ already covers the baseline constellation; this adds other orbits, sites and configs.
Without --config it also recomputes seven arrays of tests/data/geometry_reference.npz. Exit code 1 if anything disagrees.
"""
import argparse
import math
import os
import sys
import tempfile
from pathlib import Path

import numpy as np
import spiceypy as sp

import oracle as O

sys.path.insert(0, str(O.ROOT / "src"))
os.chdir(O.ROOT)  # src/ loads spice/ by relative path

import dte_performance as dte  # noqa: E402
import pnt_performance as pnt  # noqa: E402
from constellation import load_from_yaml_auto  # noqa: E402
from ephemeris import get_states, utc_to_et  # noqa: E402
from isl_performance import SatSatVisibilityOpts, compute_sat_sat_visibility  # noqa: E402
from roi_coverage import CoverageConfig, simulate_visible_ephemerides_roi  # noqa: E402

EPOCH = "2024-01-01T00:00:00"
SIGMA_RANGE_M, SIGMA_UP_M = 10.0, 1.0  # the gnss_10m preset
failures = 0


def report(name, error, tolerance):
    global failures
    worst = float(np.max(error, initial=0.0))
    ok = bool(np.all(np.isfinite(error)) and worst <= tolerance)
    failures += not ok
    print(f"{'ok  ' if ok else 'FAIL'} {name:46s} {worst:.2e} (tolerance {tolerance:.0e})")


def orbit(name, alt, e, inc, raan=0.0, argp=0.0, nu=0.0):
    return dict(name=name, altitude_km=float(alt), eccentricity=float(e), inclination_deg=float(inc),
                raan_deg=float(raan), arg_perigee_deg=float(argp), true_anomaly_deg=float(nu))


def walker():
    """The 3x5 constellation of simple_lunar_config.yaml."""
    return [orbit(f"W_p{k}_s{j}", 500, 0.001, 85, 120 * k, 0, (72 * j + 120 * k) % 360)
            for k in range(3) for j in range(5)]


AWKWARD = [
    orbit("equatorial_circular", 500, 0, 0, 40, 50, 60),  # the three angles must simply add
    orbit("retrograde_equatorial", 3000, 0.3, 180, 70, 80, 90),
    orbit("tiny_e_tiny_i", 500, 1e-12, 1e-9, 10, 20, 30),
    orbit("angles_past_360", 1500, 0.1, 60, 725, 400, 500),
    orbit("negative_angles", 1500, 0.1, 60, -30, -90, -170),
    orbit("low_polar", 100, 0, 90, 30, 0, 45),
    orbit("elliptic_e07_at_apolune", 8000, 0.7, 57, 120, 270, 180),
    orbit("near_halo_like_e09", 35000, 0.9, 90, 0, 90, 180),
]


def random_orbits(n, seed=0):
    rng = np.random.default_rng(seed)
    out = []
    for k in range(n):
        e = float(rng.choice([0, 0.001, 0.1, 0.4, 0.7, 0.9]))
        a = rng.uniform(O.R + 50, 12000) / (1 - e)  # perilune above the surface
        out.append(orbit(f"random_{k}", a - O.R, e, rng.uniform(0, 180), *rng.uniform(-180, 540, 3)))
    return out


def compare(label, sats, cfg, dte_emin_deg=0.0):
    print(f"\n{label}: {len(sats)} satellites, {cfg.n_steps} times")
    others = {s["orbit_type"] for s in sats if s.get("orbit_type", "kepler") != "kepler"}
    if others:
        raise SystemExit(f"oracle.py only has Kepler motion, not {sorted(others)}. Give it its own source of those states.")
    dt, ets, et0 = cfg.time_grid()
    r, v = O.states(sats, dt, et0)
    got_r, got_v = get_states(sats, ets, epoch_et=et0)
    report("satellite position (km)", np.abs(got_r - r), 1e-5)
    report("satellite velocity (km/s)", np.abs(got_v - v), 1e-8)
    part, _ = get_states(sats, ets[-3:], epoch_et=et0)
    report("same states from a slice of the times (km)", np.abs(part - r[-3:]), 1e-5)
    low = np.linalg.norm(r, axis=-1).min(axis=0) < O.R
    if low.any():
        print(f"     WARNING: {low.sum()} orbit(s) go below the surface; configs reject those, get_states does not")

    # Users: which satellites are up, where, and the position fix they give
    vis, _, meta = simulate_visible_ephemerides_roi(sats, cfg)
    points = O.roi_points(cfg.site_lat_deg, cfg.site_lon_deg_e, cfg.ROI)
    r_site, v_site = O.site_states(points, ets)
    el, rho = O.elevation(r, r_site)
    az = O.azimuth(r, points, ets)
    toward = (r[None] - r_site.transpose(1, 0, 2)[:, :, None]) / rho[..., None]
    rho_dot = ((v[None] - v_site.transpose(1, 0, 2)[:, :, None]) * toward).sum(-1)
    column = {s["name"]: j for j, s in enumerate(sats)}
    got = np.full((4, *el.shape), np.nan)
    for u, steps in enumerate(vis):
        for t, entries in enumerate(steps):
            for x in entries:
                got[:, u, t, column[x["sat_id"]]] = (
                    x["elev_deg"], x["az_deg"], x["rho_km"], x["rho_dot_km_s"])
    seen = np.isfinite(got[0])
    clear_cut = np.abs(el - cfg.emin_deg) > 1e-6
    report("satellites visible to users (mismatches)", ((seen != (el >= cfg.emin_deg)) & clear_cut).sum(), 0)
    turn = (got[1] - az + 180) % 360 - 180
    report("elevation below 89.9 deg (deg)", np.abs(got[0] - el)[seen & (el < 89.9)], 1e-6)
    # arcsin turns rounding of 1e-15 into about 3e-6 deg straight overhead, in both src/ and the oracle
    report("elevation near overhead (deg)", np.abs(got[0] - el)[seen & (el >= 89.9)], 2e-5)
    report("azimuth below 89.9 deg elevation (deg)", np.abs(turn)[seen & (el < 89.9)], 1e-4)
    report("range (km)", np.abs(got[2] - rho)[seen], 1e-5)
    report("range rate (km/s)", np.abs(got[3] - rho_dot)[seen], 1e-8)

    n = len(sats)
    sigma = pnt._compute_pnt_timeseries(
        vis, [True] * n, dict.fromkeys(range(n), SIGMA_RANGE_M), dict.fromkeys(range(n), SIGMA_UP_M),
        column, meta["enu"])[0]
    error, ill = np.zeros(sigma.shape), 0
    for u, t in np.ndindex(sigma.shape):
        up = r_site[t, u] / O.R
        expected, cond = O.pnt_sigma2d(toward[u, t][seen[u, t]], up, SIGMA_RANGE_M, SIGMA_UP_M)
        if cond > 1e13:  # the inverse is rounding noise here, so src/ reports no fix or a huge error
            ill += 1
        else:
            error[u, t] = abs(sigma[u, t] / expected - 1) / max(1e-6, 1e-14 * cond)
    report(f"PNT sigma2D, error / tolerance ({ill} skipped)", error, 1)

    # Earth and satellite-to-satellite line of sight
    margin, earth_range = O.limb_margin(r, O.earth(ets))
    visible, got_range = dte._earth_links(sats, cfg, dte_emin_deg)
    emin = max(dte_emin_deg, 0.0)
    clear_cut = np.abs(margin - emin) > 1e-6
    report("Earth visible (mismatches)", ((visible != (margin >= emin)) & clear_cut).sum(), 0)
    report("Earth range (km)", np.abs(got_range - earth_range), 1e-4)
    opts = SatSatVisibilityOpts(materialize=True)
    (feasible, isl_range, _), _, _ = compute_sat_sat_visibility(sats, cfg, opts=opts)
    pairs = list(zip(*np.triu_indices(n, 1)))
    gap = np.linalg.norm(r[:, :, None] - r[:, None], axis=-1)
    wrong = sum(
        feasible[t, i, j] == O.segment_blocked(r[t, i], r[t, j])
        for t in range(0, len(ets), max(1, len(ets) // 60)) for i, j in pairs if gap[t, i, j] > 1e-3)
    report("ISL line of sight, ~60 times (mismatches)", wrong, 0)
    report("ISL range (km)", np.abs(isl_range - gap), 1e-5)


def config(lat=-85.0, lon=0.0, days=1.0, step=5000.0):
    return CoverageConfig(15.0, days, step, lat, lon, 500.0, EPOCH)


def check_spk():
    """States written to an SPK and read back: the round trip a future SPK backend has to match."""
    print("\nSPK round trip")
    et0 = utc_to_et(EPOCH)
    nodes = et0 + np.arange(0, 86400.0, 60.0)
    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / "sats.bsp"
        O.write_spk(path, *O.states(AWKWARD, nodes - et0, et0), nodes)
        sp.furnsh(str(path))
        between = nodes[100:-100:7] + 23.0
        got = np.stack([sp.spkezr(str(-900 - j), between, "J2000", "NONE", "MOON")[0]
                        for j in range(len(AWKWARD))], axis=1)
        sp.unload(str(path))
    r, _ = get_states(AWKWARD, between, epoch_et=et0)
    report("get_states against SPK between 60 s nodes (km)", np.abs(got[..., :3] - r), 1e-5)


def check_test_data():
    print("\ntests/data/geometry_reference.npz")
    ref = np.load(O.ROOT / "tests" / "data" / "geometry_reference.npz")
    et0 = utc_to_et(EPOCH)
    ets = et0 + ref["dt"]
    r, v = O.states(walker(), ref["dt"], et0)
    points = O.roi_points(-85, 0, 500)
    r_site, _ = O.site_states(points, ets)
    el, rho = O.elevation(r, r_site)
    fleet = walker() + [AWKWARD[7], AWKWARD[6], AWKWARD[5]]
    margin, earth_range = O.limb_margin(O.states(fleet, ref["dt"], et0)[0], O.earth(ets))
    for key, value in dict(walker_r=r, elev_deg=el, az_deg=O.azimuth(r, points, ets), rho_km=rho,
                           r_earth=O.earth(ets), earth_margin_deg=margin, earth_range_km=earth_range).items():
        report(key, np.abs(ref[key] - value), 1e-6)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--random", type=int, default=0, metavar="N")
    parser.add_argument("--config", type=Path)
    invoked_from = os.environ.get("PWD", ".")
    args = parser.parse_args()
    if args.config:
        path = Path(invoked_from) / args.config
        base = CoverageConfig.from_yaml(path)
        step = max(base.step_s, base.duration_lunar_days * O.LUNAR_DAY / 470)
        cfg = CoverageConfig(base.emin_deg, base.duration_lunar_days, step, base.site_lat_deg,
                             base.site_lon_deg_e, base.ROI, base.epoch)
        loaded = load_from_yaml_auto(path)
        emin = dte.DteSettings.from_yaml(path).emin_deg
        for c in loaded if isinstance(loaded, list) else [loaded]:
            compare(c.name or path.stem, c.to_satellite_dicts(), cfg, emin)
    else:
        compare("Baseline constellation, 85 S", walker(), config())
        compare("Awkward orbits, south pole", AWKWARD, config(lat=-90.0), 5.0)
        compare("Awkward orbits, far side, 12 lunar days", AWKWARD, config(20.0, 211.0, 12.0, 60000.0), -3.0)
        if args.random:
            compare("Random orbits", random_orbits(args.random), config(37.0, 140.0))
        check_spk()
        check_test_data()
    print(f"\n{'ALL OK' if not failures else f'{failures} FAILED'}")
    sys.exit(bool(failures))
