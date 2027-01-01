"""
Score ISL link-selection rules against each other and against an exact solver.

Use it before changing network_performance._update_isl_links or _select_isl_links (slew
delay, +Grid). To try a rule, add a function to RULES:
    rule(links, terminals, prev, plane, left) -> chosen links
links: candidate IslLinks now; terminals: count per satellite; prev: set of (i, j) this
rule held one step earlier (empty at the start); plane: orbital plane of each satellite;
left[i, j]: steps the pair will stay in view, counting this one.

`current` is the rule in src/: keep until break, longest-lasting first. The user chose it
over `hold_fastest` and `twice_as_fast`. The rest, `connect_first` included (in use until
then), are for comparison.

    conda run -n Astro_SP python for_agents/links/link_rules.py --terminals 3 2 1
    conda run -n Astro_SP python for_agents/links/link_rules.py --terminals 3 2 mix --draws 200 --every 100
    conda run -n Astro_SP python for_agents/links/link_rules.py --self-test

Columns
  split      steps where the working satellites are in more than one group although the
             unlimited graph joins them all
  avoidable  of those, steps where the exact solver finds a connected choice
  setups     new links per satellite per hour. Only with --every 1: churn between
             subsampled steps says nothing about step-to-step churn.
With --every N, rules that hold links hold them for N steps at a time, so their splits are
approximate. `left` still counts every step.
Nothing is written to disk; geometry is computed in memory. mix draws 1-3 terminals per
satellite per draw (seed 5). Failures use the config's probabilities and seed.
"""
import argparse, contextlib, itertools, os, random, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
os.chdir(ROOT)  # spice/ is a relative path in the source

import numpy as np
import yaml
from scipy.optimize import Bounds, LinearConstraint, milp

import monte_carlo as mc
import network_performance as net
from constellation import load_from_yaml_auto
from dte_performance import DteSettings, earth_visibility_mask
from requirements import load_requirements
from isl_performance import SatSatVisibilityOpts, compute_sat_sat_visibility
from presets import CROSSLINK_PRESETS, PROXIMITY_PRESETS
from roi_coverage import CoverageConfig, simulate_visible_ephemerides_roi
from throughput import combine_link_params, estimate_data_rate


# ---------------------------- Rules ----------------------------

def _order(links, terminals):
    """Usable links, strongest first."""
    usable = [k for k in links if terminals[k.i] > 0 and terminals[k.j] > 0]
    return sorted(usable, key=net._link_priority)


def _fill(chosen, ordered, terminals, joining):
    return net._fill_free_terminals(chosen, ordered, terminals, only_joining=joining)


def strongest(links, terminals, prev, plane, left):
    return _fill([], _order(links, terminals), terminals, False)


def no_repair(links, terminals, prev, plane, left):
    order = _order(links, terminals)
    return _fill(_fill([], order, terminals, True), order, terminals, False)


def in_plane(links, terminals, prev, plane, left):
    """+Grid-like: up to two links inside the plane, then the strongest others."""
    order = _order(links, terminals)
    ring = _fill([], [k for k in order if plane[k.i] == plane[k.j]], [min(t, 2) for t in terminals], False)
    return _fill(ring, order, terminals, False)


def connect_first(links, terminals, prev, plane, left):
    """Connect, repair, then strengthen, fastest first, ignoring what was held."""
    return net._select_isl_links(links, terminals)


def sticky(links, terminals, prev, plane, left):
    """Connect-first every step, but links already held rank first."""
    return net._select_isl_links(links, terminals, lambda k: ((k.i, k.j) not in prev, net._link_priority(k)))


def hold_fastest(links, terminals, prev, plane, left):
    """Keep until break, as `current`, but new links are chosen fastest first."""
    return net._update_isl_links(links, terminals, prev, np.zeros_like(left))  # all last equally long


def twice_as_fast(links, terminals, prev, plane, left):
    """Connect-first every step, but a held link yields only to one at least twice as fast
    (or to one that joins groups)."""
    def priority(k):
        held, speed = (k.i, k.j) in prev, min(k.cap_ij_bps, k.cap_ji_bps)
        return -speed * (2 if held else 1), held, net._link_priority(k)
    return net._select_isl_links(links, terminals, priority)


