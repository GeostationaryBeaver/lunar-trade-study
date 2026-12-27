"""
Cost and launch-count model for a Mars-orbiting constellation.

This module is intentionally simple and low-fidelity.  It uses:
  * The power model in power.py to get peak electrical power per spacecraft
    spacecraft.
  * A linear regression from peak power (kW) -> dry mass (kg).
  * A solar-array correction to account for lower solar flux at Mars
    compared to the mostly-Earth data used in the regression.
  * A two-burn rocket equation calculation to size propellant:
      - 1.0 km/s for Mars orbit insertion (MOI), biprop, Isp = 320 s
      - 0.150 km/s for the rest of life (stationkeeping etc.), hydrazine,
        Isp = 220 s
    Propellant residuals are ignored.
  * A linear regression from wet mass (kg) -> stowed volume (m^3).
  * Simple mass and volume limits for a Falcon-Heavy-class launcher to
    Trans-Mars Injection (TMI), already including packing efficiency.

The result is an estimate of:
  - Per-spacecraft mass/volume per spacecraft
  - Total constellation wet mass and volume
  - Number of launches required, limited by mass and by volume
"""

from __future__ import annotations

import argparse
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Any, List, Tuple

import yaml

from roi_coverage import CoverageConfig
from constellation import load_from_yaml_auto
from dte_performance import compute_dte_visibility_fractions
from power import SpacecraftPower, run_power_for_constellation
from presets import DRY_MASS_INTERCEPT_KG, DRY_MASS_SLOPE_KG_PER_KW


# ---------------------------------------------------------------------------
# Constants and assumptions
# ---------------------------------------------------------------------------

# Gravity at sea level on Earth, for the rocket equation
G0_M_S2 = 9.80665

# delta-v budget at Mars (spacecraft-provided)
DELTA_V_MOI_M_S = 1_000.0  # Mars Orbit Insertion
DELTA_V_STATIONKEEP_M_S = 150.0  # Remaining life (stationkeeping etc.)

# Propulsion performance
ISP_MOI_S = 320.0  # s, biprop for MOI
ISP_STATIONKEEP_S = 220.0  # s, monoprop hydrazine for rest of life

# Launch vehicle limits (Falcon Heavy-class, to TMI), including packing eff.
LV_MASS_LIMIT_KG = 16_800.0
LV_VOLUME_LIMIT_M3 = 120.0

# Wet mass -> volume regression
#   V_m3 = 0.00781821 * wet_mass_kg + 0.987843
VOL_SLOPE_M3_PER_KG = 0.00781821
VOL_INTERCEPT_M3 = 0.987843


# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------


@dataclass
class SpacecraftMassBudget:
    """Per-spacecraft mass and volume budget based on total power."""

    spacecraft_id: str
    bus: str

    peak_power_w: float
    dry_mass_kg: float

    prop_mass_moi_kg: float
    prop_mass_stationkeep_kg: float
    prop_mass_total_kg: float

    wet_mass_kg: float
    volume_m3: float


@dataclass
class ConstellationCostSummary:
    """Aggregate cost-related quantities for a constellation."""

    constellation_id: str

    # Totals over all satellites
    total_spacecraft: int
    total_dry_mass_kg: float
    total_prop_mass_kg: float
    total_wet_mass_kg: float
    total_volume_m3: float

    # Launch vehicle usage (fractional - e.g., 1.5 = fills 1.5 launch vehicles)
    launches_mass_limited: float
    launches_volume_limited: float
    launches_required: float
    limiting_factor: str  # "mass", "volume", or "both"


# ---------------------------------------------------------------------------
# Low-level helpers
# ---------------------------------------------------------------------------


def dry_mass_from_power(total_power_w: float) -> float:
    """
    Compute dry mass from total spacecraft power using Mars orbiter regression.

    dry_mass_kg = DRY_MASS_INTERCEPT_KG + DRY_MASS_SLOPE_KG_PER_KW * total_power_kW

    Regression derived from Mars orbiters (ESCAPADE, EMM/Hope, TGO, MRO).
    Already accounts for Mars-specific solar array sizing - no separate
    correction needed.
    """
    power_kw = max(total_power_w, 0.0) / 1_000.0
    return DRY_MASS_INTERCEPT_KG + DRY_MASS_SLOPE_KG_PER_KW * power_kw


