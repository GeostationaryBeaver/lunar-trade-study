#!/usr/bin/env python3
"""
plot_lagrange_geometry.py

Plot the Lagrange relay geometry at one timestep of widest_path_dte.py and
label each hop of the two relay chains with its distance and rate:
  Chain A: Hub -> SM_L4 -> SE_L5 -> GEO
  Chain B: Hub -> SM_L5 -> SE_L4 -> GEO

Node positions and hop rates come from the same functions used by
widest_path_dte.py (ecliptic frame, Optical-sym terminal, solar exclusion).

Usage:
    python plot_lagrange_geometry.py --step 55
"""

import argparse
import sys
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import spiceypy as sp

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import widest_path_dte as wp

KM_PER_AU = wp.AU_TO_M / 1e3


def node_positions_km(step: int, start_utc: str, n_steps: int) -> tuple:
    """Heliocentric node positions (km) and Mars position at one timestep, as in wp.run()."""
    wp.ensure_spice_initialized()
    et0 = wp.et_from_utc(start_utc)
    et = et0 + step * wp.SYNODIC_PERIOD_DAYS * 86400.0 / n_steps
    mars_km = wp.body_pos_km("MARS BARYCENTER", et, "SUN")
    earth_km = wp.body_pos_km("EARTH BARYCENTER", et, "SUN")
    hub_a_mars = wp.hub_pos_mars_centered_km(wp.HUB_A_LON_DEG, et, et0)
    hub_b_mars = wp.hub_pos_mars_centered_km(wp.HUB_B_LON_DEG, et, et0)
    pos = {
        "Hub_A": mars_km + hub_a_mars,
        "Hub_B": mars_km + hub_b_mars,
        "SM_L4": wp.lagrange_l4_pos_km(mars_km),
        "SM_L5": wp.lagrange_l5_pos_km(mars_km),
        "SE_L4": wp.lagrange_l4_pos_km(earth_km),
        "SE_L5": wp.lagrange_l5_pos_km(earth_km),
        "GEO_A": earth_km,
    }
    return pos, mars_km, sp.et2utc(et, "ISOC", 0)


def chain_hops(pos: dict, mars_km: np.ndarray, hub: str, chain: list) -> list:
    """List of (from, to, dist_au, rate_mbps) for hub -> chain."""
    nodes = [hub] + chain
    hops = []
    for a, b in zip(nodes[:-1], nodes[1:]):
        terminal = wp.TERMINAL_GEO if b in wp.GEO_NODES else wp.TERMINAL_SPACE
        rate = wp.hop_rate_bps(
            pos[a], pos[b], terminal, wp.SUN_EXCLUSION_DEG,
            mars_km, wp._mars_mean_radius_km(),
        ) / 1e6
        dist = np.linalg.norm(pos[b] - pos[a]) / KM_PER_AU
        hops.append((a, b, dist, rate))
    return hops


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--step", type=int, required=True)
    parser.add_argument("--start", default=wp.DEFAULT_START_UTC)
    parser.add_argument("--steps", type=int, default=wp.DEFAULT_STEPS)
    args = parser.parse_args()

    pos, mars_km, utc = node_positions_km(args.step, args.start, args.steps)
    chains = {
        "A": (["SM_L4", "SE_L5", "GEO_A"], "tab:green"),
        "B": (["SM_L5", "SE_L4", "GEO_A"], "tab:red"),
    }

    # Pick the hub that gives each chain its best bottleneck
    results = {}
    for name, (chain, _) in chains.items():
        best = None
        for hub in wp.HUB_NODES:
            hops = chain_hops(pos, mars_km, hub, chain)
            bottleneck = min(h[3] for h in hops)
            if best is None or bottleneck > best[1]:
                best = (hops, bottleneck)
        results[name] = best

    print(f"Step {args.step}  {utc}")
    for name, (hops, bottleneck) in results.items():
        print(f"Chain {name}: bottleneck {bottleneck:.1f} Mbps")
        for a, b, d, r in hops:
            print(f"  {a} -> {b}: {d:.3f} AU, {r:.1f} Mbps")

    xy = {k: v[:2] / KM_PER_AU for k, v in pos.items()}
    fig, ax = plt.subplots(figsize=(7, 7))
    theta = np.linspace(0, 2 * np.pi, 360)
    r_mars = np.linalg.norm(pos["SM_L4"]) / KM_PER_AU
    r_earth = np.linalg.norm(pos["SE_L4"]) / KM_PER_AU
    for r in (r_mars, r_earth):
        ax.plot(r * np.cos(theta), r * np.sin(theta), color="0.85", lw=0.8, zorder=0)
    ax.plot(0, 0, "o", color="gold", ms=14, zorder=3)
    ax.annotate("Sun", (0, 0), textcoords="offset points", xytext=(0, -18), ha="center")

    for name, (chain, color) in chains.items():
        hops, bottleneck = results[name]
        for a, b, d, r in hops:
            p, q = xy[a], xy[b]
            ax.annotate("", xy=q, xytext=p,
                        arrowprops=dict(arrowstyle="->", color=color, lw=1.8, ls="--"))
            mid = (p + q) / 2
            weight = "bold" if r == bottleneck else "normal"
            ax.text(mid[0], mid[1], f"{d:.2f} AU\n{r:.1f} Mbps", color=color,
                    fontsize=9, ha="center", va="center", weight=weight,
                    bbox=dict(fc="white", ec="none", alpha=0.8, pad=1))
        ax.plot([], [], color=color, ls="--",
                label=f"Chain {name}: bottleneck {bottleneck:.1f} Mbps")

    labels = {"Hub_A": "Mars", "SM_L4": "SM L4", "SM_L5": "SM L5",
              "SE_L4": "SE L4", "SE_L5": "SE L5", "GEO_A": "Earth"}
    # Label offsets (points); SM L4 goes below-left to clear the Chain A hop label
    offsets = {"SM_L4": (-8, -16)}
    for k, text in labels.items():
        ax.plot(*xy[k], "ko", ms=6, zorder=4)
        dx, dy = offsets.get(k, (8, 8))
        ax.annotate(text, xy[k], textcoords="offset points", xytext=(dx, dy),
                    ha="right" if dx < 0 else "left")

    lim = 1.15 * r_mars
    ax.set_xlim(-lim, lim)
    ax.set_ylim(-lim, lim)
    ax.set_aspect("equal")
    ax.set_xlabel("Ecliptic X (AU)")
    ax.set_ylabel("Ecliptic Y (AU)")
    ax.legend(loc="lower left")
    ax.set_title(f"Relay geometry, {utc[:10]}")
    fig.tight_layout()

    out = Path(__file__).parent / "images" / f"lagrange_geometry_step{args.step}.png"
    fig.savefig(out, dpi=300)
    print(f"Saved {out}")


if __name__ == "__main__":
    main()
