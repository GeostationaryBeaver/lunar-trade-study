"""
Array versions of the hot spots in src/, checked against src/ by `bench.py check`.

Names: T timesteps, U users, S satellites, P = S(S-1)/2 pairs (i < j, np.triu_indices order).
*_np is NumPy, *_nb is Numba. All but steps_left_nb and select_nb are parallel over time;
numba.set_num_threads(1) makes them serial. Link selection cannot be, because each step starts
from the links held at the step before. Run Monte Carlo samples in parallel instead.
"""
from dataclasses import replace
import math

import numpy as np
from numba import njit, prange

import network_performance as net
from constants import MOON_RADIUS_KM
from throughput import combine_link_params, estimate_data_rate

R2 = MOON_RADIUS_KM**2
NO_FIX = 1e6  # pnt_performance.NO_FIX_SIGMA_M
par = njit(parallel=True)


# ---- link budgets: rate = min(cap, k / d_m^2), with k read off src/'s own scalar function ----
def rate_constants(p, loss_db=0.0):
    """(k, cap) for one LinkParams; (0, 0) for None. k must come from an UNCAPPED budget."""
    if p is None:
        return 0.0, 0.0
    k = estimate_data_rate(1.0, replace(p, max_rate_bps=None), loss_db)["data_rate_bps"]
    return k, math.inf if p.max_rate_bps is None else p.max_rate_bps


def pair_constants(params, loss_db=0.0):
    """(P, 4): k_ij, cap_ij, k_ji, cap_ji. Uses the receiver's hardware; incompatible pairs are 0."""
    out = []
    for i, j in zip(*np.triu_indices(len(params), 1)):
        a, b = params[i], params[j]
        ok = a is not None and b is not None
        out.append(rate_constants(combine_link_params(tx=a, rx=b) if ok else None, loss_db)
                   + rate_constants(combine_link_params(tx=b, rx=a) if ok else None, loss_db))
    return np.array(out, dtype=float).reshape(-1, 4)


# ---- user-satellite geometry ----
def geom_np(r_sat, r_site, enu, emin_deg, chunk=1000):
    """range_km (T,U,S), los (T,U,S,3) = site-to-satellite unit vector in the user's own E,N,U, visible."""
    T, S, U = r_sat.shape[0], r_sat.shape[1], r_site.shape[1]
    rho, los = np.empty((T, U, S)), np.empty((T, U, S, 3))
    for a in range(0, T, chunk):
        c = slice(a, a + chunk)
        d = r_sat[c, None] - r_site[c, :, None]
        rho[c] = np.sqrt(np.einsum("tusk,tusk->tus", d, d))
        los[c] = (d @ enu[c].swapaxes(-1, -2)) / rho[c][..., None]
    return rho, los, np.degrees(np.arcsin(np.clip(los[..., 2], -1, 1))) >= emin_deg


@par
def _geom(r, p, enu, emin, rho, los, vis):
    T, U, S = rho.shape
    for t in prange(T):
        for u in range(U):
            m = enu[t, u]
            for s in range(S):
                x, y, z = r[t, s, 0] - p[t, u, 0], r[t, s, 1] - p[t, u, 1], r[t, s, 2] - p[t, u, 2]
                d = math.sqrt(x * x + y * y + z * z)
                rho[t, u, s] = d
                for k in range(3):
                    los[t, u, s, k] = (m[k, 0] * x + m[k, 1] * y + m[k, 2] * z) / d
                vis[t, u, s] = math.degrees(math.asin(max(-1.0, min(1.0, los[t, u, s, 2])))) >= emin


def geom_nb(r_sat, r_site, enu, emin_deg):
    shape = (len(r_sat), r_site.shape[1], r_sat.shape[1])
    out = np.empty(shape), np.empty(shape + (3,)), np.empty(shape, bool)
    _geom(r_sat, r_site, enu, float(emin_deg), *out)
    return out


