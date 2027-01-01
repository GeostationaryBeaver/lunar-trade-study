"""
Independent check of link budgets, ISL selection and widest-path routing.

Run it after rewriting any of these (NumPy or Numba ports). It covers what tests/ does
not: random fleets of mixed hardware with scarce terminals, exact ties and failures.
    conda run -n Astro_SP python for_agents/links/link_oracle.py [--cases 300]

1. Selection, on random graphs, against the rules rewritten here:
     net._select_isl_links  connect-first with repair, fastest first
     net._update_isl_links  keep until break, longest-lasting first, over two steps: the
                            second starts from the links held at the first
     net._steps_visible     how long each pair stays in view
2. Network: run_network_throughput_for_constellation over several timesteps of made-up
   geometry, in which links come and go, against this file's own Friis budget, link choice
   with held links carried from step to step, and all-pairs bottleneck routing.
The geometry, Earth-visibility gate, failure draws and Monte Carlo are not exercised;
tests/test_main.py and tests/test_reference.py cover those. If the selection rule is
changed on purpose, change update() and select() here first. Writes nothing to disk.
"""
import argparse, contextlib, io, itertools, os, random, sys
from pathlib import Path
from types import SimpleNamespace as NS

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
os.chdir(ROOT)

import numpy as np

import network_performance as net
from presets import CROSSLINK_PRESETS, PROXIMITY_PRESETS, LinkParams

# Every field differs between these, so a swapped transmitter/receiver value shows up.
# (wavelength, Pt, At, Ar, derating, noise K, Eb/N0 dB, photons/bit, cap)
EXTRA = {
    "t_ka_big": (0.0113, 40.0, 0.50, 0.35, 2.0, 150.0, 4.5, None, 1e9),
    "t_ka_nocap": (0.0115, 3.0, 0.02, 0.09, 5.0, 900.0, 1.0, None, None),
    "t_ka_lowcap": (0.0113, 10.0, 0.0628, 0.0628, 2.0, 470.0, 3.0, None, 5e7),
    "t_x": (0.0357, 15.0, 0.30, 0.20, 2.0, 300.0, 3.0, None, None),
    "t_opt_big": (1.064e-6, 5.0, 0.02, 0.05, 2.0, None, None, 8.0, 1e10),
    "t_opt_weak": (1.064e-6, 1e-4, 1e-4, 9e-4, 3.0, None, None, 200.0, None),
}
for _name, (lam, pt, at, ar, derate, temp, ebn0, ppb, cap) in EXTRA.items():
    CROSSLINK_PRESETS[_name] = LinkParams(lam, pt, at, ar, derate, 1, noise_temp_K=temp,
                                          required_ebn0_db=ebn0, photons_per_bit=ppb, max_rate_bps=cap)


# ---------------------------- Own model ----------------------------

def rate(tx, rx, d_km, loss_db):
    """Received power over energy per bit. Transmitter's derating and wavelength apply."""
    if (tx.photons_per_bit is None) != (rx.photons_per_bit is None):
        return 0.0
    if abs(tx.wavelength_m - rx.wavelength_m) > 0.05 * max(tx.wavelength_m, rx.wavelength_m):
        return 0.0
    power = (tx.tx_power_w * tx.tx_effective_aperture_m2 * rx.rx_effective_aperture_m2
             / (tx.wavelength_m * d_km * 1e3) ** 2 / tx.derating_factor_linear / 10 ** (loss_db / 10))
    if rx.photons_per_bit is not None:
        per_bit = rx.photons_per_bit * 6.62607015e-34 * 299792458.0 / tx.wavelength_m
    else:
        per_bit = 1.380649e-23 * rx.noise_temp_K * 10 ** (rx.required_ebn0_db / 10)
    return min(power / per_bit, tx.max_rate_bps or np.inf, rx.max_rate_bps or np.inf)


