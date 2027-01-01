"""
widest_path_dte.py

Best data rate from each satellite to Earth, directly or through other satellites.

At each time step, every satellite in a config looks for its fastest route to Earth. A route
is as fast as its slowest hop, and may use at most `--max-relays` relays (6 unless changed).
That limit is printed and written in every row of the results.

Rules:
  - Hops between satellites: the same crosslink rules as network_performance.py, so links are
    limited by terminals and held until one is lost.
  - Hops to Earth: each spacecraft's own DTE radio, as in dte_performance.py. Earth is one
    point. There are no ground stations, and it never fails.
  - The Moon blocks a hop that passes through it.
  - Optical hops stop when either end would look within `--exclusion-deg` of the Sun, because
    sunlight would swamp the receiver. Radio hops are not affected. The rule is applied before
    links are chosen, so links can differ from the main model's unless it is set to 0.

This covers satellite to Earth only, not surface user to Earth.

Monte Carlo (if the config enables it): failures are redrawn at every time step, n_samples
times. They show the chance of a rate at one moment, not how long an outage lasts or how a
mission goes, so don't compare them with main.py, which keeps one draw for a whole run. Links
are chosen before failures and not re-chosen around them, which usually understates rates.

Results go to results/widest_path_runs/:
  widest_path_steps_*.csv    a row per time step and satellite
  widest_path_summary_*.csv  a row per satellite, over all time steps (and failure draws)

Usage:
  python src/widest_path_dte.py configurations/simple_lunar_config.yaml
  python src/widest_path_dte.py configurations/simple_lunar_config.yaml --max-relays 3
"""

from __future__ import annotations

import argparse
import csv
from collections import Counter, deque
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import spiceypy as sp

from constellation import Constellation, load_from_yaml_auto
from dte_performance import (
    ABERRATION,
    INERTIAL_FRAME,
    DteSettings,
    _copy_with_margin,
    _earth_links,
    _earth_positions_km,
    _extra_loss_linear_from_db,
    ensure_spice_initialized,
)
from ephemeris import get_states, satellite_ids
from monte_carlo import MonteCarloSettings, ScenarioEvents, sample_failures_for_satellites
from network_performance import (
    IslLink,
    _build_spacecraft_mode_maps,
    _candidate_isl_links,
    _ensure_isl_npz,
    _isl_terminals_by_sat,
    _link_params_for_sat,
    _per_sat_modes,
    _steps_visible,
    _update_isl_links,
)
from presets import CROSSLINK_PRESETS, DTE_PRESETS, LinkParams
from roi_coverage import CoverageConfig
from throughput import combine_link_params, estimate_data_rate
from yaml_loader import load_yaml

# ---------------------------- Config ----------------------------

EARTH = "EARTH"
SUN_EXCLUSION_DEG = 5.0
MAX_RELAYS = 6  # most relays one route may use
DEFAULT_OUT_DIR = Path("results/widest_path_runs")

RateCache = Dict[Tuple[str, str], float]  # {(from, to): bps}


@dataclass(frozen=True)
class RouteSettings:
    """Options from the command line."""

    max_relays: int = MAX_RELAYS
    exclusion_deg: float = SUN_EXCLUSION_DEG
    relays: Optional[Tuple[str, ...]] = None  # satellites that may relay; None means all

    def __post_init__(self) -> None:
        if self.max_relays < 0:
            raise ValueError(f"max_relays must be 0 or more, got {self.max_relays}.")
        if not 0.0 <= self.exclusion_deg <= 180.0:
            raise ValueError(f"exclusion_deg must be from 0 to 180, got {self.exclusion_deg}.")

    @property
    def relay_text(self) -> str:
        return "all" if self.relays is None else (",".join(self.relays) or "none")


# ---------------------------- Geometry ----------------------------


