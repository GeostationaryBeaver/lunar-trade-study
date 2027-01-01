"""
Check and time the array kernels against the current src/.

    python for_agents/perf/bench.py check             # equivalence on awkward cases, about 30 s
    python for_agents/perf/bench.py kernels 15        # each hot spot: src/ vs NumPy vs Numba (15 or 40 satellites)
    python for_agents/perf/bench.py mc 15 -n 3        # whole Monte Carlo samples, geometry computed once
    python for_agents/perf/bench.py mc 40 --days 6.78 --fast-only     # 80k timesteps: time and memory

Every mode compares results with src/ first and stops on a mismatch, except with --fast-only.
"""
import argparse, contextlib, copy, dataclasses, io, os, resource, time

from common import CONFIG, enter_scratch_dir
import numpy as np, numba, yaml

import dte_performance as dte, isl_performance as isl, monte_carlo as mc
import network_performance as net, pnt_performance as pnt, roi_coverage as roi
import ephemeris, kernels as K
from constellation import load_from_yaml_auto
from presets import CROSSLINK_PRESETS, DTE_PRESETS, PNT_PRESETS, PROXIMITY_PRESETS

THREADS = numba.get_num_threads()
NO_FAILURES = mc.ScenarioEvents([], [], [], [], [])


class Case:
    def __init__(self, raw):
        self.raw = raw
        self.path = f"{time.time_ns()}.yaml"
        with open(self.path, "w") as f:
            yaml.safe_dump(raw, f)
        self.cov = roi.CoverageConfig.from_yaml(self.path)
        self.dte = dte.DteSettings.from_yaml(self.path)
        self.con = load_from_yaml_auto(self.path)
        self.sats = self.con.to_satellite_dicts()
        self.names = ephemeris.satellite_ids(self.sats)
        sim = raw["sim_settings"]
        self.prox_loss, self.isl_loss = sum(sim["prox_losses"]), sum(sim["isl_losses"])

    def states(self):
        _, et, epoch = self.cov.time_grid()
        return (ephemeris.get_states(self.sats, et, epoch)[0], *roi._site_states(roi.roi_user_points(self.cov), et)[::2])


def load(size, days=None):
    raw = yaml.safe_load(CONFIG[size].read_text())
    if days:
        raw["sim_settings"]["duration_lunar_days"] = days
    return Case(raw)


# ---------------------------- the fast evaluator ----------------------------
class Fast:
    """Everything that does not depend on failures, computed once; then one call per sample."""

    def __init__(self, case):
        c = case
        by_id = {s["id"]: s for s in c.raw["spacecraft"]}
        craft = [by_id[s["spacecraft_id"]] for s in c.sats]
        params = lambda key, presets: [presets.get(s.get(key) or "none") for s in craft]
        self.case, self.names, self.rule = c, c.names, c.dte.selection_rule

        r_sat, r_site, enu = c.states()
        rho, self.los, self.vis = K.geom_nb(r_sat, r_site, enu, c.cov.emin_deg)
        k, cap = np.array([K.rate_constants(p, c.prox_loss) for p in params("proximity_comms", PROXIMITY_PRESETS)]).T
        self.A = np.where(self.vis, np.minimum(k / (rho * 1e3) ** 2, cap), 0.0)

        self.rng = K.pairs_nb(r_sat)
        self.left = K.steps_left_nb(self.rng)
        self.pc = K.pair_constants(params("crosslink_comms", CROSSLINK_PRESETS), c.isl_loss)
        by_name = net._isl_terminals_by_sat(c.con, c.raw)
        self.terminals = np.array([by_name[n] for n in c.names])

        visible, dist = dte._earth_links(c.sats, c.cov, c.dte.emin_deg)
        k, cap = np.array([K.rate_constants(p, sum(c.dte.losses_db)) for p in params("dte_comms", DTE_PRESETS)]).T
        self.relay = visible & (k > 0)
        self.trunk = np.where(self.relay, np.minimum(k / (dist * 1e3) ** 2, cap), 0.0)

        pn = params("pnt_payload", PNT_PRESETS)
        self.sr = np.array([p.sigma_range_m if p else 0.0 for p in pn])
        self.su = np.array([p.sigma_U_m if p else 0.0 for p in pn])

    def sample(self, ev, chunk=4000):
        """u2u, u2d, DTE (Mbps) and sigma2d (m), in the order src/ returns them; repaired timesteps."""
        dead = set(ev.failed_satellites)
        alive = lambda failed: np.array([n not in dead and n not in failed for n in self.names])
        prox, link, earth, nav = map(alive, (ev.failed_prox, ev.failed_isl, ev.failed_dte, ev.failed_pnt))
        i, j = np.triu_indices(len(self.names), 1)
        pc = np.where((link[i] & link[j])[:, None], self.pc, 0.0)  # not a product: a cap can be inf
        T, U = self.A.shape[:2]
        terminals = self.terminals * link  # a failed ISL leaves no working terminals
        u2d, u2u, repaired, held = np.empty((T, U)), np.empty((T, U, U)), 0, None
        for a in range(0, T, chunk):  # chunks keep the (T,P) capacity arrays small
            c = slice(a, a + chunk)
            cij, cji = K.isl_caps_nb(self.rng[c], pc)
            chosen, n = K.select_nb(self.rng[c], cij, cji, self.left[c], terminals, held)
            held = chosen[-1]
            u2d[c], u2u[c] = K.route_nb(cij, cji, chosen, self.A[c] * prox, self.relay[c] & earth)
            repaired += n
        trunk = self.trunk * earth
        trunk = trunk.max(1) if self.rule == "best_link" else trunk.sum(1)
        s2 = K.pnt_nb(self.los, self.vis & nav & (self.sr > 0), self.sr, self.su)[0]
        return (u2u[:, ~np.eye(U, dtype=bool)].ravel() / 1e6, u2d.ravel() / 1e6, trunk / 1e6, s2.T.ravel()), repaired