def reach(sel, x):
    """Every satellite that x can reach over the links in sel, and x itself."""
    seen, todo = {x}, [x]
    while todo:
        a = todo.pop()
        for e in sel:
            if a in e:
                b = e[0] + e[1] - a
                if b not in seen:
                    seen.add(b); todo.append(b)
    return seen


def lasting(seen, t):
    """{(i, j): steps the pair stays in view from step t on, counting t}, by looking ahead."""
    out = {}
    for i, j in itertools.combinations(range(seen.shape[1]), 2):
        gone = [k for k in range(t, len(seen)) if not seen[k, i, j]]
        out[i, j] = (gone[0] if gone else len(seen)) - t
    return out


def update(cand, terminals, held, lasts):
    """Keep until break, longest-lasting first. held: pairs in use one step earlier."""
    working = [x for x, n in enumerate(terminals) if n > 0]
    if held and held <= set(cand) and set(working) <= reach(held, working[0]):
        return set(held)
    return select(cand, terminals, lambda e: (0 if e in held else 1, -lasts[e]))


def select(cand, terminals, prefer=lambda e: ()):
    """Connect-first with repair. cand: {(i, j): (rate i->j, rate j->i, km)}. Lowest `prefer`
    goes first; ties, and everything if it is not given, go fastest first."""
    order = sorted((e for e in cand if terminals[e[0]] > 0 and terminals[e[1]] > 0),
                   key=lambda e: (prefer(e), -min(cand[e][:2]), cand[e][2], e))
    rank = {e: k for k, e in enumerate(order)}

    def used(sel, x):
        return sum(x in e for e in sel)

    def fill(sel, joining):
        sel = set(sel)
        for e in order:
            if e in sel or any(used(sel, x) >= terminals[x] for x in e):
                continue
            if not (joining and e[1] in reach(sel, e[0])):
                sel.add(e)
        return sel

    def swap(tree):
        for bridge in order:
            if bridge[1] in reach(tree, bridge[0]):
                continue
            give = [[()] if used(tree, x) < terminals[x] else [(e,) for e in tree if x in e] for x in bridge]
            drops = [set(a + b) for a, b in itertools.product(*give)]
            for drop in sorted(drops, key=lambda d: sorted(-rank[e] for e in d)):
                trial = fill((tree - drop) | {bridge}, True)
                if len(trial) > len(tree):
                    return trial
        return None

    tree = fill((), True)
    while (better := swap(tree)) is not None:
        tree = better
    return fill(tree, False)


def bottlenecks(edges, n):
    """Best bottleneck between every pair, by relaxation through each satellite."""
    W = np.zeros((n, n))
    np.fill_diagonal(W, np.inf)
    for e, c in edges.items():
        W[e] = c
    for k in range(n):
        W = np.maximum(W, np.minimum(W[:, k, None], W[None, k, :]))
    return W


# ---------------------------- Checks ----------------------------