def sun_separation_deg(a_km: np.ndarray, b_km: np.ndarray, sun_km: np.ndarray) -> np.ndarray:
    """
    Smaller of the two Sun-separation angles seen from each end of link a-b: the angle
    between the line of sight to the other node and the direction to the Sun.

    Positions share one origin; the last axis is x, y, z.
    """

    def angle_deg(u: np.ndarray, v: np.ndarray) -> np.ndarray:
        cos_ang = np.sum(u * v, axis=-1) / (np.linalg.norm(u, axis=-1) * np.linalg.norm(v, axis=-1))
        return np.degrees(np.arccos(np.clip(cos_ang, -1.0, 1.0)))

    at_a = angle_deg(b_km - a_km, sun_km - a_km)
    at_b = angle_deg(a_km - b_km, sun_km - b_km)
    return np.minimum(at_a, at_b)


def _sun_positions_km(times_et: np.ndarray) -> np.ndarray:
    """The Sun's apparent position from the Moon's centre at each time, (T, 3) km in J2000."""
    ensure_spice_initialized()
    pos, _ = sp.spkpos("SUN", times_et, INERTIAL_FRAME, ABERRATION, "MOON")
    return np.asarray(pos, dtype=float).reshape(-1, 3)


# ---------------------------- Hop rates ----------------------------


def _is_optical(p: LinkParams) -> bool:
    return p.photons_per_bit is not None


class HopRates:
    """
    The rate of every usable hop at each time step, with nothing failed.

    Steps must be read in order, because links are held from one step to the next.
    """

    def __init__(
        self,
        constel: Constellation,
        raw_cfg: Dict[str, Any],
        cov_cfg: CoverageConfig,
        dte_settings: DteSettings,
        exclusion_deg: float,
    ):
        sats = constel.to_satellite_dicts()
        self.names = satellite_ids(sats)
        _, self.times_et, epoch_et = cov_cfg.time_grid()
        r_km, _ = get_states(sats, self.times_et, epoch_et=epoch_et)
        sun_km = _sun_positions_km(self.times_et)

        # --- Hops to Earth ---
        dte_by_spacecraft = _build_spacecraft_mode_maps(raw_cfg)[2]
        modes = {n: dte_by_spacecraft[str(s["spacecraft_id"])] for n, s in zip(self.names, sats)}
        self.dte_params = _link_params_for_sat(modes, DTE_PRESETS)
        self.dte_loss = _extra_loss_linear_from_db(dte_settings.losses_db)
        self.sees_earth, self.earth_range_km = _earth_links(sats, cov_cfg, dte_settings.emin_deg)
        earth_km = _earth_positions_km(self.times_et)
        for i, name in enumerate(self.names):
            p = self.dte_params.get(name)
            if p is not None and _is_optical(p):
                self.sees_earth[:, i] &= sun_separation_deg(r_km[:, i], earth_km, sun_km) >= exclusion_deg

        # --- Hops between satellites ---
        feasible, self.isl_range_km, meta = _ensure_isl_npz(sats, cov_cfg)
        if meta["sat_ids"] != self.names:
            raise RuntimeError("The ISL file lists satellites in a different order.")
        self.isl_in_view = feasible.copy()
        params = _link_params_for_sat(_per_sat_modes(constel, raw_cfg)[1], CROSSLINK_PRESETS)
        self.isl_pair_params: Dict[Tuple[int, int], Tuple[LinkParams, LinkParams]] = {}
        for i, a in enumerate(self.names):
            for j in range(i + 1, len(self.names)):
                b = self.names[j]
                if a not in params or b not in params:
                    continue
                p_ij, p_ji = combine_link_params(params[a], params[b]), combine_link_params(params[b], params[a])
                if p_ij is None or p_ji is None:
                    continue
                self.isl_pair_params[i, j] = (p_ij, p_ji)
                if _is_optical(p_ij):
                    t = np.flatnonzero(feasible[:, i, j])
                    clear = sun_separation_deg(r_km[t, i], r_km[t, j], sun_km[t]) >= exclusion_deg
                    self.isl_in_view[t, i, j] = self.isl_in_view[t, j, i] = clear
        terminals = _isl_terminals_by_sat(constel, raw_cfg)
        self.terminals = [terminals[n] if n in params else 0 for n in self.names]
        losses = (raw_cfg.get("sim_settings") or {}).get("isl_losses") or []
        self.isl_losses_db = sum(float(x) for x in losses)

    def __iter__(self):
        """Each step's rate cache, in order."""
        steps_left = _steps_visible(self.isl_in_view)
        held: set = set()
        for t in range(len(self.times_et)):
            candidates = _candidate_isl_links(
                self.isl_in_view[t], self.isl_range_km[t], self.isl_pair_params, self.isl_losses_db
            )
            active = _update_isl_links(candidates, self.terminals, held, steps_left[t])
            held = {(link.i, link.j) for link in active}
            yield self._build_rate_cache(t, active)

    def _build_rate_cache(self, t: int, active: List[IslLink]) -> RateCache:
        """Rate of every usable hop at step t. Hops that aren't usable are left out."""
        cache: RateCache = {}
        for link in active:
            a, b = self.names[link.i], self.names[link.j]
            cache[a, b], cache[b, a] = link.cap_ij_bps, link.cap_ji_bps
        for i, name in enumerate(self.names):
            p = self.dte_params.get(name)
            if p is not None and self.sees_earth[t, i]:
                p = _copy_with_margin(p, p.derating_factor_linear * self.dte_loss)
                cache[name, EARTH] = float(
                    estimate_data_rate(float(self.earth_range_km[t, i]) * 1e3, p)["data_rate_bps"]
                )
        return cache