RULES = {
    "unlimited": lambda links, terminals, prev, plane, left: links,
    "strongest": strongest,
    "no_repair": no_repair,
    "in_plane": in_plane,
    "connect_first": connect_first,
    "sticky": sticky,
    "current": lambda links, terminals, prev, plane, left: net._update_isl_links(links, terminals, prev, left),
    "hold_fastest": hold_fastest,
    "twice_as_fast": twice_as_fast,
}


# ---------------------------- Exact connectivity ----------------------------

def groups(pairs, nodes):
    """Number of connected groups among nodes, and each node's group label."""
    label = {x: x for x in nodes}
    for i, j in pairs:
        a, b = label[i], label[j]
        if a != b:
            label = {x: b if g == a else g for x, g in label.items()}
    return len(set(label.values())), label


@contextlib.contextmanager
def _quiet_c_stdout():
    """HiGHS prints debug lines straight to file descriptor 1."""
    sys.stdout.flush()
    keep, null = os.dup(1), os.open(os.devnull, os.O_WRONLY)
    os.dup2(null, 1)
    try:
        yield
    finally:
        os.dup2(keep, 1); os.close(keep); os.close(null)


def joinable(pairs, terminals, nodes):
    """Can links be chosen within the terminal counts so that all nodes are connected?

    Integer program for a spanning tree; each disconnected answer adds a cut and it is
    solved again. Returns True, False, or None if the solver gave up.
    """
    nodes, pairs = list(nodes), sorted(pairs)
    n = len(nodes)
    if n < 2:
        return True
    if min(terminals[x] for x in nodes) < 1 or sum(terminals[x] for x in nodes) < 2 * (n - 1):
        return False
    if groups(pairs, nodes)[0] > 1:
        return False
    ends = {x: np.array([float(x in p) for p in pairs]) for x in nodes}
    rows, low, high = [np.ones(len(pairs))], [n - 1], [n - 1]
    for x in nodes:
        rows.append(ends[x]); low.append(1); high.append(terminals[x])
    for _ in range(300):
        with _quiet_c_stdout():
            r = milp(np.zeros(len(pairs)), integrality=np.ones(len(pairs)), bounds=Bounds(0, 1),
                     constraints=LinearConstraint(np.array(rows), low, high), options={"time_limit": 20})
        if r.status == 2:
            return False
        if r.x is None:
            return None
        count, label = groups([p for p, v in zip(pairs, r.x) if v > 0.5], nodes)
        if count == 1:
            return True
        for g in set(label.values()):
            crossing = sum(ends[x] for x in nodes if label[x] == g) == 1
            rows.append(crossing.astype(float)); low.append(1); high.append(np.inf)
    return None


def joinable_brute(pairs, terminals, nodes):
    """Same question by trying every spanning tree. Small graphs only."""
    for tree in itertools.combinations(sorted(pairs), len(nodes) - 1):
        if all(sum(x in p for p in tree) <= terminals[x] for x in nodes) and groups(tree, nodes)[0] == 1:
            return True
    return False