def current(case, ev):
    con, cfg = mc.apply_events_to_constellation_and_config(case.con, case.raw, ev)
    with contextlib.redirect_stdout(io.StringIO()):
        a = net.run_network_throughput_for_constellation(
            case.path, con, cfg, case.cov, u2u_threshold_mbps=10.0, u2d_threshold_mbps=10.0,
            dte_emin_deg=case.dte.emin_deg, prox_losses_db=case.prox_loss, isl_losses_db=case.isl_loss)
        b = dte.run_dte_for_constellation(con, cfg, case.cov, case.dte)
        c = pnt.run_pnt_for_constellation(con, cfg, case.cov, 10.0)
    return a.user_to_user_samples_mbps, a.user_to_dte_samples_mbps, b.samples_mbps, c.sigma2d_samples_m


# ---------------------------- helpers ----------------------------
def same(what, new, old, rtol=1e-9):
    new, old = np.asarray(new, float), np.asarray(old, float)
    bad = ~np.isclose(new, old, rtol=rtol, atol=0) if new.shape == old.shape else np.array([True])
    if bad.any():
        detail = f"first: {new[bad][0]!r} vs src {old[bad][0]!r}" if new.shape == old.shape else f"shapes {new.shape} {old.shape}"
        raise SystemExit(f"MISMATCH {what}: {bad.sum()} of {bad.size}, {detail}")


def same_sigma(what, new, old):
    """Rounding error in sigma grows as sigma^2 near singular geometry: about 1e-7 at 20 km."""
    same(what, new, old, rtol=1e-9 + 1e-15 * np.asarray(old) ** 2)


def compare(where, new, old):
    for what, f, x, y in zip(("user-user", "user-DTE", "DTE", "PNT"), (same, same, same, same_sigma), new, old):
        f(f"{where} {what}", x, y)


def events(case, n):
    s = mc.MonteCarloSettings.from_yaml_dict(case.raw)
    g = np.random.default_rng(s.random_seed)
    return [mc.sample_failures_for_satellites(case.names, s, g) for _ in range(n)]


def timed(f, n=1):
    out, best = None, np.inf
    for _ in range(n):
        out = None
        a = time.perf_counter()
        out = f()
        best = min(best, time.perf_counter() - a)
    return best * 1e3, out


def row(name, *cells):
    print(f"{name:<38s}" + "".join(f"{x:>13.1f}" if x is not None else f"{'-':>13s}" for x in cells), flush=True)