def propellant_masses_kg(dry_mass_kg: float) -> Tuple[float, float, float, float]:
    """
    Apply the rocket equation for two burns:

      1) MOI:     delta-v = 1.0 km/s, Isp = 320 s
      2) Remainder life: delta-v = 150 m/s, Isp = 220 s

    Returns:
      (m_prop_moi, m_prop_stationkeep, m_prop_total, m_wet)
    """
    m_struct = max(dry_mass_kg, 0.0)

    # Stationkeeping burn (second, smaller burn)
    frac_station = math.exp(DELTA_V_STATIONKEEP_M_S / (G0_M_S2 * ISP_STATIONKEEP_S))
    m_before_station = m_struct * frac_station
    m_prop_station = m_before_station - m_struct

    # MOI burn (first, larger burn). After MOI we still carry the
    # stationkeeping propellant, so final mass for MOI is m_before_station.
    frac_moi = math.exp(DELTA_V_MOI_M_S / (G0_M_S2 * ISP_MOI_S))
    m_before_moi = m_before_station * frac_moi
    m_prop_moi = m_before_moi - m_before_station

    m_prop_total = m_prop_moi + m_prop_station
    m_wet = m_struct + m_prop_total

    return m_prop_moi, m_prop_station, m_prop_total, m_wet


def volume_from_wet_mass_m3(wet_mass_kg: float) -> float:
    """Linear regression: wet mass (kg) -> stowed volume (m^3)."""
    return VOL_SLOPE_M3_PER_KG * max(wet_mass_kg, 0.0) + VOL_INTERCEPT_M3


def mass_budget_for_spacecraft(sp: SpacecraftPower) -> SpacecraftMassBudget:
    """Compute full mass & volume budget for one spacecraft template."""
    dry_kg = dry_mass_from_power(sp.peak_power_w)

    m_prop_moi, m_prop_station, m_prop_total, m_wet = propellant_masses_kg(dry_kg)
    vol_m3 = volume_from_wet_mass_m3(m_wet)

    return SpacecraftMassBudget(
        spacecraft_id=sp.spacecraft_id,
        bus=sp.bus,
        peak_power_w=sp.peak_power_w,
        dry_mass_kg=dry_kg,
        prop_mass_moi_kg=m_prop_moi,
        prop_mass_stationkeep_kg=m_prop_station,
        prop_mass_total_kg=m_prop_total,
        wet_mass_kg=m_wet,
        volume_m3=vol_m3,
    )


# ---------------------------------------------------------------------------
# Constellation-level driver
# ---------------------------------------------------------------------------


def run_cost_for_constellation(
    constel,
    config: Dict[str, Any],
    cfg_path: Path,
    cov_cfg: CoverageConfig,
    f_dte_by_sat: Dict[str, float],
) -> Tuple[Dict[str, SpacecraftMassBudget], ConstellationCostSummary]:
    """
    Compute per-spacecraft mass budgets and total launches for one constellation.

    Parameters match the power.py driver so we can share its logic.
    """
    # First, run the power model
    power_results: Dict[str, SpacecraftPower] = run_power_for_constellation(
        constel=constel,
        config=config,
        cfg_path=cfg_path,
        cov_cfg=cov_cfg,
        f_dte_by_sat=f_dte_by_sat,
    )

    # Count how many spacecraft of each spacecraft actually appear in this constellation
    sat_dicts = constel.to_satellite_dicts()
    counts: Dict[str, int] = {}
    for s in sat_dicts:
        sc_id = s.get("spacecraft_id")
        if not sc_id:
            raise ValueError(
                "Satellite entry missing 'spacecraft_id'; cost model needs a spacecraft id."
            )
        counts[sc_id] = counts.get(sc_id, 0) + 1

    # Per-spacecraft mass budgets
    budgets: Dict[str, SpacecraftMassBudget] = {}
    for sc_id, sp in power_results.items():
        budgets[sc_id] = mass_budget_for_spacecraft(sp)

    # Aggregate over the whole constellation
    total_sats = 0
    total_dry = 0.0
    total_prop = 0.0
    total_wet = 0.0
    total_vol = 0.0

    for sc_id, n in counts.items():
        mb = budgets[sc_id]
        total_sats += n
        total_dry += mb.dry_mass_kg * n
        total_prop += mb.prop_mass_total_kg * n
        total_wet += mb.wet_mass_kg * n
        total_vol += mb.volume_m3 * n

    # Launch counts (fractional)
    launches_mass = total_wet / LV_MASS_LIMIT_KG if total_wet > 0 else 0.0
    launches_vol = total_vol / LV_VOLUME_LIMIT_M3 if total_vol > 0 else 0.0
    launches_required = max(launches_mass, launches_vol)

    if launches_mass > launches_vol:
        limiting = "mass"
    elif launches_vol > launches_mass:
        limiting = "volume"
    else:
        limiting = "both"

    constel_id = getattr(constel, "identifier", "constellation")

    summary = ConstellationCostSummary(
        constellation_id=constel_id,
        total_spacecraft=total_sats,
        total_dry_mass_kg=total_dry,
        total_prop_mass_kg=total_prop,
        total_wet_mass_kg=total_wet,
        total_volume_m3=total_vol,
        launches_mass_limited=launches_mass,
        launches_volume_limited=launches_vol,
        launches_required=launches_required,
        limiting_factor=limiting,
    )

    return budgets, summary


