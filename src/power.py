"""
Power sizing for each spacecraft template in a constellation config.

- Uses hardware presets from presets.py
- Uses *visibility-based* duty factors instead of ad-hoc simultaneity:
    * ISL: assumed always-on (hardcoded duty factor = 1.0)
    * Proximity links: on only when that satellite can see the ROI
    * DTE links: on only when that satellite can see Earth
- Supports:
    * Single-constellation configs (mode omitted or not "sweep")
    * Sweep configs (mode: sweep) with multiple constellations per YAML
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Any, List

import yaml

from presets import (
    PROXIMITY_PRESETS,
    CROSSLINK_PRESETS,
    DTE_PRESETS,
    PNT_PRESETS,
    LinkParams,
    BusSpec,
    BUS_SPECS,
    select_bus_class,
)

from roi_coverage import CoverageConfig, simulate_visible_ephemerides_roi
from constellation import load_from_yaml_auto
from dte_performance import compute_dte_visibility_fractions

# ---------------------------------------------------------------------------
# Global constants
# ---------------------------------------------------------------------------

# DC -> optical Tx efficiency (wall-plug). Example: 0.2 -> 20%.
dc_to_optical_efficiency = 0.2

# DC -> RF Tx efficiency (PA + other RF-chain losses). Example: 0.3 -> 30%.
dc_to_rf_efficiency = 0.3

# Hardcoded ISL duty factor: assume crosslinks are always active.
ISL_DUTY_FACTOR = 1.0

# Default number of crosslink terminals per spacecraft if YAML omits it.
# This is *not* silent: we emit an explicit message when we fall back to it.
CROSSLINK_TERMINALS_DEFAULT = 1


# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------


@dataclass
class SpacecraftPower:
    spacecraft_id: str
    bus: str
    prox_mode: str
    crosslink_mode: str
    dte_mode: str
    pnt_mode: str

    housekeeping_w: float
    pnt_w: float

    tx_prox_dc_w: float
    tx_crosslink_dc_w: float
    tx_dte_dc_w: float

    peak_power_w: float
    avg_power_w: float

    f_prox: float
    f_dte: float


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _efficiency_for_link(p: LinkParams) -> float:
    """Pick DC->Tx efficiency based on wavelength (RF vs optical)."""
    if p.wavelength_m < 1e-3:
        return dc_to_optical_efficiency
    return dc_to_rf_efficiency


def _dc_power_for_link(p: LinkParams, n_terminals: int) -> float:
    """
    DC power needed to feed a link family on one spacecraft.

    We assume:
      - Each terminal can illuminate `beams_per_terminal` independent beams.
      - All of those beams are operating when the link is "on".
    """
    if n_terminals <= 0:
        return 0.0

    eff = _efficiency_for_link(p)
    if eff <= 0.0:
        raise ValueError("DC->Tx efficiency must be > 0")

    beams_per_terminal = getattr(p, "beams_per_terminal", 1)
    beams = int(beams_per_terminal) * int(n_terminals)
    return float(p.tx_power_w) * beams / eff


def _get_bus_spec(bus: str) -> BusSpec:
    """Get the BusSpec for a given bus size label."""
    key = bus.lower()
    spec = BUS_SPECS.get(key)
    if spec is None:
        raise ValueError(
            f"Unknown bus size '{bus}'. Known options: {sorted(BUS_SPECS.keys())}"
        )
    return spec


def _payload_fraction_for_bus(bus: str) -> float:
    """Return payload power fraction (0-1) for the given bus size."""
    return _get_bus_spec(bus).payload_fraction


def _validate_payload_power(bus: str, payload_power_w: float, sc_id: str) -> None:
    """
    Emit a warning if payload power exceeds the bus class maximum.

    This is a soft validation - the model continues but alerts the user.
    """
    spec = _get_bus_spec(bus)
    if payload_power_w > spec.max_payload_power_w:
        print(
            f"[power] WARNING: Spacecraft {sc_id!r} payload power ({payload_power_w:.0f} W) "
            f"exceeds {bus} bus limit ({spec.max_payload_power_w:.0f} W). "
            f"Consider upgrading to a larger bus class."
        )


# ---------------------------------------------------------------------------
# Visibility helpers (per-constellation)
# ---------------------------------------------------------------------------


def compute_proximity_visibility_per_shell_for_constellation(
    constel, cov_cfg: CoverageConfig
) -> Dict[str, float]:
    """
    Return proximity duty factors per shell for a single constellation:
        {shell_name: f_prox}

    Definition (per-satellite, then shell-averaged):

      1) For each satellite, compute
           f_prox(sat) = fraction of timesteps where that satellite is
                         visible to at least one ROI user.

      2) For each shell, compute
           f_prox(shell) = mean of f_prox(sat) over all sats in that shell.
    """
    sat_dicts = constel.to_satellite_dicts()

    vis, _, _ = simulate_visible_ephemerides_roi(
        sat_dicts,
        cov_cfg,
        n_workers=0,
        store_vectors=False,
        return_times=False,
    )

    shells = getattr(constel, "shells", [])
    shell_names = [str(sh.name) for sh in shells]

    if not vis:
        return {sh: 0.0 for sh in shell_names}

    U = len(vis)
    T = len(vis[0])
    if T == 0:
        return {sh: 0.0 for sh in shell_names}

    # per-satellite visibility counts and shell mapping
    sat_visible_counts: Dict[str, int] = {}
    sat_shell: Dict[str, str] = {}

    for ti in range(T):
        visible_this_t: Dict[str, str] = {}
        for ui in range(U):
            # vis[ui][ti] is a list of dicts for visible sats at this time
            for entry in vis[ui][ti]:
                sat_id = str(entry["sat_id"])
                shell_name = str(entry["shell_name"])
                visible_this_t[sat_id] = shell_name
        for sat_id, shell_name in visible_this_t.items():
            sat_visible_counts[sat_id] = sat_visible_counts.get(sat_id, 0) + 1
            if sat_id in sat_shell and sat_shell[sat_id] != shell_name:
                raise ValueError(
                    f"Satellite {sat_id!r} appears in multiple shells: "
                    f"{sat_shell[sat_id]!r} and {shell_name!r}"
                )
            sat_shell[sat_id] = shell_name

    # per-satellite fractions
    f_sat: Dict[str, float] = {
        sat_id: sat_visible_counts.get(sat_id, 0) / float(T)
        for sat_id in sat_shell.keys()
    }

    # aggregate per shell: average f_sat over sats in that shell
    sums: Dict[str, float] = {sh: 0.0 for sh in shell_names}
    counts: Dict[str, int] = {sh: 0 for sh in shell_names}

    for sat_id, shell_name in sat_shell.items():
        if shell_name in sums:
            sums[shell_name] += f_sat[sat_id]
            counts[shell_name] += 1

    f_prox_shell: Dict[str, float] = {}
    for sh in shell_names:
        if counts[sh] > 0:
            f_prox_shell[sh] = sums[sh] / float(counts[sh])
        else:
            f_prox_shell[sh] = 0.0

    return f_prox_shell


def compute_dte_visibility_per_shell_for_constellation(
    constel, f_dte_by_sat: Dict[str, float]
) -> Dict[str, float]:
    """
    Return DTE duty factors per shell for a single constellation:
        {shell_name: f_dte}

    We assume compute_dte_visibility_fractions(config_path) has already been
    called for the whole config, returning {sat_name: f_sat}. Here we:
      - map sat_name -> shell_name via the constellation's satellites
      - average per shell.
    """
    sat_dicts = constel.to_satellite_dicts()

    # map sat "name" to shell_name
    name_to_shell: Dict[str, str] = {}
    for sat in sat_dicts:
        name = str(sat.get("name"))
        shell = sat.get("shell_name")
        if shell is None:
            raise KeyError("Satellite dict missing 'shell_name'.")
        name_to_shell[name] = str(shell)

    shells = getattr(constel, "shells", [])
    shell_names = [str(sh.name) for sh in shells]

    sums: Dict[str, float] = {sh: 0.0 for sh in shell_names}
    counts: Dict[str, int] = {sh: 0 for sh in shell_names}

    for sat_name, f_sat in f_dte_by_sat.items():
        shell = name_to_shell.get(sat_name)
        if shell is None:
            # This satellite belongs to some other constellation in the sweep
            continue
        sums[shell] += float(f_sat)
        counts[shell] += 1

    f_dte_shell: Dict[str, float] = {}
    for sh in shell_names:
        if counts[sh] > 0:
            f_dte_shell[sh] = sums[sh] / float(counts[sh])
        else:
            f_dte_shell[sh] = 0.0

    return f_dte_shell


# ---------------------------------------------------------------------------
# Core power calculation (per constellation)
# ---------------------------------------------------------------------------


def run_power_for_constellation(
    constel,
    config: Dict[str, Any],
    cfg_path: Path,
    cov_cfg: CoverageConfig,
    f_dte_by_sat: Dict[str, float],
) -> Dict[str, SpacecraftPower]:
    """
    Compute per-spacecraft power metrics for a single Constellation.

    Duty factors are shell-averaged for this constellation:
      - First compute f_prox(shell) and f_dte(shell) for each shell.
      - Then compute a spacecraft-level duty factor as a satellite-count-
        weighted mean over all shells in this constellation that use that
        spacecraft_id.
    """
    spacecraft_list = config.get("spacecraft")
    if not spacecraft_list:
        raise ValueError("Config is missing a non-empty 'spacecraft' section.")

    shells = getattr(constel, "shells", [])
    if not shells:
        raise ValueError("Constellation has no shells.")

    # Shell-level duty factors from geometry for THIS constellation
    f_prox_shell = compute_proximity_visibility_per_shell_for_constellation(
        constel, cov_cfg
    )
    f_dte_shell = compute_dte_visibility_per_shell_for_constellation(
        constel, f_dte_by_sat
    )

    # Map spacecraft_id -> satellite-count-weighted duty factors
    sum_f_prox_sc: Dict[str, float] = {}
    sum_f_dte_sc: Dict[str, float] = {}
    weight_sc: Dict[str, int] = {}

    for sh in shells:
        shell_name = str(sh.name)
        sc_id = getattr(sh, "spacecraft_id", None)
        planes = int(getattr(sh, "planes", 1))
        sats_per_plane = int(getattr(sh, "sats_per_plane", 1))

        if not shell_name:
            raise ValueError("Each shell must have a 'name'.")
        if not sc_id:
            raise ValueError(f"Shell {shell_name!r} is missing 'spacecraft_id'.")

        n_sats_shell = planes * sats_per_plane

        f_prox = f_prox_shell.get(shell_name, 0.0)
        f_dte = f_dte_shell.get(shell_name, 0.0)

        sum_f_prox_sc[sc_id] = sum_f_prox_sc.get(sc_id, 0.0) + f_prox * n_sats_shell
        sum_f_dte_sc[sc_id] = sum_f_dte_sc.get(sc_id, 0.0) + f_dte * n_sats_shell
        weight_sc[sc_id] = weight_sc.get(sc_id, 0) + n_sats_shell

    f_prox_sc: Dict[str, float] = {}
    f_dte_sc: Dict[str, float] = {}

    for sc_id, wt in weight_sc.items():
        if wt <= 0:
            raise ValueError(
                f"Spacecraft {sc_id!r} has zero satellites across all shells."
            )
        f_prox_sc[sc_id] = sum_f_prox_sc.get(sc_id, 0.0) / float(wt)
        f_dte_sc[sc_id] = sum_f_dte_sc.get(sc_id, 0.0) / float(wt)

    results: Dict[str, SpacecraftPower] = {}

    for sc in spacecraft_list:
        sc_id = sc.get("id")
        if not sc_id:
            raise ValueError("Each spacecraft entry must have an 'id'.")

        prox_mode = sc.get("proximity_comms", "none")
        cross_mode = sc.get("crosslink_comms", "none")
        dte_mode = sc.get("dte_comms", "none")
        pnt_mode = sc.get("pnt_payload", "none")

        # Per-spacecraft duty factors (shell-weighted)
        f_prox = f_prox_sc.get(sc_id, 0.0)
        f_dte = f_dte_sc.get(sc_id, 0.0)

        # Number of ISL terminals (if omitted, fall back explicitly + log)
        if cross_mode == "none":
            n_isl_terminals = 0
        else:
            if "crosslink_terminals" in sc:
                n_isl_terminals = int(sc["crosslink_terminals"])
            else:
                print(
                    f"[power] WARNING: spacecraft {sc_id!r} uses crosslink_comms={cross_mode!r} "
                    f"but no 'crosslink_terminals' specified in config. "
                    f"Falling back to CROSSLINK_TERMINALS_DEFAULT={CROSSLINK_TERMINALS_DEFAULT}."
                )
                n_isl_terminals = CROSSLINK_TERMINALS_DEFAULT

        # --- Calculate payload power components ---
        if pnt_mode == "none":
            pnt_w = 0.0
        else:
            try:
                pnt_w = float(PNT_PRESETS[pnt_mode].power_w)
            except KeyError as e:
                raise KeyError(
                    f"Unknown PNT payload preset {pnt_mode!r} for spacecraft {sc_id!r}"
                ) from e

        # Proximity Tx DC power (when active)
        if prox_mode == "none":
            tx_prox_dc = 0.0
        else:
            try:
                prox_params = PROXIMITY_PRESETS[prox_mode]
            except KeyError as e:
                raise KeyError(
                    f"Unknown proximity_comms preset {prox_mode!r} for spacecraft {sc_id!r}"
                ) from e
            tx_prox_dc = _dc_power_for_link(prox_params, n_terminals=1)

        # Crosslink Tx DC power (when active)
        if cross_mode == "none":
            tx_cross_dc = 0.0
        else:
            try:
                cross_params = CROSSLINK_PRESETS[cross_mode]
            except KeyError as e:
                raise KeyError(
                    f"Unknown crosslink_comms preset {cross_mode!r} for spacecraft {sc_id!r}"
                ) from e
            tx_cross_dc = _dc_power_for_link(cross_params, n_terminals=n_isl_terminals)

        # DTE Tx DC power (when active)
        if dte_mode == "none":
            tx_dte_dc = 0.0
        else:
            try:
                dte_params = DTE_PRESETS[dte_mode]
            except KeyError as e:
                raise KeyError(
                    f"Unknown dte_comms preset {dte_mode!r} for spacecraft {sc_id!r}"
                ) from e
            tx_dte_dc = _dc_power_for_link(dte_params, n_terminals=1)

        # --- Payload power (peak): sum of all payload components ---
        payload_power = pnt_w + tx_prox_dc + tx_cross_dc + tx_dte_dc

        # --- Bus selection: manual override or auto-select from payload power ---
        bus_manual = sc.get("bus")
        if bus_manual:
            bus = str(bus_manual).lower()
            if bus not in BUS_SPECS:
                raise ValueError(
                    f"Unknown bus size '{bus_manual}' for spacecraft {sc_id!r}. "
                    f"Known options: {sorted(BUS_SPECS.keys())}"
                )
        else:
            bus = select_bus_class(payload_power)
            print(
                f"[power] Auto-selected bus '{bus}' for spacecraft {sc_id!r} "
                f"(payload_power={payload_power:.0f} W)"
            )

        # Validate payload power against bus limits
        _validate_payload_power(bus, payload_power, sc_id)

        # --- Derive total and housekeeping power from payload fraction ---
        payload_fraction = _payload_fraction_for_bus(bus)
        peak_power = payload_power / payload_fraction
        housekeeping_w = peak_power - payload_power

        # Average power:
        # - housekeeping & PNT always on (for this low-fidelity model)
        # - ISL is always on with duty factor 1.0
        # - prox and DTE only on for their spacecraft-level duty factors.
        avg_power = (
            housekeeping_w
            + pnt_w
            + tx_cross_dc * ISL_DUTY_FACTOR
            + tx_prox_dc * f_prox
            + tx_dte_dc * f_dte
        )

        results[sc_id] = SpacecraftPower(
            spacecraft_id=sc_id,
            bus=bus,
            prox_mode=prox_mode,
            crosslink_mode=cross_mode,
            dte_mode=dte_mode,
            pnt_mode=pnt_mode,
            housekeeping_w=housekeeping_w,
            pnt_w=pnt_w,
            tx_prox_dc_w=tx_prox_dc,
            tx_crosslink_dc_w=tx_cross_dc,
            tx_dte_dc_w=tx_dte_dc,
            peak_power_w=peak_power,
            avg_power_w=avg_power,
            f_prox=f_prox,
            f_dte=f_dte,
        )

    return results


# ---------------------------------------------------------------------------
# CLI entry point
# ---------------------------------------------------------------------------


def main() -> None:
    ap = argparse.ArgumentParser(
        description=(
            "Compute peak and average power for each spacecraft template "
            "in a constellation YAML config (supports sweep mode)."
        )
    )
    ap.add_argument(
        "config",
        type=str,
        help="YAML configuration file (same schema used by prox/dte performance modules).",
    )
    args = ap.parse_args()

    cfg_path = Path(args.config)
    if not cfg_path.is_file():
        raise FileNotFoundError(f"Config file not found: {cfg_path}")

    with cfg_path.open("r") as f:
        config = yaml.safe_load(f)

    # Coverage config (shared across constellations in this config)
    cov_cfg = CoverageConfig.from_yaml(str(cfg_path))

    # Precompute DTE per-satellite fractions for the whole config
    try:
        f_dte_by_sat = compute_dte_visibility_fractions(str(cfg_path))
    except Exception as exc:  # defensive
        print(f"[power] WARNING: DTE visibility computation failed: {exc}")
        f_dte_by_sat = {}

    # Load constellation(s) (sweep or single)
    obj = load_from_yaml_auto(str(cfg_path))
    constellations = obj if isinstance(obj, list) else [obj]

    for idx, constel in enumerate(constellations):
        identifier = getattr(constel, "identifier", f"case_{idx}")

        results = run_power_for_constellation(
            constel=constel,
            config=config,
            cfg_path=cfg_path,
            cov_cfg=cov_cfg,
            f_dte_by_sat=f_dte_by_sat,
        )

        print(f"[power] Config: {cfg_path.name}  Constellation: {identifier}")
        print("")

        header = (
            f"{'ID':<10} {'Bus':<8} "
            f"{'Peak W':>10} {'Avg W':>10}  "
            f"{'Housekp':>10} {'PNT':>6} "
            f"{'Tx_prox':>10} {'Tx_ISL':>10} {'Tx_DTE':>10}  "
            f"{'f_prox':>7} {'f_dte':>7}"
        )
        print(header)
        print("-" * len(header))

        for sc_id, sp in results.items():
            print(
                f"{sc_id:<10} {sp.bus:<8} "
                f"{sp.peak_power_w:10.1f} {sp.avg_power_w:10.1f}  "
                f"{sp.housekeeping_w:10.1f} {sp.pnt_w:6.1f} "
                f"{sp.tx_prox_dc_w:10.1f} {sp.tx_crosslink_dc_w:10.1f} {sp.tx_dte_dc_w:10.1f}  "
                f"{sp.f_prox:7.3f} {sp.f_dte:7.3f}"
            )
        print("")


if __name__ == "__main__":
    main()