def self_test(n_cases=2000):
    """Exact solver against brute force; every rule against the terminal limits."""
    wrong = yes = connected = 0
    missed = {name: 0 for name in RULES if name != "unlimited"}
    for seed in range(n_cases):
        r = random.Random(seed)
        n = r.randint(3, 7)
        terminals = [r.choice((1, 2, 3)) for _ in range(n)]
        p = r.uniform(0.3, 0.9)
        links = [net.IslLink(i, j, c, c, r.uniform(200, 2800)) for i in range(n) for j in range(i + 1, n)
                 if r.random() < p for c in [r.choice((1e9, 5e9, 1e10))]]
        pairs = [(k.i, k.j) for k in links]
        if groups(pairs, range(n))[0] > 1:
            continue
        connected += 1
        exact = joinable(pairs, terminals, range(n))
        wrong += exact != joinable_brute(pairs, terminals, range(n))
        yes += bool(exact)
        # Held links must fit the terminals, as a rule's own earlier choice would
        held = {(k.i, k.j) for k in _fill([], r.sample(links, len(links) // 2), terminals, False)}
        left = np.array([[r.randint(1, 9) for _ in range(n)] for _ in range(n)], np.uint16)
        for name in missed:
            got = RULES[name](links, terminals, held, [i % 2 for i in range(n)], left)
            assert min(net._free_terminals(got, terminals)) >= 0 and len(set(got)) == len(got), name
            split = groups([(k.i, k.j) for k in got], range(n))[0] > 1
            assert split or exact, (name, seed)
            missed[name] += split and bool(exact)
    print(f"{connected} connected random graphs, {yes} joinable within limits; exact vs brute force: {wrong} differ")
    print("avoidable splits per rule:", missed)
    return wrong


# ---------------------------- Scoring ----------------------------

class Scenario:
    """Geometry and link inputs of one config, computed once."""

    def __init__(self, path):
        self.cfg = yaml.safe_load(Path(path).read_text())
        self.constel = load_from_yaml_auto(path)
        cov = CoverageConfig.from_yaml(path)
        sats = self.constel.to_satellite_dicts()
        self.ids = [s["name"] for s in sats]
        self.plane = [(s["shell_name"], s["plane_index"]) for s in sats]
        self.step_h = cov.step_s / 3600
        (self.feasible, rng, _), _, meta = compute_sat_sat_visibility(
            sats, cov, opts=SatSatVisibilityOpts(return_tau=False, materialize=True))
        assert meta["sat_ids"] == self.ids
        self.range_km = rng.astype(np.float32)  # as in the ISL files
        self.left = net._steps_visible(self.feasible)
        self.vis, _, _ = simulate_visible_ephemerides_roi(sats, cov, store_vectors=False, return_times=False)
        self.earth = earth_visibility_mask(sats, cov, DteSettings.from_yaml(path).emin_deg)
        sim = self.cfg["sim_settings"]
        self.prox_loss = sum(map(float, sim.get("prox_losses") or []))
        self.isl_loss = sum(map(float, sim.get("isl_losses") or []))
        limits = load_requirements(self.cfg)
        self.u2u_threshold = limits.limit_for("u2u_mbps") * 1e6
        self.u2d_threshold = limits.limit_for("u2d_mbps") * 1e6
        by_sat = net._isl_terminals_by_sat(self.constel, self.cfg)
        self.config_terminals = [by_sat[s] for s in self.ids]

    def hardware(self, events):
        """Working ISL satellites, link parameters per pair, proximity parameters, DTE mask."""
        cfg = self.cfg
        if events is not None:
            _, cfg = mc.apply_events_to_constellation_and_config(self.constel, cfg, events)
        prox, cross, dte = net._per_sat_modes(self.constel, cfg)
        prox = net._link_params_for_sat(prox, PROXIMITY_PRESETS)
        cross = net._link_params_for_sat(cross, CROSSLINK_PRESETS)
        up = [i for i, s in enumerate(self.ids) if s in cross]
        pairs = {}
        for i, j in itertools.combinations(up, 2):
            a, b = cross[self.ids[i]], cross[self.ids[j]]
            both = combine_link_params(tx=a, rx=b), combine_link_params(tx=b, rx=a)
            if None not in both:
                pairs[i, j] = both
        return up, pairs, prox, np.array([dte[s] for s in self.ids])


def score(sc, names, terminals_of, draws, every, exact=True):
    S = len(sc.ids); index = {s: i for i, s in enumerate(sc.ids)}
    stat = {k: dict(split=0, avoid=0, new=0, u2u=0, u2d=0, s=0.0, worst=0.0) for k in names}
    n = joined = impossible = undecided = sat_steps = n_u2u = n_u2d = 0
    memo = {}
    for q, events in enumerate(draws):
        up, params, prox, dte = sc.hardware(events)
        terminals = [t if i in up else 0 for i, t in enumerate(terminals_of(q))]
        held = {k: set() for k in names}
        for t in range(0, len(sc.feasible), every):
            n += 1
            links = net._candidate_isl_links(sc.feasible[t], sc.range_km[t], params, sc.isl_loss)
            pairs = [(k.i, k.j) for k in links]
            whole = groups(pairs, up)[0] == 1
            joined += whole
            users = [{index[e["sat_id"]]: estimate_data_rate(e["rho_km"] * 1e3, prox[e["sat_id"]], sc.prox_loss)["data_rate_bps"]
                      for e in user[t] if e["sat_id"] in prox} for user in sc.vis]
            split = []
            n_u2d += len(users); n_u2u += len(users) * (len(users) - 1)
            sat_steps += len(up) * (t > 0)
            for name in names:
                r = stat[name]
                start = time.perf_counter()
                chosen = RULES[name](links, terminals, held[name], sc.plane, sc.left[t])
                took = time.perf_counter() - start
                r["s"] += took; r["worst"] = max(r["worst"], took)
                now = {(k.i, k.j) for k in chosen}
                if name != "unlimited":
                    assert min(net._free_terminals(chosen, terminals)) >= 0 and now <= set(pairs), name
                if whole and groups(now, up)[0] > 1:
                    r["split"] += 1; split.append(name)
                if t > 0:
                    r["new"] += len(now - held[name])
                held[name] = now
                out = {}
                for k in chosen:
                    out.setdefault(k.i, []).append((k.j, k.cap_ij_bps))
                    out.setdefault(k.j, []).append((k.i, k.cap_ji_bps))
                r["u2d"] += sum(net._widest_path_to_sinks(u, out, dte & sc.earth[t], S) >= sc.u2d_threshold for u in users)
                r["u2u"] += sum(net._widest_path_to_user(a, out, b, S) >= sc.u2u_threshold for a, b in itertools.permutations(users, 2))
            if exact and split:
                # A rule that connects the network proves it possible; solve only if none does.
                possible = any(k not in split for k in names if k != "unlimited")
                if not possible:
                    key = tuple(pairs), tuple(terminals)
                    if key not in memo:
                        memo[key] = joinable(pairs, terminals, up)
                    possible = memo[key]
                undecided += possible is None; impossible += possible is False
                for k in split:
                    stat[k]["avoid"] += possible is True
    print(f"   {n} steps, unlimited graph connected in {joined}" + (
        f"; no choice of links can connect {impossible} ({100 * impossible / n:.2f}%), solver undecided {undecided}" if exact else ""))
    print(f"   {'rule':13s} {'split':>8s} {'avoidable':>10s} {'u2u ok':>8s} {'u2d ok':>8s} {'setups/sat/h':>13s} {'ms mean':>8s} {'ms max':>7s}")
    for name, r in stat.items():
        churn = f"{2 * r['new'] / (sat_steps * sc.step_h):13.2f}" if every == 1 and sat_steps else f"{'-':>13s}"
        print(f"   {name:13s} {100 * r['split'] / n:7.2f}% {r['avoid'] if exact else '-':>10} {100 * r['u2u'] / n_u2u:7.2f}% "
              f"{100 * r['u2d'] / n_u2d:7.2f}% {churn} {1e3 * r['s'] / n:8.3f} {1e3 * r['worst']:7.2f}", flush=True)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--config", default="configurations/simple_lunar_config.yaml")
    p.add_argument("--terminals", nargs="+", default=["3", "2", "1"], help="counts, 'mix' or 'config'")
    p.add_argument("--rules", nargs="+", default=list(RULES), choices=list(RULES))
    p.add_argument("--draws", type=int, default=0, help="failure draws; 0 means no failures")
    p.add_argument("--every", type=int, default=1, help="use every Nth timestep")
    p.add_argument("--no-exact", action="store_true")
    p.add_argument("--self-test", action="store_true")
    a = p.parse_args()
    if a.self_test:
        sys.exit(bool(self_test()))
    sc = Scenario(a.config)
    settings = mc.MonteCarloSettings.from_yaml_dict(sc.cfg)
    rng = np.random.default_rng(settings.random_seed)
    draws = [mc.sample_failures_for_satellites(sc.ids, settings, rng) for _ in range(a.draws)] or [None]
    mix = np.random.default_rng(5).integers(1, 4, (len(draws), len(sc.ids))).tolist()
    for t in a.terminals:
        pick = {"mix": lambda q: mix[q], "config": lambda q: sc.config_terminals}.get(t) or (lambda q: [int(t)] * len(sc.ids))
        print(f"\n## terminals {t}, {a.draws or 'no'} failure draws, every {a.every} step(s)")
        score(sc, a.rules, pick, draws, a.every, not a.no_exact)


if __name__ == "__main__":
    main()