def check_selection(cases):
    bad = repaired = held_on = gave_up = 0
    for seed in range(cases):
        r = random.Random(seed)
        n = r.randint(1, 11)
        terminals = [r.choice((0, 1, 2, 3, 4)) for _ in range(n)]
        p, tie = r.uniform(0.2, 1), seed % 3 == 0
        caps = (1e9, 5e9, 1e10)
        cand = {(i, j): (r.choice(caps), r.choice(caps), float(r.choice((500, 800, 1100))) if tie else r.uniform(200, 2800))
                for i in range(n) for j in range(i + 1, n) if r.random() < p}
        links = [net.IslLink(i, j, *v) for (i, j), v in cand.items()]
        r.shuffle(links)
        got = net._select_isl_links(links, list(terminals))
        want = select(cand, terminals)
        if len(got) != len(want) or {(k.i, k.j) for k in got} != want:
            bad += 1
            print("  selection differs, seed", seed)
        # Two steps of the rule in use. Few or no links change in between, so both branches occur
        drop, add = r.choice(((0, 0), (0, 0.3), (0.15, 0.3)))
        first = {e: v for e, v in cand.items() if r.random() < 0.7}
        second = {e: v for e, v in cand.items() if (r.random() >= drop if e in first else r.random() < add)}
        held = set()
        for step, now in enumerate((first, second)):
            lasts = {e: r.randint(1, 6) for e in cand}
            left = np.zeros((n, n), np.uint16)
            for e, k in lasts.items():
                left[e] = k
            links = [net.IslLink(i, j, *v) for (i, j), v in now.items()]
            r.shuffle(links)
            got = net._update_isl_links(links, list(terminals), set(held), left)
            want = update(now, terminals, held, lasts)
            if len(got) != len(want) or {(k.i, k.j) for k in got} != want:
                bad += 1
                print("  held-link update differs, seed", seed, "step", step)
            if step:
                held_on += bool(held) and want == held
                gave_up += bool(held & set(now) - want)
            held = want
        seen = np.array([r.random() < 0.8 for _ in range(20 * 9)]).reshape(20, 3, 3)
        left = net._steps_visible(seen)
        if any(left[t][e] != k for t in range(20) for e, k in lasting(seen, t).items()):
            bad += 1
            print("  steps in view differ, seed", seed)
        links = [net.IslLink(i, j, *v) for (i, j), v in cand.items()]
        order = sorted((k for k in links if terminals[k.i] and terminals[k.j]), key=net._link_priority)
        repaired += net._join_by_swap(net._fill_free_terminals([], order, terminals, only_joining=True), order, terminals) is not None
    print(f"selection: {cases} random graphs ({repaired} needed repair), {bad} differ; "
          f"second step kept every held link in {held_on}, gave up a working one in {gave_up}")
    return bad


FAMILIES = [  # crosslink presets, ISL distance range (km)
    (("optical",), (300, 9000)),
    (("ka_band", "t_ka_big", "t_ka_nocap", "t_ka_lowcap"), (5e3, 6e4)),
    (("optical", "t_opt_big", "t_opt_weak"), (5e3, 3e5)),
    ((*EXTRA, "ka_band", "optical", "none"), (300, 6e4)),
]