# ---------------------------- BFS widest path ----------------------------


def widest_path_rate_bps(
    rate_cache: dict,
    sources: list,
    relays: list,
    sinks: list,
    max_relays: int = MAX_RELAYS,
) -> tuple:
    """
    Find the widest path from any source to any sink, optionally through relays.
    Uses precomputed rate_cache -- no geometry calls inside BFS.
    Returns (best_rate_bps, route), where route is "none" or names joined by "->".

    rate_cache: {(from, to): rate in bps}. A missing hop counts as 0
    sources:    where routes start
    relays:     nodes a route may pass through
    sinks:      where routes end
    max_relays: most relays a route may use; 0 means direct only

    Routes grow one hop at a time, so shorter ones are always looked at first. A route is
    dropped if an earlier one from the same source reached the same node at least as fast:
    whatever follows, the earlier route does as well with no more relays. This only saves
    time. It never changes the best rate or the route returned.
    """
    if not sources or not sinks:
        return 0.0, "none"

    best_rate = 0.0
    best_path = "none"

    for source in sources:
        fastest_to = {source: float("inf")}  # best rate found so far to each node
        queue = deque()
        queue.append((source, frozenset([source]), [source], float("inf")))
        while queue:
            node, visited, path, bottleneck = queue.popleft()
            # Try hop to each sink
            for sink in sinks:
                r = rate_cache.get((node, sink), 0.0)
                path_rate = min(bottleneck, r)
                if path_rate > best_rate:
                    best_rate = path_rate
                    best_path = "->".join(path + [sink])
            # Expand to unvisited relays. path holds the source and the relays so far
            if len(path) <= max_relays:
                for nxt in relays:
                    if nxt not in visited:
                        r = rate_cache.get((node, nxt), 0.0)
                        if r > 0.0:
                            new_bottleneck = min(bottleneck, r)
                            if new_bottleneck <= fastest_to.get(nxt, 0.0):
                                continue
                            fastest_to[nxt] = new_bottleneck
                            queue.append(
                                (nxt, visited | {nxt}, path + [nxt], new_bottleneck)
                            )

    return best_rate, best_path


# ---------------------------- Monte Carlo ----------------------------


def _without_failures(rate_cache: RateCache, events: ScenarioEvents) -> RateCache:
    """
    A copy of the cache without the hops that these failures stop.

    A failed DTE radio stops only that satellite's hop to Earth. A failed crosslink stops only
    its hops to and from other satellites. A failed satellite loses both.
    """
    no_dte = {*events.failed_satellites, *events.failed_dte}
    no_isl = {*events.failed_satellites, *events.failed_isl}
    return {
        (a, b): rate
        for (a, b), rate in rate_cache.items()
        if (a not in no_dte if b == EARTH else a not in no_isl and b not in no_isl)
    }