# ---------------------------------------------------------------------------
# CLI entry point
# ---------------------------------------------------------------------------


def main() -> None:
    ap = argparse.ArgumentParser(
        description=(
            "Estimate constellation mass, volume, and launch count based on "
            "peak power from power.py (supports sweep configs)."
        )
    )
    ap.add_argument(
        "config",
        type=str,
        help="YAML configuration file (same schema used by prox/dte/power modules).",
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
        print(f"[cost] WARNING: DTE visibility computation failed: {exc}")
        f_dte_by_sat = {}

    # Load constellation(s) (sweep or single)
    obj = load_from_yaml_auto(str(cfg_path))
    constellations = obj if isinstance(obj, list) else [obj]

    for idx, constel in enumerate(constellations):
        identifier = getattr(constel, "identifier", f"case_{idx}")

        budgets, summary = run_cost_for_constellation(
            constel=constel,
            config=config,
            cfg_path=cfg_path,
            cov_cfg=cov_cfg,
            f_dte_by_sat=f_dte_by_sat,
        )

        print(f"[cost] Config: {cfg_path.name}  Constellation: {identifier}")
        print("")
        print(
            f"Launch vehicle limits: "
            f"mass <= {LV_MASS_LIMIT_KG:.0f} kg, volume <= {LV_VOLUME_LIMIT_M3:.1f} m^3"
        )
        print("")

        # Per-spacecraft table (one row per spacecraft template)
        header = (
            f"{'ID':<10} {'Bus':<8} "
            f"{'Peak kW':>8} "
            f"{'Dry kg':>10} "
            f"{'Prop kg':>10} {'Wet kg':>10} {'Vol m3':>8} "
            f"{'N_sats':>8} {'Tot wet kg':>12} {'Tot vol m3':>12}"
        )
        print(header)
        print("-" * len(header))

        for sc_id, mb in budgets.items():
            n = summary.total_spacecraft if len(budgets) == 1 else 0
            # Use the actual count if we have it; otherwise leave as 0
            # (we only know counts via constel.satellite_dicts)
            # Recompute small dict here to avoid threading extra state:
            # this is cheap.
            # NOTE: sat_dicts are small, so we just recompute counts here.
            # You can refactor if you want to avoid the double work.
            # (For clarity for now.)
            # Recount:
            # (We don't have direct access to counts in this scope, so we
            #  re-run the counting logic.)
            # This is simple but slightly redundant.
        # Rebuild counts for printing
        sat_dicts = constel.to_satellite_dicts()
        counts: Dict[str, int] = {}
        for s in sat_dicts:
            sc_id2 = s.get("spacecraft_id")
            counts[sc_id2] = counts.get(sc_id2, 0) + 1

        for sc_id, mb in budgets.items():
            n = counts.get(sc_id, 0)
            tot_wet = mb.wet_mass_kg * n
            tot_vol = mb.volume_m3 * n

            print(
                f"{sc_id:<10} {mb.bus:<8} "
                f"{mb.peak_power_w / 1000.0:8.2f} "
                f"{mb.dry_mass_kg:10.1f} "
                f"{mb.prop_mass_total_kg:10.1f} {mb.wet_mass_kg:10.1f} {mb.volume_m3:8.2f} "
                f"{n:8d} {tot_wet:12.1f} {tot_vol:12.2f}"
            )

        print("")
        print(
            f"Total spacecraft: {summary.total_spacecraft:d}   "
            f"Total dry mass: {summary.total_dry_mass_kg:,.1f} kg   "
            f"Total propellant: {summary.total_prop_mass_kg:,.1f} kg"
        )
        print(
            f"Total wet mass: {summary.total_wet_mass_kg:,.1f} kg   "
            f"Total volume: {summary.total_volume_m3:,.2f} m^3"
        )
        print(
            f"Launches (mass-limited):   {summary.launches_mass_limited:.2f}\n"
            f"Launches (volume-limited): {summary.launches_volume_limited:.2f}\n"
            f"Launches required:         {summary.launches_required:.2f} "
            f"(limiting factor: {summary.limiting_factor})"
        )
        print("")


if __name__ == "__main__":
    main()