def numba_times(f):
    """one thread, all threads (ms), result"""
    numba.set_num_threads(1)
    one, _ = timed(f, 5)
    numba.set_num_threads(THREADS)
    full, out = timed(f, 5)
    return one, full, out


# ---------------------------- modes ----------------------------
def check():
    """Unequal terminal hardware and counts, losses, failures, every DTE rule, missing payloads."""
    ka = CROSSLINK_PRESETS["ka_band"]  # no two real presets give a link with unequal directions
    CROSSLINK_PRESETS["bench_ka_big"] = dataclasses.replace(
        ka, tx_effective_aperture_m2=0.3, rx_effective_aperture_m2=0.1, noise_temp_K=300.0, max_rate_bps=None)
    base = yaml.safe_load(CONFIG[40].read_text())
    for plane in base["shells"][0]["planes"]:
        plane["true_anomalies_deg"] = plane["true_anomalies_deg"][::2]
    base["orbits"]["high_ellipse"] = dict(base["orbits"]["mid_ellipse"], sma_km=7737.4, ecc=0.6)
    base["shells"].append(dict(name="SHELL_3", orbit="high_ellipse", spacecraft="SAT_3", planes=[
        dict(raan_offset_deg=0, true_anomalies_deg=[0, 120, 240]),
        dict(raan_offset_deg=180, true_anomalies_deg=[180, 300, 60])]))
    base["sim_settings"].update(duration_lunar_days=0.01, ROI=1500)
    base["monte_carlo"].update({k: 0.15 for k in base["monte_carlo"] if k.startswith("prob_")})
    rules, checked, repaired = ("best_link", "sum", "per_sat"), 0, 0
    for seed in range(9):
        raw, g = copy.deepcopy(base), np.random.default_rng(seed)
        raw["monte_carlo"]["random_seed"] = seed
        raw["spacecraft"].append(dict(raw["spacecraft"][1], id="SAT_3"))
        for s in raw["spacecraft"]:
            s.update(proximity_comms=str(g.choice(["ka_band", "x_band", "uhf_electra", "optical"])),
                     crosslink_comms=str(g.choice(["ka_band", "bench_ka_big", "bench_ka_big", "optical"])),
                     crosslink_terminals=int(g.integers(1, 5)),
                     dte_comms=str(g.choice(["ka_lunar_dte", "optical", "none"])),
                     pnt_payload=str(g.choice(["gnss_10m", "gnss_2m", "gnss_10m_dem10", "none"])))
        raw["sim_settings"].update(emin_deg=float(g.uniform(0, 15)), site_lat_deg=float(g.choice([-90, -40, 0])),
                                   prox_losses=[1.5], isl_losses=[2.0, 1.0])
        raw["dte_settings"].update(selection_rule=rules[seed % 3], emin_deg=float(g.uniform(0, 5)), losses=[20.0])
        case = Case(raw)
        fast = Fast(case)
        for ev in [NO_FAILURES] + events(case, 2):
            new, n = fast.sample(ev, chunk=50)  # several chunks, so held links must carry over
            compare(f"seed {seed}", new, current(case, ev))
            checked, repaired = checked + 1, repaired + n
        same_sigma("NumPy and Numba PNT", K.pnt_np(fast.los, fast.vis, fast.sr, np.maximum(fast.su, 1))[1],
             K.pnt_nb(fast.los, fast.vis, fast.sr, np.maximum(fast.su, 1))[1])
    print(f"check: {checked} samples ({case.cov.n_steps} timesteps, {len(case.names)} satellites) match src/ to 1e-9 (looser for huge PNT errors); "
          f"{repaired} timesteps used the repair step")