# ---- ISL line of sight ----
def pairs_np(r, eps_km=1e-3, chunk=500):
    """range_km (T,P) as float32, like the ISL file; 0 where the Moon blocks the pair."""
    i, j = np.triu_indices(r.shape[1], 1)
    rng = np.empty((len(r), len(i)), "f4")
    for a in range(0, len(r), chunk):
        p = r[a:a + chunk, i]
        s = r[a:a + chunk, j] - p
        d2 = np.einsum("tpk,tpk->tp", s, s)
        f = np.clip(-np.einsum("tpk,tpk->tp", p, s) / np.maximum(d2, 1e-30), 0, 1)
        c = p + f[..., None] * s  # closest point to the Moon's centre
        ok = (np.einsum("tpk,tpk->tp", c, c) > R2) & (d2 >= eps_km**2)
        rng[a:a + chunk] = np.where(ok, np.sqrt(d2), 0)
    return rng


@par
def _pairs(r, eps2, rng):
    S = r.shape[1]
    for t in prange(len(r)):
        k = 0
        for i in range(S - 1):
            px, py, pz = r[t, i, 0], r[t, i, 1], r[t, i, 2]
            for j in range(i + 1, S):
                sx, sy, sz = r[t, j, 0] - px, r[t, j, 1] - py, r[t, j, 2] - pz
                d2 = sx * sx + sy * sy + sz * sz
                rng[t, k] = 0
                if d2 >= eps2:
                    f = min(1.0, max(0.0, -(px * sx + py * sy + pz * sz) / d2))
                    x, y, z = px + f * sx, py + f * sy, pz + f * sz
                    if x * x + y * y + z * z > R2:
                        rng[t, k] = math.sqrt(d2)
                k += 1