def run_mc_timestep(
    rate_cache: RateCache,
    names: List[str],
    relays: List[str],
    mc: MonteCarloSettings,
    rng: np.random.Generator,
    max_relays: int = MAX_RELAYS,
) -> np.ndarray:
    """
    Run mc.n_samples failure draws for one timestep.
    rate_cache is precomputed once per timestep -- reused across all samples, never changed.

    Every satellite is drawn for, in order, including those that may not relay.

    Returns (n_samples, satellites) best rates in bps. A failed satellite's own rate is 0.
    """
    rates = np.zeros((mc.n_samples, len(names)), dtype=float)
    for k in range(mc.n_samples):
        events = sample_failures_for_satellites(satellite_names=names, mc=mc, rng=rng)
        working = _without_failures(rate_cache, events)
        for i, name in enumerate(names):
            rates[k, i], _ = widest_path_rate_bps(working, [name], relays, [EARTH], max_relays)
    return rates


# ---------------------------- Results ----------------------------

_MC_COLUMNS = ["mc_mean_mbps", "mc_p5_mbps", "mc_p50_mbps", "mc_p95_mbps", "mc_pct_above_threshold"]
_RUN_COLUMNS = ["config_name", "constellation_id", "satellite", "max_relays", "relays_allowed", "sun_exclusion_deg"]
STEP_COLUMNS = [*_RUN_COLUMNS, "step", "utc", "direct_mbps", "best_mbps", "relays_used", "route", *_MC_COLUMNS]
SUMMARY_COLUMNS = [
    *_RUN_COLUMNS, "threshold_mbps",
    "direct_p5_mbps", "direct_p50_mbps", "direct_p95_mbps", "direct_pct_above_threshold",
    "best_p5_mbps", "best_p50_mbps", "best_p95_mbps", "best_pct_above_threshold",
    "pct_time_relayed", "most_relays_used", "most_common_route", *_MC_COLUMNS,
]


def _stats(prefix: str, mbps: np.ndarray, threshold_mbps: float) -> Dict[str, float]:
    p5, p50, p95 = np.percentile(mbps, [5, 50, 95])
    return {
        f"{prefix}_p5_mbps": round(float(p5), 3),
        f"{prefix}_p50_mbps": round(float(p50), 3),
        f"{prefix}_p95_mbps": round(float(p95), 3),
        f"{prefix}_pct_above_threshold": round(100.0 * float(np.mean(mbps >= threshold_mbps)), 2),
    }


def _mc_stats(mbps: np.ndarray, threshold_mbps: float) -> Dict[str, float]:
    return {"mc_mean_mbps": round(float(np.mean(mbps)), 3), **_stats("mc", mbps, threshold_mbps)}