def kernels(size, days):
    c = load(size, days)
    r_sat, r_site, enu = c.states()
    fast = Fast(c)
    fast.sample(NO_FAILURES)  # compile everything, so no timing below includes it
    T, S, U = len(r_sat), len(c.sats), r_site.shape[1]
    print(f"\n{S} satellites, {T} timesteps, {U} users, {THREADS} threads, load {os.getloadavg()[0]:.1f}; ms, best of 5 (src: 1 run)")
    print(f"{'':<38s}" + "".join(f"{x:>13s}" for x in ("src", "NumPy", "Numba x1", f"Numba x{THREADS}")))

    row("states, all satellites", timed(lambda: ephemeris.get_states(c.sats, *c.cov.time_grid()[1:]), 3)[0], None, None, None)
    row("sites (one SPICE call per step)", timed(lambda: roi._site_states(roi.roi_user_points(c.cov), c.cov.time_grid()[1]), 3)[0], None, None, None)

    ms, (vis, _, meta) = timed(lambda: roi.simulate_visible_ephemerides_roi(c.sats, c.cov, return_times=False))
    index = {n: k for k, n in enumerate(c.names)}
    rho0, mask0 = np.zeros((T, U, S)), np.zeros((T, U, S), bool)
    for u in range(U):
        for t in range(T):
            for e in vis[u][t]:
                k = index[e["sat_id"]]
                rho0[t, u, k], mask0[t, u, k] = e["rho_km"], True
    np_ms, (rho, los, mask) = timed(lambda: K.geom_np(r_sat, r_site, enu, c.cov.emin_deg), 5)
    one, full, o = numba_times(lambda: K.geom_nb(r_sat, r_site, enu, c.cov.emin_deg))
    for x, m in ((rho, mask), (o[0], o[2])):
        same("visibility", m, mask0), same("range", x[mask0], rho0[mask0])
    row("visibility (src incl. states, sites)", ms, np_ms, one, full)

    iu = np.triu_indices(S, 1)

    def pairs_src():
        out = np.empty((T, len(iu[0])), "f4")
        for t in range(T):
            f, d = isl._pairwise_visibility_one_step(r_sat[t], K.MOON_RADIUS_KM, 1e-3)
            out[t] = np.where(f, d, 0)[iu]
        return out

    ms, rng = timed(pairs_src)
    np_ms, a = timed(lambda: K.pairs_np(r_sat), 5)
    one, full, b = numba_times(lambda: K.pairs_nb(r_sat))
    same("pairs NumPy", a, rng, 2e-7), same("pairs Numba", b, rng, 2e-7)  # float32 rounding
    row("ISL pair check", ms, np_ms, one, full)

    craft = {s["id"]: s for s in c.raw["spacecraft"]}
    params = [CROSSLINK_PRESETS[craft[s["spacecraft_id"]]["crosslink_comms"]] for s in c.sats]
    pp = {}
    for i, j in zip(*iu):
        p, q = net.combine_link_params(params[i], params[j]), net.combine_link_params(params[j], params[i])
        if p and q:
            pp[int(i), int(j)] = (p, q)
    full_rng = np.zeros((T, S, S), "f4")
    full_rng[:, iu[0], iu[1]] = rng
    ms, cand = timed(lambda: [net._candidate_isl_links(full_rng[t] > 0, full_rng[t], pp, c.isl_loss) for t in range(T)])
    np_ms, (cij, cji) = timed(lambda: K.isl_caps_np(rng, fast.pc), 5)
    one, full, (nij, nji) = numba_times(lambda: K.isl_caps_nb(rng, fast.pc))
    ref = np.zeros((2, T, S, S))
    for t, links in enumerate(cand):
        for x in links:
            ref[:, t, x.i, x.j] = x.cap_ij_bps, x.cap_ji_bps
    for x, y in zip((cij, cji, nij, nji), (0, 1, 0, 1)):
        same("ISL capacity", x, ref[y][:, iu[0], iu[1]])
    row("ISL capacity", ms, np_ms, one, full)

    term = [int(x) for x in fast.terminals]
    ms, left = timed(lambda: net._steps_visible(full_rng > 0))
    one, _, nleft = numba_times(lambda: K.steps_left_nb(rng))
    same("steps in view", nleft, left[:, iu[0], iu[1]])
    row("steps in view (serial)", ms, None, one, None)

    def select_src():
        out, held = [], set()
        for t, links in enumerate(cand):
            out.append(net._update_isl_links(links, term, held, left[t]))
            held = {(x.i, x.j) for x in out[-1]}
        return out

    ms, picked = timed(select_src)
    one, _, (chosen, n) = numba_times(lambda: K.select_nb(rng, cij, cji, nleft, term))
    ref = np.zeros((T, S, S), bool)
    for t, links in enumerate(picked):
        for x in links:
            ref[t, x.i, x.j] = True
    same("link selection", chosen, ref[:, iu[0], iu[1]])
    row(f"link selection, serial ({n} repaired)", ms, None, one, None)

    adj = [{} for _ in range(T)]
    for t, links in enumerate(picked):
        for x in links:
            adj[t].setdefault(x.i, []).append((x.j, x.cap_ij_bps))
            adj[t].setdefault(x.j, []).append((x.i, x.cap_ji_bps))
    caps = [[{int(s): float(fast.A[t, u, s]) for s in np.nonzero(fast.A[t, u])[0]} for u in range(U)] for t in range(T)]

    def route_src():
        d, q = np.zeros((T, U)), np.zeros((T, U, U))
        for t in range(T):
            for u in range(U):
                d[t, u] = net._widest_path_to_sinks(caps[t][u], adj[t], fast.relay[t], S)
                for v in range(U):
                    if u != v:
                        q[t, u, v] = net._widest_path_to_user(caps[t][u], adj[t], caps[t][v], S)
        return d, q

    ms, (d, q) = timed(route_src)
    one, full, o = numba_times(lambda: K.route_nb(cij, cji, chosen, fast.A, fast.relay))
    same("user-DTE", o[0], d), same("user-user", o[1], q)
    row("routing", ms, None, one, full)

    al = [True] * S
    sr, su = dict(enumerate(fast.sr)), dict(enumerate(fast.su))
    ms, (s2, s3, _) = timed(lambda: pnt._compute_pnt_timeseries(vis, al, sr, su, index, meta["enu"]))
    np_ms, a = timed(lambda: K.pnt_np(los, mask, fast.sr, fast.su), 5)
    one, full, b = numba_times(lambda: K.pnt_nb(los, mask, fast.sr, fast.su))
    for o in (a, b):
        same_sigma("PNT 2D", o[0], s2.T), same_sigma("PNT 3D", o[1], s3.T)
    row("PNT solve", ms, np_ms, one, full)
    print("every result above matches src/")