def pairs_nb(r, eps_km=1e-3):
    rng = np.empty((len(r), r.shape[1] * (r.shape[1] - 1) // 2), "f4")
    _pairs(r, eps_km**2, rng)
    return rng


# ---- ISL capacity ----
def isl_caps_np(rng, pc):
    """cap_ij, cap_ji (T,P) in bps. pc from pair_constants, with the rows of failed pairs set to 0."""
    d2 = (rng.astype(float) * 1e3) ** 2
    g = np.divide(1.0, d2, out=np.zeros_like(d2), where=rng > 0)
    return np.minimum(pc[:, 0] * g, pc[:, 1]), np.minimum(pc[:, 2] * g, pc[:, 3])


@par
def _isl_caps(rng, pc, cij, cji):
    for t in prange(len(rng)):
        for k in range(rng.shape[1]):
            d = rng[t, k] * 1e3
            g = 1 / (d * d) if d > 0 else 0.0
            cij[t, k] = min(pc[k, 0] * g, pc[k, 1])
            cji[t, k] = min(pc[k, 2] * g, pc[k, 3])


def isl_caps_nb(rng, pc):
    out = np.empty(rng.shape), np.empty(rng.shape)
    _isl_caps(rng.astype(float), pc, *out)
    return out


# ---- ISL link selection (network_performance._steps_visible and _update_isl_links) ----
@njit
def steps_left_nb(rng):
    """(T,P) uint16: steps each pair stays in view, counting this one. Geometry only, so once per design."""
    left = np.zeros(rng.shape, np.uint16)
    T, P = rng.shape
    for t in range(T - 1, -1, -1):
        for k in range(P):
            if rng[t, k] > 0:
                left[t, k] = 1 if t == T - 1 else min(int(left[t + 1, k]), 65534) + 1
    return left


@njit
def _merge(label, a, b):
    for s in range(len(label)):
        if label[s] == a:
            label[s] = b


@njit
def _stable_sort(cand, key):
    return cand[np.argsort(key, kind="mergesort")]


@njit
def _select(start, rng, cij, cji, left, ii, jj, terminals, held, chosen):
    """
    Fill chosen[start:]. Returns the first step that needs the swap repair, or T at the end.

    held (P,) is the links in use before `start`. Later steps use the row above in `chosen`.
    """
    T, P = rng.shape
    S = len(terminals)
    for t in range(start, T):
        prev = held if t == start else chosen[t - 1]
        now = chosen[t]
        now[:] = False
        usable = lambda k: min(cij[t, k], cji[t, k]) > 0 and terminals[ii[k]] > 0 and terminals[jj[k]] > 0

        # What is still held, and the groups it forms
        free, label = terminals.copy(), np.arange(S)
        lost = n_held = 0
        for k in range(P):
            if prev[k]:
                n_held += 1
                if usable(k):
                    now[k] = True
                    free[ii[k]] -= 1
                    free[jj[k]] -= 1
                    _merge(label, label[ii[k]], label[jj[k]])
                else:
                    lost += 1
        if n_held and not lost:
            group, together = -1, True
            for s in range(S):
                if terminals[s] > 0:
                    together &= group in (-1, label[s])
                    group = label[s]
            if together:
                continue

        # If no link could join two groups, src/'s two passes come to: keep the held links, then
        # fill free terminals. Only links with both ends free need sorting. Otherwise start over.
        joins = False
        for k in range(P):
            if label[ii[k]] != label[jj[k]] and usable(k):
                joins = True
                break
        if joins:
            now[:] = False
            free, label = terminals.copy(), np.arange(S)

        cand = np.empty(P, np.int64)
        n = 0
        for k in range(P):
            if not now[k] and free[ii[k]] > 0 and free[jj[k]] > 0 and usable(k):
                cand[n] = k
                n += 1
        # Already in (i, j) order, so stable sorts from the last key to the first give src/'s order
        cand = cand[:n]
        cand = _stable_sort(cand, np.array([float(rng[t, k]) for k in cand]))
        cand = _stable_sort(cand, np.array([-min(cij[t, k], cji[t, k]) for k in cand]))
        cand = _stable_sort(cand, np.array([-float(left[t, k]) for k in cand]))
        cand = _stable_sort(cand, np.array([0.0 if prev[k] else 1.0 for k in cand]))

        for connecting in (True, False):
            if connecting and not joins:
                continue
            for k in cand:
                i, j = ii[k], jj[k]
                if now[k] or free[i] <= 0 or free[j] <= 0 or (connecting and label[i] == label[j]):
                    continue
                now[k] = True
                free[i] -= 1
                free[j] -= 1
                _merge(label, label[i], label[j])
            if connecting:
                for k in cand:
                    if label[ii[k]] != label[jj[k]]:
                        return t
    return T


def select_nb(rng, cij, cji, left, terminals, held=None):
    """
    chosen (T,P) and the number of timesteps that needed the repair step.

    left comes from steps_left_nb on the WHOLE time grid. terminals must be 0 where the ISL has
    failed, as in src/. To process a long run in pieces, pass the last row of `chosen` from one
    piece as `held` for the next.

    The greedy passes are compiled. Timesteps where groups remain that some link could still
    join go to src/'s Python _update_isl_links, so the result is always the same.
    """
    terminals = np.asarray(terminals, np.int64)
    ii, jj = np.triu_indices(len(terminals), 1)
    chosen, repaired, t = np.empty(rng.shape, bool), 0, 0
    held = np.zeros(len(ii), bool) if held is None else held
    while (stop := _select(t, rng, cij, cji, left, ii, jj, terminals, held, chosen)) < len(rng):
        if stop > t:
            held = chosen[stop - 1]
        chosen[stop] = select_src(rng[stop], cij[stop], cji[stop], left[stop], terminals, held)
        held, repaired, t = chosen[stop], repaired + 1, stop + 1
    return chosen, repaired


def select_src(rng, cij, cji, left, terminals, held):
    """src/'s selection for one timestep, on (P,) arrays."""
    S = len(terminals)
    ii, jj = np.triu_indices(S, 1)
    ks = np.nonzero(np.minimum(cij, cji) > 0)[0]
    links = [net.IslLink(int(ii[k]), int(jj[k]), float(cij[k]), float(cji[k]), float(rng[k])) for k in ks]
    where = {(x.i, x.j): k for x, k in zip(links, ks)}
    steps = np.zeros((S, S), np.uint16)
    steps[ii, jj] = left
    out = np.zeros(len(ii), bool)
    for x in net._update_isl_links(links, [int(n) for n in terminals], pairs_of(held, ii, jj), steps):
        out[where[x.i, x.j]] = True
    return out


def pairs_of(row, ii, jj):
    return {(int(ii[k]), int(jj[k])) for k in np.nonzero(row)[0]}


# ---- routing ----
@par
def _route(cij, cji, chosen, ii, jj, A, sink, u2d, u2u):
    T, U, S = A.shape
    for t in prange(T):
        W = np.zeros((S, S))
        for k in range(len(ii)):
            if chosen[t, k]:
                W[ii[k], jj[k]] = cij[t, k]
                W[jj[k], ii[k]] = cji[t, k]
        for u in range(U):
            best, done = A[t, u].copy(), np.zeros(S, np.bool_)
            while True:
                i, m = -1, 0.0
                for s in range(S):
                    if not done[s] and best[s] > m:
                        i, m = s, best[s]
                if i < 0:
                    break
                done[i] = True
                for j in range(S):
                    best[j] = max(best[j], min(m, W[i, j]))
            u2d[t, u] = 0
            for q in range(U):
                u2u[t, u, q] = 0
            for s in range(S):
                if sink[t, s]:
                    u2d[t, u] = max(u2d[t, u], best[s])
                for q in range(U):
                    if q != u:
                        u2u[t, u, q] = max(u2u[t, u, q], min(best[s], A[t, q, s]))


def route_nb(cij, cji, chosen, A, sink):
    """
    Widest path: user-to-DTE (T,U) and user-to-user (T,U,U), in bps.

    One Dijkstra per source user serves every destination. A (T,U,S) is user-satellite capacity;
    sink (T,S) is Earth relays, which change with time. Correct for unequal capacities in the two
    directions, which a maximum spanning tree is not.
    """
    T, U, S = A.shape
    out = np.empty((T, U)), np.empty((T, U, U))
    _route(cij, cji, chosen, *np.triu_indices(S, 1), A, sink, *out)
    return out


# ---- PNT ----
def pnt_np(los, vis, sigma_range, sigma_up, chunk=1000):
    """sigma2d, sigma3d (T,U) in m and satellite count. vis must already exclude dead PNT payloads."""
    n = vis.sum(-1)
    s2, s3 = np.full(n.shape, NO_FIX), np.full(n.shape, NO_FIX)
    for a in range(0, len(los), chunk):
        c = slice(a, a + chunk)
        H = los[c] * vis[c][..., None]
        G = H.swapaxes(-1, -2) @ H
        r, q = (vis[c] * sigma_range).max(-1), (vis[c] * sigma_up).max(-1)
        with np.errstate(divide="ignore", invalid="ignore"):
            f = G[..., 2, 2] + (r / q) ** 2
            x, y = G[..., 0, 2], G[..., 1, 2]
            h00, h01, h11 = G[..., 0, 0] - x * x / f, G[..., 0, 1] - x * y / f, G[..., 1, 1] - y * y / f
            low = (h00 + h11) / 2 - np.hypot((h00 - h11) / 2, h01)
            det = h00 * h11 - h01**2
            v2 = (h00 + h11) / det
            v3 = v2 + 1 / f + (x * x * h11 - 2 * x * y * h01 + y * y * h00) / (det * f * f)
            fix = (n[c] >= 2) & (low > 1e-12 * n[c])
            s2[c] = np.where(fix, np.minimum(r * np.sqrt(v2), NO_FIX), NO_FIX)
            s3[c] = np.where(fix, np.minimum(r * np.sqrt(v3), NO_FIX), NO_FIX)
    return s2, s3, n


@par
def _pnt(los, vis, sr, su, s2, s3, n):
    T, U, S = vis.shape
    for t in prange(T):
        for u in range(U):
            a = b = d = x = y = f = r = q = 0.0
            m = 0
            for s in range(S):
                if vis[t, u, s]:
                    e, o, z = los[t, u, s, 0], los[t, u, s, 1], los[t, u, s, 2]
                    a += e * e; b += e * o; d += o * o; x += e * z; y += o * z; f += z * z
                    r, q, m = max(r, sr[s]), max(q, su[s]), m + 1
            n[t, u], s2[t, u], s3[t, u] = m, NO_FIX, NO_FIX
            if m < 2:
                continue
            f += (r / q) ** 2
            a -= x * x / f; b -= x * y / f; d -= y * y / f  # horizontal information, up removed
            if (a + d) / 2 - math.hypot((a - d) / 2, b) <= 1e-12 * m:
                continue
            det = a * d - b * b
            v2 = (a + d) / det
            v3 = v2 + 1 / f + (x * x * d - 2 * x * y * b + y * y * a) / (det * f * f)
            s2[t, u], s3[t, u] = min(r * math.sqrt(v2), NO_FIX), min(r * math.sqrt(v3), NO_FIX)


def pnt_nb(los, vis, sigma_range, sigma_up):
    shape = vis.shape[:2]
    out = np.empty(shape), np.empty(shape), np.empty(shape, np.int64)
    _pnt(los, vis, sigma_range, sigma_up, *out)
    return out