def check_network(cases):
    bad, worst, limited, zero, total, kept, steps = 0, 0.0, 0, 0, 0, 0, 0
    for seed in range(cases):
        g = np.random.default_rng(seed)
        kinds, dist = FAMILIES[seed % len(FAMILIES)]
        n, T, U = int(g.integers(2, 10)), 6, 3
        isl = [str(g.choice(kinds)) for _ in range(n)]
        prox = [str(g.choice(("ka_band", "x_band", "x_band_compact"))) for _ in range(n)]
        dte = g.random(n) < 0.4
        terminals = [None if x == 4 else int(x) for x in g.integers(0, 5, n)]  # None: key missing
        isl_dead, prox_dead = g.random(n) < 0.15, g.random(n) < 0.15
        isl_loss, prox_loss = float(g.choice((0, 2.5))), float(g.choice((0, 1.5)))
        upper = np.triu(np.ones((n, n), bool), 1)
        seen = np.empty((T, n, n), bool)  # passes: most pairs keep their state from step to step
        seen[0] = g.random((n, n)) < 0.7
        flip = g.choice((0.05, 0.2, 0.5))
        for t in range(1, T):
            seen[t] = seen[t - 1] ^ (g.random((n, n)) < flip)
        seen &= upper
        km = np.where(upper, g.uniform(*dist, (T, n, n)), 0).astype(np.float32)
        if seed % 5 == 0:
            km = np.where(upper, np.float32(dist[0] * g.integers(1, 3, (T, n, n))), 0).astype(np.float32)  # ties
        seen, km = seen | seen.transpose(0, 2, 1), km + km.transpose(0, 2, 1)
        earth = g.random((T, n)) < 0.8
        names = [f"SH{i}_p0_s0" for i in range(n)]
        vis = [[[dict(sat_id=names[i], rho_km=float(g.uniform(500, 8000)), elev_deg=45.0)
                 for i in range(n) if g.random() < 0.35] for _ in range(T)] for _ in range(U)]

        # The repository
        crafts, override = [], {}
        for i in range(n):
            craft = dict(id=f"SC{i}", proximity_comms=prox[i], crosslink_comms=isl[i],
                         dte_comms="ka_lunar_dte" if dte[i] else "none")
            if terminals[i] is not None:
                craft["crosslink_terminals"] = terminals[i]
            crafts.append(craft)
            override[names[i]] = {**({"crosslink_comms": "none"} if isl_dead[i] else {}),
                                  **({"proximity_comms": "none"} if prox_dead[i] else {})}
        net.simulate_visible_ephemerides_roi = lambda *a, **k: (vis, None, dict(user_points=[0] * U))
        net._ensure_isl_npz = lambda *a, **k: (seen, km, dict(sat_ids=names))
        net.earth_visibility_mask = lambda *a, **k: earth
        constel = NS(identifier="synthetic", shells=[NS(name=f"SH{i}", spacecraft_id=f"SC{i}") for i in range(n)],
                     to_satellite_dicts=lambda: [dict(name=names[i], shell_name=f"SH{i}", spacecraft_id=f"SC{i}") for i in range(n)])
        with contextlib.redirect_stdout(io.StringIO()):
            m = net.run_network_throughput_for_constellation(
                None, constel, dict(spacecraft=crafts, satellite_overrides=override), None,
                u2u_threshold_mbps=10.0, u2d_threshold_mbps=10.0,
                dte_emin_deg=0.0, prox_losses_db=prox_loss, isl_losses_db=isl_loss)
        got = np.concatenate([m.user_to_user_samples_mbps, m.user_to_dte_samples_mbps]) * 1e6

        # This file
        radio = [None if isl_dead[i] or isl[i] == "none" else CROSSLINK_PRESETS[isl[i]] for i in range(n)]
        count = [0 if radio[i] is None else 1 if terminals[i] is None else terminals[i] for i in range(n)]
        u2u, u2d, held = [], [], set()
        for t in range(T):
            cand = {}
            for i, j in itertools.combinations(range(n), 2):
                if seen[t, i, j] and radio[i] and radio[j]:
                    a, b = (rate(x, y, float(km[t, i, j]), isl_loss) for x, y in ((radio[i], radio[j]), (radio[j], radio[i])))
                    if min(a, b) > 0:
                        cand[i, j] = a, b, float(km[t, i, j])
            chosen = update(cand, count, held, lasting(seen, t))
            kept += bool(held) and chosen == held; steps += 1
            held = chosen
            limited += len(chosen) < len(cand)
            edges = {}
            for i, j in chosen:
                edges[i, j], edges[j, i] = cand[i, j][:2]
            W = bottlenecks(edges, n)
            user = np.zeros((U, n))
            for u in range(U):
                for e in vis[u][t]:
                    i = names.index(e["sat_id"])
                    if not prox_dead[i]:
                        p = PROXIMITY_PRESETS[prox[i]]
                        user[u, i] = rate(p, p, e["rho_km"], prox_loss)
            to_sat = np.array([np.minimum(user[u][:, None], W).max(0) for u in range(U)])
            u2d += [max(to_sat[u][dte & earth[t]], default=0.0) for u in range(U)]
            u2u += [np.minimum(to_sat[a], user[b]).max() for a, b in itertools.permutations(range(U), 2)]
        want = np.array(u2u + u2d)
        error = np.abs(got - want) / np.maximum(np.maximum(got, want), 1)
        worst = max(worst, error.max()); total += len(want); zero += (want == 0).sum()
        if error.max() > 1e-9:
            bad += 1
            print("  network differs, seed", seed, "relative error", error.max())
    print(f"network: {cases} random fleets, {bad} differ; worst relative error {worst:.1e}; "
          f"terminals limited the links in {limited} of {steps} steps and all links were held over in {kept}; {zero} of {total} samples are zero")
    return bad


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--cases", type=int, default=300, help="network cases; 10x as many selection cases")
    cases = p.parse_args().cases
    sys.exit(bool(check_selection(10 * cases) + check_network(cases)))