def run_for_constellation(
    constel: Constellation,
    raw_cfg: Dict[str, Any],
    cov_cfg: CoverageConfig,
    dte_settings: DteSettings,
    settings: RouteSettings,
    config_name: str = "",
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """(rows per time step and satellite, rows per satellite) for one design."""
    mc = MonteCarloSettings.from_yaml_dict(raw_cfg)
    rng = np.random.default_rng(mc.random_seed)
    threshold = dte_settings.throughput_threshold_mbps
    hops = HopRates(constel, raw_cfg, cov_cfg, dte_settings, settings.exclusion_deg)
    names = hops.names
    relays = [n for n in names if settings.relays is None or n in settings.relays]

    def labels(name: str) -> Dict[str, Any]:
        return {
            "config_name": config_name,
            "constellation_id": constel.identifier,
            "satellite": name,
            "max_relays": settings.max_relays,
            "relays_allowed": settings.relay_text,
            "sun_exclusion_deg": settings.exclusion_deg,
        }

    T, S = len(hops.times_et), len(names)
    direct, best = np.zeros((T, S)), np.zeros((T, S))  # Mbps
    relays_used = np.zeros((T, S), dtype=int)
    routes: List[Counter] = [Counter() for _ in names]
    draws: List[np.ndarray] = []  # one (n_samples, S) array per step, Mbps
    steps: List[Dict[str, Any]] = []

    for t, rate_cache in enumerate(hops):
        if t and t % max(T // 5, 1) == 0:
            print(f"[widest_path] {constel.identifier}: step {t} of {T}", flush=True)
        utc = sp.et2utc(float(hops.times_et[t]), "ISOC", 0)
        if mc.enabled:
            draws.append(run_mc_timestep(rate_cache, names, relays, mc, rng, settings.max_relays) / 1e6)
        for i, name in enumerate(names):
            rate, route = widest_path_rate_bps(rate_cache, [name], relays, [EARTH], settings.max_relays)
            direct[t, i] = rate_cache.get((name, EARTH), 0.0) / 1e6
            best[t, i] = rate / 1e6
            relays_used[t, i] = max(route.count("->") - 1, 0)
            routes[i][route] += 1
            steps.append({
                **labels(name), "step": t, "utc": utc,
                "direct_mbps": round(direct[t, i], 3), "best_mbps": round(best[t, i], 3),
                "relays_used": int(relays_used[t, i]), "route": route,
                **(_mc_stats(draws[t][:, i], threshold) if mc.enabled else {}),
            })

    pooled = np.concatenate(draws) if mc.enabled else None
    summary = [
        {
            **labels(name), "threshold_mbps": threshold,
            **_stats("direct", direct[:, i], threshold), **_stats("best", best[:, i], threshold),
            "pct_time_relayed": round(100.0 * float(np.mean(relays_used[:, i] > 0)), 2),
            "most_relays_used": int(relays_used[:, i].max()),
            "most_common_route": routes[i].most_common(1)[0][0],
            **(_mc_stats(pooled[:, i], threshold) if mc.enabled else {}),
        }
        for i, name in enumerate(names)
    ]
    return steps, summary


def _print_summary(summary: List[Dict[str, Any]], settings: RouteSettings) -> None:
    mc_on = "mc_p50_mbps" in summary[0]
    above = f">={summary[0]['threshold_mbps']:g} Mbps"
    print(f"\n=== Best route to Earth for {summary[0]['constellation_id']} ===")
    print(f"Most relays allowed per route: {settings.max_relays}")
    print(f"{'':<22}{'Direct only':>22}{'Best route':>24}{'Relays used':>24}" + (f"{'With failures':>24}" if mc_on else ""))
    print(f"{'Satellite':<22}{'P50 Mbps':>10}{above:>12}{'P50 Mbps':>12}{above:>12}{'% of time':>13}{'most':>11}"
          + (f"{'P50 Mbps':>12}{above:>12}" if mc_on else ""))
    for r in summary:
        print(
            f"{r['satellite']:<22}{r['direct_p50_mbps']:>10.1f}{r['direct_pct_above_threshold']:>11.1f}%"
            f"{r['best_p50_mbps']:>12.1f}{r['best_pct_above_threshold']:>11.1f}%"
            f"{r['pct_time_relayed']:>12.1f}%{r['most_relays_used']:>11d}"
            + (f"{r['mc_p50_mbps']:>12.1f}{r['mc_pct_above_threshold']:>11.1f}%" if mc_on else "")
        )


# ---------------------------- Main ----------------------------


def run(cfg_path: Path, settings: RouteSettings, out_dir: Path) -> Tuple[Path, Path]:
    """Evaluate every design in a config and write both CSVs. Returns their paths."""
    designs = load_from_yaml_auto(str(cfg_path))  # checks the config first
    designs = designs if isinstance(designs, list) else [designs]
    raw_cfg = load_yaml(cfg_path)
    cov_cfg = CoverageConfig.from_yaml(str(cfg_path))
    dte_settings = DteSettings.from_yaml(cfg_path)
    mc = MonteCarloSettings.from_yaml_dict(raw_cfg)

    known = {n for c in designs for n in satellite_ids(c.to_satellite_dicts())}
    if any("->" in n for n in known):
        raise ValueError("Shell names can't contain '->', which separates the satellites of a route.")
    if settings.relays:
        unknown = sorted(set(settings.relays) - known)
        if unknown:
            raise ValueError(f"Unknown relays {unknown}. Satellites in this config: {sorted(known)}.")

    print(f"[widest_path] Config: {cfg_path.name}, {len(designs)} design(s), {cov_cfg.n_steps} time steps")
    print(f"[widest_path] MAX RELAYS PER ROUTE: {settings.max_relays} (change with --max-relays)")
    print(f"[widest_path] Satellites that may relay: {settings.relay_text}")
    print(f"[widest_path] Sun exclusion: {settings.exclusion_deg:g} deg, optical links only")
    print(
        f"[widest_path] Monte Carlo: {mc.n_samples} failure draws at every time step, seed {mc.random_seed}"
        if mc.enabled else "[widest_path] Monte Carlo: off in the config, so no failures"
    )

    out_dir.mkdir(parents=True, exist_ok=True)
    tail = f"{cfg_path.stem}_max{settings.max_relays}relays_{datetime.now().strftime('%Y%m%d_%H%M%S_%f')}.csv"
    paths = out_dir / f"widest_path_steps_{tail}", out_dir / f"widest_path_summary_{tail}"
    with paths[0].open("w", newline="") as f_steps, paths[1].open("w", newline="") as f_summary:
        w_steps = csv.DictWriter(f_steps, fieldnames=STEP_COLUMNS)
        w_summary = csv.DictWriter(f_summary, fieldnames=SUMMARY_COLUMNS)
        w_steps.writeheader()
        w_summary.writeheader()
        for constel in designs:
            steps, summary = run_for_constellation(
                constel, raw_cfg, cov_cfg, dte_settings, settings, constel.name or cfg_path.stem
            )
            w_steps.writerows(steps)
            w_summary.writerows(summary)
            _print_summary(summary, settings)

    print(f"\n[widest_path] Per time step: {paths[0]}")
    print(f"[widest_path] Per satellite: {paths[1]}")
    return paths


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Best data rate from each satellite to Earth, directly or through relays"
    )
    parser.add_argument("config", type=Path, help="YAML configuration file")
    parser.add_argument(
        "--max-relays",
        type=int,
        default=MAX_RELAYS,
        help=f"Most relays one route may use; 0 means direct only (default: {MAX_RELAYS})",
    )
    parser.add_argument(
        "--exclusion-deg",
        type=float,
        default=SUN_EXCLUSION_DEG,
        help=f"Solar exclusion half-angle for optical links, deg (default: {SUN_EXCLUSION_DEG:g})",
    )
    parser.add_argument(
        "--relays",
        default="all",
        help="Comma-separated satellites that may relay, 'all', or 'none' for direct only. "
        "It limits routes only; crosslinks are chosen as usual (default: all)",
    )
    parser.add_argument(
        "--out", type=Path, default=DEFAULT_OUT_DIR, help=f"Output folder (default: {DEFAULT_OUT_DIR})"
    )
    args = parser.parse_args()
    if not args.config.is_file():
        parser.error(f"config not found: {args.config}")
    relays = {"all": None, "none": ()}.get(args.relays, tuple(x.strip() for x in args.relays.split(",")))
    try:
        settings = RouteSettings(args.max_relays, args.exclusion_deg, relays)
    except ValueError as e:
        parser.error(str(e))
    run(args.config, settings, args.out)


if __name__ == "__main__":
    main()


# ---------------------------- Unused Sun-Mars code ----------------------------
# Kept as comments so the team can decide whether any of it is worth reusing. hop_rate_bps calls
# the old sun_separation_deg, which put the Sun at the origin; the one above takes its position.

# MARS_ROT_RATE_RAD_S = 2.0 * math.pi / 88775.244147  # Mars sidereal rotation rate
# AREO_ALTITUDE_KM = 17031.0  # Areostationary altitude (km)
# MARS_RADIUS_KM = 3389.5  # Mars mean radius (km)
# # Lagrange points are placed by rotating each planet +/-60 deg about the frame Z axis,
# # so Z must be the ecliptic pole (J2000 Z is Earth's equatorial pole).
# LAGRANGE_FRAME = "ECLIPJ2000"
# N_MC_SAMPLES = 200
# MC_RANDOM_SEED = 42
# PROB_NODE_FAILURE = 0.10  # 10% per node
# AU_TO_M = 1.495978707e11
# HUB_A_LON_DEG = 160.0  # Hub A areostationary longitude
# HUB_B_LON_DEG = 220.0  # Hub B areostationary longitude
# SYNODIC_PERIOD_DAYS = 779.94
# DEFAULT_START_UTC = "2035-01-01T00:00:00"
# DEFAULT_STEPS = 78  # ~10 days per step over one synodic cycle
# THRESHOLD_MBPS = 100.0
#
# # All hops: symmetric terminal on every node (Mars, Lagrange, GEO).
# # Ae = 0.270 m^2 required for 100 Mbps at Mars aphelion (1.666 AU); ~76cm @ 60% eff.
# TERMINAL_SPACE = LinkParams(
#     wavelength_m=1.55e-6,
#     tx_power_w=63.0,
#     tx_effective_aperture_m2=0.270,
#     rx_effective_aperture_m2=0.270,
#     derating_factor_linear=1.2,
#     beams_per_terminal=1,
#     photons_per_bit=2.0,
# )
# TERMINAL_GEO = TERMINAL_SPACE
#
# # Failable nodes -- each has independent PROB_NODE_FAILURE chance per MC sample.
# # Hubs also subject to Mars occultation per timestep.
# ALL_NODE_NAMES = [
#     "Hub_A",
#     "Hub_B",
#     "SM_L4",
#     "SM_L5",
#     "SE_L4",
#     "SE_L5",
#     "GEO_A",
#     "GEO_B",
# ]
# RELAY_NODES = ["SM_L4", "SM_L5", "SE_L4", "SE_L5"]
# GEO_NODES = ["GEO_A", "GEO_B"]
# HUB_NODES = ["Hub_A", "Hub_B"]
#
#
# def et_from_utc(utc_str: str) -> float:
#     return sp.str2et(utc_str)
#
#
# def body_pos_km(body: str, et: float, observer: str = "SUN") -> np.ndarray:
#     state, _ = sp.spkezr(body, et, LAGRANGE_FRAME, ABERRATION, observer)
#     return np.array(state[:3], dtype=float)
#
#
# def lagrange_l4_pos_km(p2_km: np.ndarray) -> np.ndarray:
#     """L4: 60 deg ahead of parent body. Z preserved for inclination."""
#     r_3d = np.linalg.norm(p2_km)
#     theta = math.atan2(p2_km[1], p2_km[0]) + math.radians(60.0)
#     return np.array([r_3d * math.cos(theta), r_3d * math.sin(theta), p2_km[2]])
#
#
# def lagrange_l5_pos_km(p2_km: np.ndarray) -> np.ndarray:
#     """L5: 60 deg behind parent body. Z preserved for inclination."""
#     r_3d = np.linalg.norm(p2_km)
#     theta = math.atan2(p2_km[1], p2_km[0]) - math.radians(60.0)
#     return np.array([r_3d * math.cos(theta), r_3d * math.sin(theta), p2_km[2]])
#
#
# def hub_pos_mars_centered_km(lon_deg: float, et: float, et0: float) -> np.ndarray:
#     """
#     Areostationary hub position in Mars-centered inertial frame (km).
#     Circular equatorial orbit at areostationary altitude.
#     Longitude is areocentric longitude at epoch et0; rotates with Mars.
#     """
#     r = MARS_RADIUS_KM + AREO_ALTITUDE_KM
#     lon_rad = math.radians(lon_deg) + MARS_ROT_RATE_RAD_S * (et - et0)
#     return np.array([r * math.cos(lon_rad), r * math.sin(lon_rad), 0.0])
#
#
# def blocked_by_mars(
#     a_km: np.ndarray, b_km: np.ndarray, mars_km: np.ndarray, mars_R_km: float
# ) -> bool:
#     """True if segment a-b passes through the Mars sphere (heliocentric frame)."""
#     ab = b_km - a_km
#     t = np.clip(np.dot(mars_km - a_km, ab) / np.dot(ab, ab), 0.0, 1.0)
#     closest = a_km + t * ab
#     return bool(np.linalg.norm(closest - mars_km) < mars_R_km)
#
#
# def hop_rate_bps(
#     a_km: np.ndarray,
#     b_km: np.ndarray,
#     terminal: LinkParams,
#     exclusion_deg: float,
#     mars_km: np.ndarray,
#     mars_R_km: float,
# ) -> float:
#     """Rate in bps for one hop. Returns 0 if solar-excluded or occulted by Mars."""
#     if sun_separation_deg(a_km, b_km) < exclusion_deg:
#         return 0.0
#     if blocked_by_mars(a_km, b_km, mars_km, mars_R_km):
#         return 0.0
#     dist_m = np.linalg.norm(b_km - a_km) * 1e3
#     return float(estimate_data_rate_optical(dist_m, terminal)["data_rate_bps"])
#
#
# def build_rate_cache(
#     node_pos: dict, exclusion_deg: float, mars_km: np.ndarray, mars_R_km: float
# ) -> dict:
#     """
#     Precompute hop rates between all node pairs for a given timestep.
#     Called once per timestep; reused across all MC samples.
#
#     Cache key: (node_a, node_b) -- ordered, since links are directional
#     (same physics either way for symmetric terminals, but keeps BFS logic clean).
#     Cache value: rate in bps (0.0 if solar-excluded or occulted by Mars).
#     Mars occultation is checked per hop, so a hub hidden from Earth can still
#     reach a Lagrange relay it can see.
#
#     Failure modes considered and ruled out:
#     - Cache is built from fixed node positions, not node availability.
#       The BFS checks availability before reading the cache -- failed/occulted
#       nodes are simply never queried. The cache stores physics only.
#     - GEO_A and GEO_B are co-located, so their cached rates are identical.
#       This is correct -- they are independently failable but physically the same.
#     - Hub heliocentric positions include the ~20,000 km Mars offset. This is
#       correctly reflected in the cache since hub_pos uses actual heliocentric km.
#     """
#     cache = {}
#     all_nodes = list(node_pos.keys())
#     for a in all_nodes:
#         for b in all_nodes:
#             if a == b:
#                 continue
#             # Skip co-located pairs (GEO_A/GEO_B share the same position).
#             # Distance would be zero causing log10 domain error in FSPL.
#             # BFS never routes between two GEO nodes so these entries are unused.
#             if a in GEO_NODES and b in GEO_NODES:
#                 continue
#             if a in HUB_NODES and b in HUB_NODES:
#                 continue
#             terminal = TERMINAL_GEO if b in GEO_NODES else TERMINAL_SPACE
#             cache[(a, b)] = hop_rate_bps(
#                 node_pos[a], node_pos[b], terminal, exclusion_deg, mars_km, mars_R_km
#             )
#     return cache
#
#
# def hub_occultation_mask(
#     hub_pos_mars: dict,
#     mars_km: np.ndarray,
#     earth_km: np.ndarray,
#     mars_R_km: float,
# ) -> dict:
#     """
#     Check which hubs have line-of-sight toward Earth (not occulted by Mars).
#     hub_pos_mars: {hub_name: position in Mars-centered frame (km)}
#     Returns {hub_name: bool} -- True if hub has LOS to Earth.
#     """
#     # Unit vector Mars -> Earth in heliocentric frame
#     u_earth = earth_km - mars_km
#     u_earth = u_earth / np.linalg.norm(u_earth)
#
#     hub_names = list(hub_pos_mars.keys())
#     r_km = np.array([hub_pos_mars[h] for h in hub_names], dtype=float)  # (N, 3)
#
#     # _los_mask_spherical: True where LOS exists (not occulted)
#     los = _los_mask_spherical(r_km, u_earth, mars_R_km, emin_deg=0.0)
#     return {h: bool(los[i]) for i, h in enumerate(hub_names)}
#
#
# def mc_settings_default() -> MonteCarloSettings:
#     """Default MC settings matching thesis pattern (200 samples, 10% failure)."""
#     from dataclasses import dataclass
#
#     # Build a minimal MonteCarloSettings without YAML
#     # All subsystem failure probs set to PROB_NODE_FAILURE since we only
#     # model node-level (spacecraft) failures here -- no subsystem breakdown.
#     return MonteCarloSettings(
#         enabled=True,
#         n_samples=N_MC_SAMPLES,
#         random_seed=MC_RANDOM_SEED,
#         prob_spacecraft_failure=PROB_NODE_FAILURE,
#         prob_prox_failure=0.0,
#         prob_isl_failure=0.0,
#         prob_dte_failure=0.0,
#         prob_pnt_failure=0.0,
#     )
