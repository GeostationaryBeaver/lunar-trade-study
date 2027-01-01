"""
network_performance.py -- lunar relay network throughput via prox + ISL

Goal
----
For each constellation in a YAML config, estimate:

  1. User-to-User relay throughput: Can surface users communicate with each other
     at the required data rate (e.g., 10 Mbps) via the satellite constellation?

  2. User-to-DTE-sat throughput: Can surface users reach a DTE-capable satellite
     that can see Earth at that moment, at the required data rate?

Both metrics use:
  - Proximity links (user  orbiter) from roi_coverage.py + PROXIMITY_PRESETS
  - ISL links (orbiter  orbiter) from isl_performance NPZ + CROSSLINK_PRESETS
  - Spacecraft configs to determine capabilities

Routing model (widest path)
---------------------------
At each timestep and for each source user:

  - Build a graph with:
      user  sats via proximity links
      sats  sats via ISL links, at most crosslink_terminals per satellite
         (held until one is lost; then chosen to connect the network
         first, favouring links that stay in view longest)

  - For user-to-user: find widest path to any sat visible to destination user
  - For user-to-DTE: find widest path to any DTE-capable satellite that can
    see Earth at that timestep

  - The throughput is the path's bottleneck (min edge capacity along path).
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
from dataclasses import dataclass
from datetime import datetime
from itertools import product
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Set, Tuple
import heapq

import numpy as np
import yaml

from constellation import Constellation, load_from_yaml_auto
from roi_coverage import CoverageConfig, simulate_visible_ephemerides_roi
from constants import MOON_RADIUS_KM
from dte_performance import DteSettings, earth_visibility_mask
from ephemeris import (
    GEOMETRY_VERSION,
    MOON_MU_KM3_S2,
    orbit_elements,
    orbit_type,
    satellite_ids,
)
from power import CROSSLINK_TERMINALS_DEFAULT
from presets import PROXIMITY_PRESETS, CROSSLINK_PRESETS, LinkParams
from requirements import load_requirements
from throughput import combine_link_params, estimate_data_rate
from isl_performance import export_isl_primitives


# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------


@dataclass
class ConstellationNetworkMetrics:
    """Network performance metrics for a constellation."""

    constellation_id: str
    users: int
    timesteps: int
    u2u_threshold_mbps: float
    u2d_threshold_mbps: float

    # User-to-User relay metrics (local lunar communications)
    user_to_user_mean_mbps: float
    user_to_user_p5_mbps: float
    user_to_user_p50_mbps: float
    user_to_user_p95_mbps: float
    user_to_user_pct_ge_threshold: float

    # User-to-DTE-sat metrics (trunk access)
    user_to_dte_mean_mbps: float
    user_to_dte_p5_mbps: float
    user_to_dte_p50_mbps: float
    user_to_dte_p95_mbps: float
    user_to_dte_pct_ge_threshold: float

    # Raw samples (Mbps) for MC aggregation - optional
    user_to_user_samples_mbps: Optional[np.ndarray] = None
    user_to_dte_samples_mbps: Optional[np.ndarray] = None


# ---------------------------------------------------------------------------
# Helpers: loading config + ISL NPZ
# ---------------------------------------------------------------------------


def _load_yaml(path: Path) -> Dict[str, Any]:
    with path.open("r") as f:
        return yaml.safe_load(f) or {}


def _isl_cache_key(sats_raw: List[Dict[str, Any]], cov_cfg: CoverageConfig) -> str:
    """
    Hash of everything the ISL geometry depends on.

    Payloads are left out on purpose, so a payload sweep reuses one file. The
    order of the satellites matters because the stored arrays are indexed by it.
    """
    content = {
        "version": GEOMETRY_VERSION,
        "body": [MOON_RADIUS_KM, MOON_MU_KM3_S2],
        "epoch": cov_cfg.epoch,
        "duration_lunar_days": float(cov_cfg.duration_lunar_days),
        "step_s": float(cov_cfg.step_s),
        "sats": [
            # Kepler states depend only on the elements. Other types give their own inputs.
            [name, orbit_elements(s) if orbit_type(s) == "kepler" else [orbit_type(s), s["state_inputs"]]]
            for name, s in zip(satellite_ids(sats_raw), sats_raw)
        ],
    }
    return hashlib.sha256(json.dumps(content).encode("utf-8")).hexdigest()


def _isl_npz_path_for(cache_key: str) -> Path:
    """Cache file for one ISL geometry."""
    return Path("results/isl_runs") / f"isl_primitives__{cache_key[:20]}.npz"


def _load_isl_npz(
    npz_path: Path, cache_key: str
) -> Optional[Tuple[np.ndarray, np.ndarray, Dict[str, Any]]]:
    """Read a cached NPZ, or return None if it is missing, unreadable or for other inputs."""
    if not npz_path.is_file():
        return None
    try:
        with np.load(npz_path) as z:
            meta = json.loads(z["meta_json"].item())
            feasible = z["feasible"]  # (T,S,S) bool
            range_km = z["range_km"]  # (T,S,S) float32
        shape = (meta["shape"]["T"], meta["shape"]["S"], meta["shape"]["S"])
        if (
            meta["cache_key"] == cache_key
            and feasible.shape == shape
            and range_km.shape == shape
        ):
            return feasible, range_km, meta
        reason = "it was made from different inputs"
    except Exception as e:  # a damaged file can fail in zipfile, zlib, numpy or json
        reason = f"it could not be read ({type(e).__name__})"
    print(f"[network] Ignoring ISL cache {npz_path}: {reason}. Regenerating...")
    return None


def _ensure_isl_npz(
    sats_raw: List[Dict[str, Any]],
    cov_cfg: CoverageConfig,
) -> Tuple[np.ndarray, np.ndarray, Dict[str, Any]]:
    """Load or generate the ISL primitives for these satellites and this time grid."""
    cache_key = _isl_cache_key(sats_raw, cov_cfg)
    npz_path = _isl_npz_path_for(cache_key)

    cached = _load_isl_npz(npz_path, cache_key)
    if cached is not None:
        return cached

    print(f"[network] Generating ISL primitives at {npz_path}")
    arrays, meta = export_isl_primitives(
        sat_dicts=sats_raw,
        cfg=cov_cfg,
        out_npz_path=str(npz_path),
        extra_meta={"cache_key": cache_key},
    )
    # Use the arrays in memory: another process may already have removed the file
    return arrays["feasible"], arrays["range_km"], meta


# ---------------------------------------------------------------------------
# Helpers: spacecraft  link presets
# ---------------------------------------------------------------------------


def _build_spacecraft_mode_maps(
    raw_cfg: Dict[str, Any],
) -> Tuple[Dict[str, str], Dict[str, str], Dict[str, str]]:
    """Build spacecraft_id  comms mode maps from YAML."""
    spacecraft_list = raw_cfg.get("spacecraft") or []
    prox_map: Dict[str, str] = {}
    cross_map: Dict[str, str] = {}
    dte_map: Dict[str, str] = {}

    for sc in spacecraft_list:
        sc_id = sc.get("id")
        if not sc_id:
            continue

        prox_map[str(sc_id)] = str(sc.get("proximity_comms", "none") or "none")
        cross_map[str(sc_id)] = str(sc.get("crosslink_comms", "none") or "none")
        dte_map[str(sc_id)] = str(sc.get("dte_comms", "none") or "none")

    return prox_map, cross_map, dte_map


def _shell_to_spacecraft_id(constel: Constellation) -> Dict[str, str]:
    """Map shell_name  spacecraft_id."""
    mapping: Dict[str, str] = {}
    shells = getattr(constel, "shells", []) or []
    for sh in shells:
        shell_name = str(getattr(sh, "name", ""))
        sc_id = getattr(sh, "spacecraft_id", None)
        if shell_name and sc_id:
            mapping[shell_name] = str(sc_id)
    return mapping


def _per_sat_modes(
    constel: Constellation,
    raw_cfg: Dict[str, Any],
) -> Tuple[Dict[str, str], Dict[str, str], Dict[str, bool]]:
    """For each satellite, determine prox mode, crosslink mode, and DTE capability.

    Checks satellite_overrides first (from MC failures), then falls back to
    spacecraft template values.
    """
    prox_sc, cross_sc, dte_sc = _build_spacecraft_mode_maps(raw_cfg)
    shell_to_sc = _shell_to_spacecraft_id(constel)

    # Per-satellite overrides from Monte Carlo failures
    sat_overrides = raw_cfg.get("satellite_overrides", {})

    prox_sat: Dict[str, str] = {}
    cross_sat: Dict[str, str] = {}
    dte_sat: Dict[str, bool] = {}

    sat_dicts = constel.to_satellite_dicts()
    for s in sat_dicts:
        sat_id = str(s.get("name", s.get("sat_id", "")))
        shell_name = str(s.get("shell_name", ""))

        sc_id = shell_to_sc.get(shell_name) or s.get("spacecraft_id")
        if sc_id:
            sc_id = str(sc_id)

        # Get base values from spacecraft template
        if not sc_id:
            base_prox = "none"
            base_cross = "none"
            base_dte = "none"
        else:
            base_prox = prox_sc.get(sc_id, "none") or "none"
            base_cross = cross_sc.get(sc_id, "none") or "none"
            base_dte = dte_sc.get(sc_id, "none") or "none"

        # Apply per-satellite overrides if present
        override = sat_overrides.get(sat_id, {})
        prox_sat[sat_id] = override.get("proximity_comms", base_prox)
        cross_sat[sat_id] = override.get("crosslink_comms", base_cross)
        dte_mode = override.get("dte_comms", base_dte)
        dte_sat[sat_id] = (dte_mode is not None) and (dte_mode != "none")

    return prox_sat, cross_sat, dte_sat


def _link_params_for_sat(
    mode_by_sat: Dict[str, str],
    presets: Dict[str, LinkParams],
) -> Dict[str, LinkParams]:
    """Map sat_id  LinkParams. Omit sats with mode='none'."""
    out: Dict[str, LinkParams] = {}
    for sat_id, mode in mode_by_sat.items():
        if not mode or mode == "none":
            continue
        lp = presets.get(mode)
        if lp is None:
            raise KeyError(f"Unknown comms preset {mode!r} for satellite {sat_id!r}.")
        out[sat_id] = lp
    return out


# ---------------------------------------------------------------------------
# ISL graph
# ---------------------------------------------------------------------------


def _isl_terminals_by_sat(
    constel: Constellation, raw_cfg: Dict[str, Any]
) -> Dict[str, int]:
    """Number of crosslink terminals on each satellite.

    A missing crosslink_terminals means CROSSLINK_TERMINALS_DEFAULT, as in power.py.
    The count is only read for spacecraft that have an ISL payload; the others get 0.
    """
    by_spacecraft = {
        str(sc["id"]): int(sc.get("crosslink_terminals", CROSSLINK_TERMINALS_DEFAULT))
        for sc in raw_cfg.get("spacecraft") or []
        if sc.get("id") and (sc.get("crosslink_comms") or "none") != "none"
    }
    shell_to_sc = _shell_to_spacecraft_id(constel)
    terminals: Dict[str, int] = {}
    for s in constel.to_satellite_dicts():
        sc_id = shell_to_sc.get(str(s.get("shell_name", ""))) or s.get("spacecraft_id")
        terminals[str(s.get("name", ""))] = by_spacecraft.get(str(sc_id), 0)
    return terminals


@dataclass(frozen=True)
class IslLink:
    """A candidate two-way ISL between satellites i < j at one timestep."""

    i: int
    j: int
    cap_ij_bps: float
    cap_ji_bps: float
    range_km: float


def _candidate_isl_links(
    feasible_t: np.ndarray,
    range_km_t: np.ndarray,
    pair_params: Dict[Tuple[int, int], Tuple[LinkParams, LinkParams]],
    isl_losses_db: float,
) -> List[IslLink]:
    """Links with line of sight and non-zero capacity in both directions.

    pair_params maps (i, j) with i < j to the link parameters for i->j and j->i.
    Pairs without a working, compatible terminal at both ends are left out of it.
    """
    links: List[IslLink] = []
    for (i, j), (p_ij, p_ji) in pair_params.items():
        d_km = float(range_km_t[i, j])
        if not feasible_t[i, j] or d_km <= 0.0:
            continue
        cap_ij, cap_ji = (
            float(estimate_data_rate(d_km * 1e3, p, isl_losses_db)["data_rate_bps"])
            for p in (p_ij, p_ji)
        )
        if min(cap_ij, cap_ji) > 0.0:
            links.append(IslLink(i, j, cap_ij, cap_ji, d_km))
    return links


def _link_priority(link: IslLink) -> Tuple[float, float, int, int]:
    """Sort key: fastest slower direction first, then shorter range, then indices."""
    return (-min(link.cap_ij_bps, link.cap_ji_bps), link.range_km, link.i, link.j)


def _free_terminals(links: List[IslLink], terminals: List[int]) -> List[int]:
    """Terminals left on each satellite once these links are formed."""
    free = list(terminals)
    for link in links:
        free[link.i] -= 1
        free[link.j] -= 1
    return free


def _components(links: List[IslLink], n: int) -> List[int]:
    """Label each of n satellites with the connected component it belongs to."""
    label = list(range(n))
    for link in links:
        old, new = label[link.i], label[link.j]
        if old != new:
            label = [new if x == old else x for x in label]
    return label


def _fill_free_terminals(
    chosen: List[IslLink],
    ordered: List[IslLink],
    terminals: List[int],
    only_joining: bool,
) -> List[IslLink]:
    """Add links in the given order wherever both ends have a free terminal.

    With only_joining, a link is added only if it joins two separate components.
    """
    chosen = list(chosen)
    taken = set(chosen)
    free = _free_terminals(chosen, terminals)
    label = _components(chosen, len(terminals))
    for link in ordered:
        if link in taken or free[link.i] <= 0 or free[link.j] <= 0:
            continue
        a, b = label[link.i], label[link.j]
        if only_joining and a == b:
            continue
        chosen.append(link)
        free[link.i] -= 1
        free[link.j] -= 1
        if a != b:
            label = [b if x == a else x for x in label]
    return chosen


def _join_by_swap(
    forest: List[IslLink], ordered: List[IslLink], terminals: List[int]
) -> Optional[List[IslLink]]:
    """
    Reduce the number of components of a stuck forest by one swap, if one works.

    Tries each link between two components. An end with no free terminal first gives
    up one of its links; the pieces are then rejoined with whatever terminals are
    free. Returns the first improved forest, or None if no single swap helps.
    """
    rank = {link: k for k, link in enumerate(ordered)}
    label = _components(forest, len(terminals))
    free = _free_terminals(forest, terminals)
    for bridge in ordered:
        if label[bridge.i] == label[bridge.j]:
            continue
        options = [
            [None] if free[end] > 0 else [k for k in forest if end in (k.i, k.j)]
            for end in (bridge.i, bridge.j)
        ]
        drops = [{k for k in pair if k is not None} for pair in product(*options)]
        # Give up the lowest-priority links first.
        drops.sort(key=lambda d: sorted(-rank[k] for k in d))
        for drop in drops:
            trial = [k for k in forest if k not in drop] + [bridge]
            trial = _fill_free_terminals(trial, ordered, terminals, only_joining=True)
            # A forest with one more link has one component fewer.
            if len(trial) > len(forest):
                return trial
    return None


def _steps_visible(feasible: np.ndarray) -> np.ndarray:
    """
    How many steps each pair stays in view from each step on, counting that one.

    feasible is (T, S, S); so is the result. 0 means not in view now.
    """
    left = np.zeros(feasible.shape, dtype=np.uint16)
    run = np.zeros(feasible.shape[1:], dtype=np.uint16)
    for t in range(len(feasible) - 1, -1, -1):
        run = np.where(feasible[t], np.minimum(run, 65534) + 1, 0).astype(np.uint16)
        left[t] = run
    return left


def _update_isl_links(
    links: List[IslLink],
    terminals: List[int],
    held: Set[Tuple[int, int]],
    steps_left: np.ndarray,
) -> List[IslLink]:
    """
    The links to use at this step: keep until break, longest-lasting first.

    Satellites hold the links they have. New ones are chosen only when a held link is lost,
    or when the satellites that have terminals are not all connected. Held links then come
    first, followed by those that will stay in view longest. A held link that still works is
    given up only if that leaves fewer separate groups of satellites: connecting the network
    matters more than avoiding a switch.

    This stands in for an operator who plans passes ahead and avoids repointing. It was picked
    over two similar rules because it changes links least and needs no regular orbital planes;
    see "Choosing ISLs" in for_agents/DECISIONS.md. Repointing itself is still free here.

    Args:
        links: usable links at this step
        terminals: working terminals per satellite. Must be 0 for a satellite whose ISL has
            failed, or the network never counts as connected and links are chosen every step.
        held: (i, j) of the links used at the previous step; empty at the start
        steps_left: this step's row of _steps_visible
    """
    if held:
        kept = [k for k in links if (k.i, k.j) in held]
        label = _components(kept, len(terminals))
        if len(kept) == len(held) and len({label[i] for i, n in enumerate(terminals) if n > 0}) == 1:
            return kept

    def priority(k: IslLink) -> tuple:
        return ((k.i, k.j) not in held, -int(steps_left[k.i, k.j]), _link_priority(k))

    return _select_isl_links(links, terminals, priority)


def _select_isl_links(
    links: List[IslLink],
    terminals: List[int],
    priority: Callable[[IslLink], tuple] = _link_priority,
) -> List[IslLink]:
    """
    Choose which links to form when each satellite has few terminals.

    A link uses one terminal at each end. Links are considered in order of `priority`, lowest
    first, which is fastest first unless given:

      1. Connect: accept a link only if it joins two separate groups of satellites.
         If groups remain that some link could still join, try swapping links.
      2. Strengthen: give the remaining free terminals to the first unused links.

    A swap is accepted when it lowers the number of groups, not only when it adds a
    satellite to a group. It can therefore separate satellites that were joined. With
    terminals [4, 1, 1, 2] and links 1-2 (10 Gbps), 2-3 (5) and 0-1 (1), step 1 first
    joins 1-2; the swap drops that link for 2-3 and 0-1. Three groups become two, but
    1 and 2 can no longer reach each other.

    Taking links in order without step 1 could leave clusters cut off from each other.

    This is a heuristic. Finding a spanning tree with limited links per satellite is
    NP-hard in general, so a connected result is not guaranteed even where one exists.
    """
    ordered = sorted(
        (k for k in links if terminals[k.i] > 0 and terminals[k.j] > 0),
        key=priority,
    )
    forest = _fill_free_terminals([], ordered, terminals, only_joining=True)
    while (better := _join_by_swap(forest, ordered, terminals)) is not None:
        forest = better
    return _fill_free_terminals(forest, ordered, terminals, only_joining=False)


# ---------------------------------------------------------------------------
# Widest-path routing
# ---------------------------------------------------------------------------


def _widest_path_to_sinks(
    user_to_sat_caps: Dict[int, float],
    isl_caps_by_sat: Dict[int, List[Tuple[int, float]]],
    is_sink: np.ndarray,
    S: int,
) -> float:
    """
    Compute widest path (max-min capacity) from user to any sink satellite.

    Args:
        user_to_sat_caps: {sat_index: capacity_bps} for user  sat edges
        isl_caps_by_sat: {i: [(j, capacity_bps), ...]} for sat  sat edges
        is_sink: bool array (S,) marking sink satellites
        S: Total number of satellites

    Returns:
        Best bottleneck capacity in bps, or 0.0 if no sink reachable
    """
    if not np.any(is_sink):
        return 0.0

    # Best capacity discovered so far to each satellite
    best = np.zeros(S, dtype=float)

    # Max-heap of (-capacity, sat_index)
    heap: List[Tuple[float, int]] = []

    # Initialize with user  sat edges
    for idx, cap in user_to_sat_caps.items():
        if cap > 0.0 and 0 <= idx < S:
            best[idx] = cap
            heapq.heappush(heap, (-cap, idx))

    best_to_sink = 0.0

    while heap:
        neg_cap, i = heapq.heappop(heap)
        cap_i = -neg_cap

        # Early termination: can't improve on best_to_sink
        if cap_i <= best_to_sink:
            break

        # Check if this is a sink
        if is_sink[i] and cap_i > best_to_sink:
            best_to_sink = cap_i

        # Propagate to ISL neighbors
        for j, edge_cap in isl_caps_by_sat.get(i, []):
            if edge_cap <= 0.0:
                continue
            new_cap = min(cap_i, edge_cap)
            if new_cap > best[j]:
                best[j] = new_cap
                heapq.heappush(heap, (-new_cap, j))

    return best_to_sink


def _widest_path_to_user(
    src_to_sat_caps: Dict[int, float],
    isl_caps_by_sat: Dict[int, List[Tuple[int, float]]],
    sat_to_dst_caps: Dict[int, float],
    S: int,
) -> float:
    """
    Compute widest path from source user to destination user via satellites.

    The path is: src_user  sat_i  (ISL hops)  sat_j  dst_user

    The bottleneck is min(srcsat_i, ISL hops, sat_jdst).

    Args:
        src_to_sat_caps: {sat_index: capacity_bps} for source user  sat edges
        isl_caps_by_sat: {i: [(j, capacity_bps), ...]} for sat  sat edges
        sat_to_dst_caps: {sat_index: capacity_bps} for sat  dest user edges
        S: Total number of satellites

    Returns:
        Best bottleneck capacity in bps, or 0.0 if no path exists
    """
    if not src_to_sat_caps or not sat_to_dst_caps:
        return 0.0

    # Best capacity discovered so far to each satellite
    best = np.zeros(S, dtype=float)

    # Max-heap of (-capacity, sat_index)
    heap: List[Tuple[float, int]] = []

    # Initialize with source user  sat edges
    for idx, cap in src_to_sat_caps.items():
        if cap > 0.0 and 0 <= idx < S:
            best[idx] = cap
            heapq.heappush(heap, (-cap, idx))

    best_to_dst = 0.0

    while heap:
        neg_cap, i = heapq.heappop(heap)
        cap_i = -neg_cap

        # Early termination: can't improve on best_to_dst
        if cap_i <= best_to_dst:
            break

        # Check if this sat can reach destination user
        dst_cap = sat_to_dst_caps.get(i, 0.0)
        if dst_cap > 0.0:
            # Bottleneck includes the final hop to destination
            path_cap = min(cap_i, dst_cap)
            if path_cap > best_to_dst:
                best_to_dst = path_cap

        # Propagate to ISL neighbors
        for j, edge_cap in isl_caps_by_sat.get(i, []):
            if edge_cap <= 0.0:
                continue
            new_cap = min(cap_i, edge_cap)
            if new_cap > best[j]:
                best[j] = new_cap
                heapq.heappush(heap, (-new_cap, j))

    return best_to_dst


# ---------------------------------------------------------------------------
# Core computation
# ---------------------------------------------------------------------------


def run_network_throughput_for_constellation(
    cfg_path: Path,
    constel: Constellation,
    raw_cfg: Dict[str, Any],
    cov_cfg: CoverageConfig,
    u2u_threshold_mbps: float,
    u2d_threshold_mbps: float,
    dte_emin_deg: float,
    prox_losses_db: float = 0.0,
    isl_losses_db: float = 0.0,
) -> ConstellationNetworkMetrics:
    """
    Compute network throughput metrics for one constellation.

    Args:
        cfg_path: Path to YAML config file
        constel: Constellation object
        raw_cfg: Raw YAML config dict
        cov_cfg: Coverage configuration
        u2u_threshold_mbps: User-to-user limit, for the share of samples that meet it
        u2d_threshold_mbps: The same for user-to-DTE
        dte_emin_deg: How far above the Moon's limb Earth must be for a satellite to
            count as an Earth relay (dte_settings.emin_deg)
        prox_losses_db: Additional proximity link losses
        isl_losses_db: Additional ISL losses

    Returns:
        ConstellationNetworkMetrics with both useruser and userDTE metrics
    """
    constel_id = getattr(constel, "identifier", "constellation")

    # --- Step 1: Coverage (ROI  sat visibility) ---
    sats_raw = constel.to_satellite_dicts()
    vis, _times, meta_cov = simulate_visible_ephemerides_roi(
        sats_raw,
        cov_cfg,
        n_workers="auto",
        store_vectors=False,
        return_times=False,
    )
    user_points = meta_cov.get("user_points", [])
    U = len(user_points)
    if U == 0:
        raise RuntimeError("coverage meta missing or empty 'user_points'.")

    if not vis or not vis[0]:
        raise RuntimeError("visibility results from coverage are empty.")
    T = len(vis[0])

    # --- Step 2: ISL primitives ---
    feasible, range_km, meta_isl = _ensure_isl_npz(sats_raw, cov_cfg)

    T_isl = feasible.shape[0]
    if T_isl != T:
        raise RuntimeError(
            f"Coverage timesteps (T={T}) and ISL timesteps (T={T_isl}) do not match."
        )

    sat_ids_isl: List[str] = meta_isl.get("sat_ids", [])
    if not sat_ids_isl:
        raise RuntimeError("ISL meta missing 'sat_ids'.")
    S = len(sat_ids_isl)

    isl_index_by_sat_id: Dict[str, int] = {
        str(sid): i for i, sid in enumerate(sat_ids_isl)
    }

    # --- Step 3: Per-sat comms modes + LinkParams ---
    prox_mode_by_sat, cross_mode_by_sat, is_dte_by_sat = _per_sat_modes(
        constel, raw_cfg
    )
    prox_params_by_sat = _link_params_for_sat(prox_mode_by_sat, PROXIMITY_PRESETS)
    cross_params_by_sat = _link_params_for_sat(cross_mode_by_sat, CROSSLINK_PRESETS)

    # Working ISL terminals per satellite, and the link parameters of every usable pair
    terminals_by_sat = _isl_terminals_by_sat(constel, raw_cfg)
    isl_params = [cross_params_by_sat.get(str(sid)) for sid in sat_ids_isl]
    isl_terminals = [
        terminals_by_sat.get(str(sid), 0) if p is not None else 0
        for sid, p in zip(sat_ids_isl, isl_params)
    ]
    isl_pair_params: Dict[Tuple[int, int], Tuple[LinkParams, LinkParams]] = {}
    for i in range(S):
        for j in range(i + 1, S):
            if isl_params[i] is None or isl_params[j] is None:
                continue
            p_ij = combine_link_params(tx=isl_params[i], rx=isl_params[j])
            p_ji = combine_link_params(tx=isl_params[j], rx=isl_params[i])
            if p_ij is not None and p_ji is not None:
                isl_pair_params[(i, j)] = (p_ij, p_ji)

    # DTE hardware mask
    is_dte_sat_idx = np.zeros(S, dtype=bool)
    for sat_id, is_dte in is_dte_by_sat.items():
        if is_dte:
            idx = isl_index_by_sat_id.get(str(sat_id))
            if idx is not None and 0 <= idx < S:
                is_dte_sat_idx[idx] = True

    if not np.any(is_dte_sat_idx):
        print(f"[network] WARNING: {constel_id!r} has no DTE-capable satellites.")

    # Earth relays at each timestep: working DTE hardware and Earth in view. The
    # visibility columns follow sats_raw, so match satellites by name.
    earth_visible = earth_visibility_mask(sats_raw, cov_cfg, dte_emin_deg)
    if earth_visible.shape != (T, len(sats_raw)):
        raise RuntimeError(
            f"Earth visibility has shape {earth_visible.shape}, expected {(T, len(sats_raw))}."
        )
    column = {sid: k for k, sid in enumerate(satellite_ids(sats_raw))}
    is_sink = is_dte_sat_idx & earth_visible[:, [column[str(s)] for s in sat_ids_isl]]

    # --- Step 4: Compute throughput samples ---
    user_to_user_samples: List[float] = []
    user_to_dte_samples: List[float] = []
    steps_left = _steps_visible(feasible)
    held: Set[Tuple[int, int]] = set()  # ISLs in use, carried from step to step

    for t_idx in range(T):
        # Build ISL adjacency for this timestep
        isl_caps_by_sat: Dict[int, List[Tuple[int, float]]] = {}
        candidates = _candidate_isl_links(
            feasible[t_idx], range_km[t_idx], isl_pair_params, isl_losses_db
        )
        active = _update_isl_links(candidates, isl_terminals, held, steps_left[t_idx])
        held = {(link.i, link.j) for link in active}
        for link in active:
            isl_caps_by_sat.setdefault(link.i, []).append((link.j, link.cap_ij_bps))
            isl_caps_by_sat.setdefault(link.j, []).append((link.i, link.cap_ji_bps))

        # Build per-user proximity capacities and compute routing
        # Cache usersat capacities for destination lookup
        user_sat_caps_cache: List[Dict[int, float]] = []

        for u in range(U):
            # Build user  sat capacities
            user_to_sat_caps: Dict[int, float] = {}
            vis_list = vis[u][t_idx]

            for entry in vis_list:
                sat_id = str(entry.get("sat_id"))
                rho_km = float(entry.get("rho_km", 0.0))

                if rho_km <= 0.0:
                    continue

                lp_prox = prox_params_by_sat.get(sat_id)
                if lp_prox is None:
                    continue

                isl_idx = isl_index_by_sat_id.get(sat_id)
                if isl_idx is None:
                    continue

                res = estimate_data_rate(
                    distance_m=rho_km * 1e3,
                    p=lp_prox,
                    additional_losses_db=prox_losses_db,
                )
                cap_bps = float(res.get("data_rate_bps", 0.0))
                if cap_bps > 0.0:
                    user_to_sat_caps[isl_idx] = max(
                        user_to_sat_caps.get(isl_idx, 0.0), cap_bps
                    )

            user_sat_caps_cache.append(user_to_sat_caps)

            # User  DTE-sat routing
            cap_to_dte = _widest_path_to_sinks(
                user_to_sat_caps=user_to_sat_caps,
                isl_caps_by_sat=isl_caps_by_sat,
                is_sink=is_sink[t_idx],
                S=S,
            )
            user_to_dte_samples.append(cap_to_dte)

        # User  User routing (for each source-destination pair)
        for src_u in range(U):
            for dst_u in range(U):
                if src_u == dst_u:
                    continue

                # Use the new routing function that accounts for destination link capacity
                cap_to_user = _widest_path_to_user(
                    src_to_sat_caps=user_sat_caps_cache[src_u],
                    isl_caps_by_sat=isl_caps_by_sat,
                    sat_to_dst_caps=user_sat_caps_cache[dst_u],
                    S=S,
                )
                user_to_user_samples.append(cap_to_user)

    # --- Step 5: Aggregate metrics ---
    def _compute_stats(
        samples: List[float], threshold_mbps: float
    ) -> Tuple[float, float, float, float, float]:
        if not samples:
            return 0.0, 0.0, 0.0, 0.0, 0.0
        arr = np.asarray(samples, dtype=float) / 1e6  # Convert to Mbps
        mean = float(np.mean(arr))
        p5 = float(np.percentile(arr, 5.0))
        p50 = float(np.percentile(arr, 50.0))
        p95 = float(np.percentile(arr, 95.0))
        pct_ge = 100.0 * float(np.count_nonzero(arr >= threshold_mbps)) / len(arr)
        return mean, p5, p50, p95, pct_ge

    u2u_mean, u2u_p5, u2u_p50, u2u_p95, u2u_pct = _compute_stats(
        user_to_user_samples, u2u_threshold_mbps
    )
    u2d_mean, u2d_p5, u2d_p50, u2d_p95, u2d_pct = _compute_stats(
        user_to_dte_samples, u2d_threshold_mbps
    )

    # Print summary
    print(f"\n=== Network throughput for {constel_id} ===")
    print(f"Users: {U}   Timesteps: {T}   Thresholds: {u2u_threshold_mbps:.1f} Mbps user-to-user, {u2d_threshold_mbps:.1f} Mbps user-to-DTE")
    print(f"\nUser-to-User relay:")
    print(
        f"  mean={u2u_mean:7.2f}  p5={u2u_p5:7.2f}  p50={u2u_p50:7.2f}  p95={u2u_p95:7.2f}  %>=thr={u2u_pct:6.2f}%"
    )
    print(f"\nUser-to-DTE-sat:")
    print(
        f"  mean={u2d_mean:7.2f}  p5={u2d_p5:7.2f}  p50={u2d_p50:7.2f}  p95={u2d_p95:7.2f}  %>=thr={u2d_pct:6.2f}%"
    )

    return ConstellationNetworkMetrics(
        constellation_id=constel_id,
        users=U,
        timesteps=T,
        u2u_threshold_mbps=u2u_threshold_mbps,
        u2d_threshold_mbps=u2d_threshold_mbps,
        user_to_user_mean_mbps=u2u_mean,
        user_to_user_p5_mbps=u2u_p5,
        user_to_user_p50_mbps=u2u_p50,
        user_to_user_p95_mbps=u2u_p95,
        user_to_user_pct_ge_threshold=u2u_pct,
        user_to_dte_mean_mbps=u2d_mean,
        user_to_dte_p5_mbps=u2d_p5,
        user_to_dte_p50_mbps=u2d_p50,
        user_to_dte_p95_mbps=u2d_p95,
        user_to_dte_pct_ge_threshold=u2d_pct,
        user_to_user_samples_mbps=np.asarray(user_to_user_samples, dtype=float) / 1e6,
        user_to_dte_samples_mbps=np.asarray(user_to_dte_samples, dtype=float) / 1e6,
    )


# ---------------------------------------------------------------------------
# CSV writer
# ---------------------------------------------------------------------------


def _write_csv(path: Path, rows: List[ConstellationNetworkMetrics]) -> None:
    if not rows:
        return

    path.parent.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    final = path.parent / f"{path.stem}_{timestamp}{path.suffix}"

    fieldnames = [
        "constellation_id",
        "users",
        "timesteps",
        "threshold_mbps",  # user-to-user; the name is older than the separate limits
        "u2d_threshold_mbps",
        "user_to_user_mean_mbps",
        "user_to_user_p5_mbps",
        "user_to_user_p50_mbps",
        "user_to_user_p95_mbps",
        "user_to_user_pct_ge_threshold",
        "user_to_dte_mean_mbps",
        "user_to_dte_p5_mbps",
        "user_to_dte_p50_mbps",
        "user_to_dte_p95_mbps",
        "user_to_dte_pct_ge_threshold",
    ]

    with final.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        for r in rows:
            w.writerow(
                {
                    "constellation_id": r.constellation_id,
                    "users": r.users,
                    "timesteps": r.timesteps,
                    "threshold_mbps": r.u2u_threshold_mbps,
                    "u2d_threshold_mbps": r.u2d_threshold_mbps,
                    "user_to_user_mean_mbps": r.user_to_user_mean_mbps,
                    "user_to_user_p5_mbps": r.user_to_user_p5_mbps,
                    "user_to_user_p50_mbps": r.user_to_user_p50_mbps,
                    "user_to_user_p95_mbps": r.user_to_user_p95_mbps,
                    "user_to_user_pct_ge_threshold": r.user_to_user_pct_ge_threshold,
                    "user_to_dte_mean_mbps": r.user_to_dte_mean_mbps,
                    "user_to_dte_p5_mbps": r.user_to_dte_p5_mbps,
                    "user_to_dte_p50_mbps": r.user_to_dte_p50_mbps,
                    "user_to_dte_p95_mbps": r.user_to_dte_p95_mbps,
                    "user_to_dte_pct_ge_threshold": r.user_to_dte_pct_ge_threshold,
                }
            )
    print(f"[network] Wrote metrics CSV: {final}")


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def _parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="Compute user-to-user and user-to-DTE network throughput."
    )
    p.add_argument("config_file", type=str, help="Path to YAML constellation config")
    p.add_argument("--save-csv", action="store_true", help="Write metrics CSV")
    return p.parse_args()


def main() -> None:
    args = _parse_args()
    cfg_path = Path(args.config_file)
    if not cfg_path.is_file():
        raise FileNotFoundError(f"Config file not found: {cfg_path}")

    raw_cfg = _load_yaml(cfg_path)

    # Get settings from YAML
    sim_settings = raw_cfg.get("sim_settings", {})

    cov_cfg = CoverageConfig.from_yaml(str(cfg_path))

    # Load constellation(s)
    obj = load_from_yaml_auto(str(cfg_path))
    constellations = obj if isinstance(obj, list) else [obj]

    # Losses, read only after the load above has checked them
    prox_losses_list = sim_settings.get("prox_losses", []) or []
    isl_losses_list = sim_settings.get("isl_losses", []) or []
    prox_losses_db = sum(float(x) for x in prox_losses_list)
    isl_losses_db = sum(float(x) for x in isl_losses_list)
    dte_settings = DteSettings.from_yaml(cfg_path)
    requirements = load_requirements(raw_cfg)

    print(f"[network] Evaluating {len(constellations)} constellation(s)...")

    rows: List[ConstellationNetworkMetrics] = []

    for constel in constellations:
        metrics = run_network_throughput_for_constellation(
            cfg_path=cfg_path,
            constel=constel,
            raw_cfg=raw_cfg,
            cov_cfg=cov_cfg,
            u2u_threshold_mbps=requirements.limit_for("u2u_mbps"),
            u2d_threshold_mbps=requirements.limit_for("u2d_mbps"),
            dte_emin_deg=dte_settings.emin_deg,
            prox_losses_db=prox_losses_db,
            isl_losses_db=isl_losses_db,
        )
        rows.append(metrics)

    if args.save_csv:
        outdir = Path("results/network_runs")
        out_csv = outdir / "network_metrics.csv"
        _write_csv(out_csv, rows)


if __name__ == "__main__":
    main()