def monte_carlo(size, n, days, fast_only):
    c = load(size, days)
    evs = events(c, n)
    first, _ = timed(lambda: Fast(c).sample(NO_FAILURES))
    print(f"\n{size} satellites, {c.cov.n_steps} timesteps, {n} samples, load {os.getloadavg()[0]:.1f}")
    print(f"first call, mostly compiling     {first / 1e3:8.2f} s")
    if not fast_only:
        current(c, NO_FAILURES)  # writes the ISL file, so samples below are warm
        ms, old = timed(lambda: [current(c, e) for e in evs])
        print(f"src/, ISL file already saved     {ms / n / 1e3:8.2f} s per sample")
    for threads in (1, THREADS):
        numba.set_num_threads(threads)
        g, fast = timed(lambda: Fast(c), 3)
        ms, new = timed(lambda: [fast.sample(e) for e in evs], 3)
        print(f"arrays, {threads:2d} thread(s): geometry once {g:7.1f} ms, then {ms / n:7.1f} ms per sample "
              f"({sum(x[1] for x in new)} repaired timesteps)")
    if not fast_only:
        for (x, _), y in zip(new, old):
            compare("sample", x, y)
        print("every sample matches src/")
    print(f"peak memory {resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / (2**20 if os.uname().sysname == 'Darwin' else 2**10):.0f} MB")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("mode", choices=("check", "kernels", "mc"))
    ap.add_argument("satellites", nargs="?", type=int, choices=(15, 40), default=15)
    ap.add_argument("-n", type=int, default=3, help="Monte Carlo samples")
    ap.add_argument("--days", type=float, help="duration in lunar days (default: the config's)")
    ap.add_argument("--fast-only", action="store_true", help="skip src/ and the comparison")
    a = ap.parse_args()
    enter_scratch_dir()
    if a.mode == "check":
        check()
    elif a.mode == "kernels":
        kernels(a.satellites, a.days)
    else:
        monte_carlo(a.satellites, a.n, a.days, a.fast_only)
