# main.py
"""
Main orchestrator for lunar constellation trade study.

Evaluates all constellations in a YAML config using Monte Carlo simulation,
computing metrics from:
- network_performance: user-to-user relay, user-to-DTE-sat access
- dte_performance: Earth trunk throughput
- pnt_performance: positioning accuracy
- cost: launches required

Outputs:
- Progress summary printed per constellation
- Final CSV with P0, P50, P100 across MC samples for each metric
"""

from __future__ import annotations

import argparse
import contextlib
import copy
import csv
import io
import sys
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np
import yaml


@contextlib.contextmanager
def suppress_stdout():
    """Context manager to suppress stdout (for silencing verbose sub-modules)."""
    old_stdout = sys.stdout
    sys.stdout = io.StringIO()
    try:
        yield
    finally:
        sys.stdout = old_stdout


from constellation import Constellation, load_from_yaml_auto
from roi_coverage import CoverageConfig
from cost import run_cost_for_constellation
from dte_performance import (
    DteSettings,
    DteMetrics,
    run_dte_for_constellation,
    ensure_spice_initialized,
    compute_dte_visibility_fractions,
)
from network_performance import (
    ConstellationNetworkMetrics,
    run_network_throughput_for_constellation,
)
from pnt_performance import PntMetrics, run_pnt_for_constellation
from requirements import METRICS, Requirements, Score, load_requirements, score
from monte_carlo import (
    MonteCarloSettings,
    sample_failures_for_satellites,
    apply_events_to_constellation_and_config,
)


# ---------------------------- Data structures ----------------------------


@dataclass
class spacecraftBudget:
    """Per-spacecraft template mass and volume budget."""

    spacecraft_id: str
    bus: str
    count: int  # Number of satellites using this spacecraft
    dry_mass_kg: float
    prop_mass_kg: float
    wet_mass_kg: float
    volume_m3: float


@dataclass
class ConstellationResult:
    """Aggregated results for one constellation (MC or deterministic)."""

    config_name: str  # From variants name or config filename
    constellation_id: str
    n_samples: int
    n_sats: int
    mc_enabled: bool  # True = MC mode, False = deterministic mode

    # Cost (deterministic - from baseline, not MC)
    launches: float
    launches_mass_limited: float
    launches_volume_limited: float
    limiting_factor: str  # "mass", "volume", or "both"

    total_dry_mass_kg: float
    total_prop_mass_kg: float
    total_wet_mass_kg: float
    total_volume_m3: float

    # Per-spacecraft budgets
    spacecraft_budgets: List[spacecraftBudget]

    requirement_scores: List[Score]

    # === MC MODE FIELDS (P0/P50/P100 of % meeting threshold across samples) ===
    # Network: user-to-user relay
    u2u_pct_p0: Optional[float] = None
    u2u_pct_p50: Optional[float] = None
    u2u_pct_p100: Optional[float] = None

    # Network: user-to-DTE-sat
    u2d_pct_p0: Optional[float] = None
    u2d_pct_p50: Optional[float] = None
    u2d_pct_p100: Optional[float] = None

    # DTE trunk
    dte_pct_p0: Optional[float] = None
    dte_pct_p50: Optional[float] = None
    dte_pct_p100: Optional[float] = None

    # PNT
    pnt_pct_p0: Optional[float] = None
    pnt_pct_p50: Optional[float] = None
    pnt_pct_p100: Optional[float] = None

    # Average of all P50 metrics (MC mode)
    avg_p50: Optional[float] = None

    # === DETERMINISTIC MODE FIELDS (P5/P50/P95 of raw values across timesteps) ===
    # Network: user-to-user relay (Mbps)
    u2u_mbps_p5: Optional[float] = None
    u2u_mbps_p50: Optional[float] = None
    u2u_mbps_p95: Optional[float] = None
    u2u_pct_threshold: Optional[float] = None

    # Network: user-to-DTE-sat (Mbps)
    u2d_mbps_p5: Optional[float] = None
    u2d_mbps_p50: Optional[float] = None
    u2d_mbps_p95: Optional[float] = None
    u2d_pct_threshold: Optional[float] = None

    # DTE trunk (Mbps)
    dte_mbps_p5: Optional[float] = None
    dte_mbps_p50: Optional[float] = None
    dte_mbps_p95: Optional[float] = None
    dte_pct_threshold: Optional[float] = None

    # PNT (meters - sigma_2D)
    pnt_m_p5: Optional[float] = None
    pnt_m_p50: Optional[float] = None
    pnt_m_p95: Optional[float] = None
    pnt_pct_threshold: Optional[float] = None


# ---------------------------- Helpers ----------------------------


def _load_yaml(path: Path) -> Dict[str, Any]:
    with path.open("r") as f:
        return yaml.safe_load(f) or {}


def _percentiles(values: List[float]) -> tuple:
    """Compute P0, P50, P100 (min, median, max)."""
    if not values:
        return 0.0, 0.0, 0.0
    arr = np.array(values)
    return float(np.min(arr)), float(np.median(arr)), float(np.max(arr))


def _compute_timesteps(cov_cfg: CoverageConfig) -> int:
    """Number of timesteps in the grid shared by every module."""
    return cov_cfg.n_steps


def _estimate_runtime(
    n_constellations: int, n_samples: int, n_timesteps: int, n_sats_approx: int
) -> str:
    """
    Estimate runtime based on timesteps and satellite count.

    Runtime scales with:
    - Number of constellations
    - MC samples per constellation
    - Timesteps (temporal resolution)
    - Satellite count (affects propagation and visibility calculations)

    Calibrated from monte_carlo_contenders: 59 constellations, 100 samples, 370 timesteps, 11 sats = 10520.6s
    """
    # Calibrated: 10520.6s / (59 * 100 * 370 * 11) = 4.38e-4 s per sample-timestep-sat
    TIME_PER_SAMPLE_TIMESTEP_SAT = 4.4e-4

    total_work = n_constellations * n_samples * n_timesteps * n_sats_approx
    total_seconds = total_work * TIME_PER_SAMPLE_TIMESTEP_SAT

    if total_seconds < 60:
        return f"~{total_seconds:.0f} seconds"
    elif total_seconds < 3600:
        return f"~{total_seconds / 60:.1f} minutes"
    else:
        return f"~{total_seconds / 3600:.1f} hours"


def _evaluation_error(
    module: str, constel_id: str, sample_idx: Optional[int], cause: Exception
) -> RuntimeError:
    """
    Error that stops the run. A failed evaluation must never be scored as 0%.

    sample_idx is None for work done once per constellation.
    """
    sample = "" if sample_idx is None else f", sample {sample_idx}"
    return RuntimeError(
        f"{module} evaluation failed for constellation {constel_id}{sample}: "
        f"{type(cause).__name__}: {cause}"
    )


# ---------------------------- Core MC loop ----------------------------


def run_monte_carlo_for_constellation(
    constel: Constellation,
    config_name: str,
    raw_cfg: Dict[str, Any],
    cfg_path: Path,
    cov_cfg: CoverageConfig,
    dte_settings: DteSettings,
    f_dte_by_sat: Dict[str, float],
    mc: MonteCarloSettings,
    requirements: Requirements,
    mc_enabled: bool = True,
) -> ConstellationResult:
    """
    Run Monte Carlo simulation for one constellation.

    Args:
        config_name: Name for this config (from variants or filename)
        mc_enabled: If True, output MC percentiles (P0/P50/P100 of threshold %).
                    If False, output raw metric percentiles (P5/P50/P95 of values).

    Returns aggregated results with appropriate fields based on mode.
    """
    constel_id = constel.identifier
    u2u_threshold_mbps = requirements.limit_for("u2u_mbps")
    u2d_threshold_mbps = requirements.limit_for("u2d_mbps")
    pnt_threshold_m = requirements.limit_for("pnt_m")

    # Get individual satellite names from constellation
    sat_dicts = constel.to_satellite_dicts()
    satellite_names = [str(s.get("name", "")) for s in sat_dicts]

    # Compute baseline cost (deterministic, no failures)
    try:
        budgets, cost_summary = run_cost_for_constellation(
            constel=constel,
            config=raw_cfg,
            cfg_path=cfg_path,
            cov_cfg=cov_cfg,
            f_dte_by_sat=f_dte_by_sat,
        )
    except Exception as e:
        raise _evaluation_error("cost", constel_id, None, e) from e

    # Count satellites per spacecraft
    spacecraft_counts: Dict[str, int] = {}
    for s in sat_dicts:
        sc_id = s.get("spacecraft_id")
        if sc_id:
            spacecraft_counts[sc_id] = spacecraft_counts.get(sc_id, 0) + 1

    # Budgets of the types this design uses; the catalogue may hold others
    spacecraft_budgets: List[spacecraftBudget] = []
    for sc_id, mb in budgets.items():
        if sc_id not in spacecraft_counts:
            continue
        spacecraft_budgets.append(
            spacecraftBudget(
                spacecraft_id=sc_id,
                bus=mb.bus,
                count=spacecraft_counts.get(sc_id, 0),
                dry_mass_kg=mb.dry_mass_kg,
                prop_mass_kg=mb.prop_mass_total_kg,
                wet_mass_kg=mb.wet_mass_kg,
                volume_m3=mb.volume_m3,
            )
        )

    n_sats = len(constel)

    # Get losses from config
    sim_settings = raw_cfg.get("sim_settings", {})
    prox_losses_db = sum(float(x) for x in (sim_settings.get("prox_losses", []) or []))
    isl_losses_db = sum(float(x) for x in (sim_settings.get("isl_losses", []) or []))

    rng = np.random.default_rng(mc.random_seed)

    # Collect metrics across samples
    u2u_pcts: List[float] = []
    u2d_pcts: List[float] = []
    dte_pcts: List[float] = []
    pnt_pcts: List[float] = []

    # Each module's results, for scoring against the requirements
    outputs: Dict[str, list] = {"cost": [cost_summary], "network": [], "dte": [], "pnt": []}

    # Raw samples for flattening across MC (MC mode only)
    u2u_all_samples: List[np.ndarray] = []
    u2d_all_samples: List[np.ndarray] = []
    dte_all_samples: List[np.ndarray] = []
    pnt_all_samples: List[np.ndarray] = []

    # Deterministic mode raw metrics (only used when mc_enabled=False)
    det_u2u = (0.0, 0.0, 0.0, 0.0)  # (p5, p50, p95, pct_threshold)
    det_u2d = (0.0, 0.0, 0.0, 0.0)
    det_dte = (0.0, 0.0, 0.0, 0.0)
    det_pnt = (0.0, 0.0, 0.0, 0.0)

    for sample_idx in range(mc.n_samples):
        # Sample failures for each individual satellite
        events = sample_failures_for_satellites(
            satellite_names=satellite_names,
            mc=mc,
            rng=rng,
        )

        # Apply failures to config
        constel_scn, cfg_scn = apply_events_to_constellation_and_config(
            constel=constel,
            raw_cfg=raw_cfg,
            events=events,
        )

        # Suppress stdout from sub-modules during MC runs
        with suppress_stdout():
            # Network performance
            try:
                net_metrics = run_network_throughput_for_constellation(
                    cfg_path=cfg_path,
                    constel=constel_scn,
                    raw_cfg=cfg_scn,
                    cov_cfg=cov_cfg,
                    u2u_threshold_mbps=u2u_threshold_mbps,
                    u2d_threshold_mbps=u2d_threshold_mbps,
                    dte_emin_deg=dte_settings.emin_deg,
                    prox_losses_db=prox_losses_db,
                    isl_losses_db=isl_losses_db,
                )
                outputs["network"].append(net_metrics)
                u2u_pcts.append(net_metrics.user_to_user_pct_ge_threshold)
                u2d_pcts.append(net_metrics.user_to_dte_pct_ge_threshold)
                # Collect raw samples for MC aggregation
                if mc_enabled and net_metrics.user_to_user_samples_mbps is not None:
                    u2u_all_samples.append(net_metrics.user_to_user_samples_mbps)
                    u2d_all_samples.append(net_metrics.user_to_dte_samples_mbps)
                # Store raw metrics for deterministic mode
                if not mc_enabled:
                    det_u2u = (
                        net_metrics.user_to_user_p5_mbps,
                        net_metrics.user_to_user_p50_mbps,
                        net_metrics.user_to_user_p95_mbps,
                        net_metrics.user_to_user_pct_ge_threshold,
                    )
                    det_u2d = (
                        net_metrics.user_to_dte_p5_mbps,
                        net_metrics.user_to_dte_p50_mbps,
                        net_metrics.user_to_dte_p95_mbps,
                        net_metrics.user_to_dte_pct_ge_threshold,
                    )
            except Exception as e:
                raise _evaluation_error("network", constel_id, sample_idx, e) from e

            # DTE performance
            try:
                dte_metrics = run_dte_for_constellation(
                    constel=constel_scn,
                    raw_cfg=cfg_scn,
                    cov_cfg=cov_cfg,
                    dte_settings=dte_settings,
                )
                outputs["dte"].append(dte_metrics)
                dte_pcts.append(dte_metrics.pct_time_ge_threshold)
                # Collect raw samples for MC aggregation
                if mc_enabled and dte_metrics.samples_mbps is not None:
                    dte_all_samples.append(dte_metrics.samples_mbps)
                # Store raw metrics for deterministic mode
                if not mc_enabled:
                    det_dte = (
                        dte_metrics.p5_mbps,
                        dte_metrics.p50_mbps,
                        dte_metrics.p95_mbps,
                        dte_metrics.pct_time_ge_threshold,
                    )
            except Exception as e:
                raise _evaluation_error("DTE", constel_id, sample_idx, e) from e

            # PNT performance
            try:
                pnt_metrics = run_pnt_for_constellation(
                    constel=constel_scn,
                    raw_cfg=cfg_scn,
                    cov_cfg=cov_cfg,
                    threshold_m=pnt_threshold_m,
                    n_workers="0",  # Serial for MC to avoid overhead
                )
                outputs["pnt"].append(pnt_metrics)
                pnt_pcts.append(pnt_metrics.pct_time_meet_threshold)
                # Collect raw samples for MC aggregation
                if mc_enabled and pnt_metrics.sigma2d_samples_m is not None:
                    pnt_all_samples.append(pnt_metrics.sigma2d_samples_m)
                # Store raw metrics for deterministic mode
                if not mc_enabled:
                    det_pnt = (
                        pnt_metrics.sigma2d_p5_m,
                        pnt_metrics.sigma2d_p50_m,
                        pnt_metrics.sigma2d_p95_m,
                        pnt_metrics.pct_time_meet_threshold,
                    )
            except Exception as e:
                raise _evaluation_error("PNT", constel_id, sample_idx, e) from e

    # Compute percentiles for MC mode (threshold percentages)
    u2u_p0, u2u_p50, u2u_p100 = _percentiles(u2u_pcts)
    u2d_p0, u2d_p50, u2d_p100 = _percentiles(u2d_pcts)
    dte_p0, dte_p50, dte_p100 = _percentiles(dte_pcts)
    pnt_p0, pnt_p50, pnt_p100 = _percentiles(pnt_pcts)

    # Compute flattened raw metrics for MC mode
    def _flat_percentiles(
        samples_list: List[np.ndarray],
        pct_threshold_val: float = None,
        threshold: float = None,
        higher_is_better: bool = True,
    ):
        """Compute P5/P50/P95 from flattened samples, plus % meeting threshold."""
        if not samples_list:
            return 0.0, 0.0, 0.0, 0.0
        flat = np.concatenate(samples_list)
        if flat.size == 0:
            return 0.0, 0.0, 0.0, 0.0
        p5 = float(np.percentile(flat, 5))
        p50 = float(np.percentile(flat, 50))
        p95 = float(np.percentile(flat, 95))
        if threshold is not None:
            if higher_is_better:
                pct = 100.0 * float(np.sum(flat >= threshold)) / flat.size
            else:
                pct = 100.0 * float(np.sum(flat <= threshold)) / flat.size
        else:
            pct = 0.0
        return p5, p50, p95, pct

    # Flattened raw metrics (MC mode)
    mc_u2u_p5, mc_u2u_p50, mc_u2u_p95, mc_u2u_pct = _flat_percentiles(
        u2u_all_samples, threshold=u2u_threshold_mbps, higher_is_better=True
    )
    mc_u2d_p5, mc_u2d_p50, mc_u2d_p95, mc_u2d_pct = _flat_percentiles(
        u2d_all_samples, threshold=u2d_threshold_mbps, higher_is_better=True
    )
    mc_dte_p5, mc_dte_p50, mc_dte_p95, mc_dte_pct = _flat_percentiles(
        dte_all_samples,
        threshold=dte_settings.throughput_threshold_mbps,
        higher_is_better=True,
    )
    mc_pnt_p5, mc_pnt_p50, mc_pnt_p95, mc_pnt_pct = _flat_percentiles(
        pnt_all_samples, threshold=pnt_threshold_m, higher_is_better=False
    )

    used = {m for req in requirements.items if req.modelled for m in req.metrics}
    values = {m: METRICS[m].values(outputs) for m in used}
    requirement_scores = [score(req, values) for req in requirements.items]

    if mc_enabled:
        # MC mode: include both threshold percentages AND flattened raw metrics
        return ConstellationResult(
            config_name=config_name,
            constellation_id=constel_id,
            n_samples=mc.n_samples,
            n_sats=n_sats,
            mc_enabled=True,
            launches=cost_summary.launches_required,
            launches_mass_limited=cost_summary.launches_mass_limited,
            launches_volume_limited=cost_summary.launches_volume_limited,
            limiting_factor=cost_summary.limiting_factor,
            total_dry_mass_kg=cost_summary.total_dry_mass_kg,
            total_prop_mass_kg=cost_summary.total_prop_mass_kg,
            total_wet_mass_kg=cost_summary.total_wet_mass_kg,
            total_volume_m3=cost_summary.total_volume_m3,
            spacecraft_budgets=spacecraft_budgets,
            requirement_scores=requirement_scores,
            # MC threshold percentage fields
            u2u_pct_p0=u2u_p0,
            u2u_pct_p50=u2u_p50,
            u2u_pct_p100=u2u_p100,
            u2d_pct_p0=u2d_p0,
            u2d_pct_p50=u2d_p50,
            u2d_pct_p100=u2d_p100,
            dte_pct_p0=dte_p0,
            dte_pct_p50=dte_p50,
            dte_pct_p100=dte_p100,
            pnt_pct_p0=pnt_p0,
            pnt_pct_p50=pnt_p50,
            pnt_pct_p100=pnt_p100,
            avg_p50=(u2u_p50 + u2d_p50 + dte_p50 + pnt_p50) / 4.0,
            # Flattened raw metrics (P5/P50/P95 across all samples x timesteps)
            u2u_mbps_p5=mc_u2u_p5,
            u2u_mbps_p50=mc_u2u_p50,
            u2u_mbps_p95=mc_u2u_p95,
            u2u_pct_threshold=mc_u2u_pct,
            u2d_mbps_p5=mc_u2d_p5,
            u2d_mbps_p50=mc_u2d_p50,
            u2d_mbps_p95=mc_u2d_p95,
            u2d_pct_threshold=mc_u2d_pct,
            dte_mbps_p5=mc_dte_p5,
            dte_mbps_p50=mc_dte_p50,
            dte_mbps_p95=mc_dte_p95,
            dte_pct_threshold=mc_dte_pct,
            pnt_m_p5=mc_pnt_p5,
            pnt_m_p50=mc_pnt_p50,
            pnt_m_p95=mc_pnt_p95,
            pnt_pct_threshold=mc_pnt_pct,
        )
    else:
        # Deterministic mode: use raw metric percentiles from single run
        return ConstellationResult(
            config_name=config_name,
            constellation_id=constel_id,
            n_samples=mc.n_samples,
            n_sats=n_sats,
            mc_enabled=False,
            launches=cost_summary.launches_required,
            launches_mass_limited=cost_summary.launches_mass_limited,
            launches_volume_limited=cost_summary.launches_volume_limited,
            limiting_factor=cost_summary.limiting_factor,
            total_dry_mass_kg=cost_summary.total_dry_mass_kg,
            total_prop_mass_kg=cost_summary.total_prop_mass_kg,
            total_wet_mass_kg=cost_summary.total_wet_mass_kg,
            total_volume_m3=cost_summary.total_volume_m3,
            spacecraft_budgets=spacecraft_budgets,
            requirement_scores=requirement_scores,
            # Deterministic fields
            u2u_mbps_p5=det_u2u[0],
            u2u_mbps_p50=det_u2u[1],
            u2u_mbps_p95=det_u2u[2],
            u2u_pct_threshold=det_u2u[3],
            u2d_mbps_p5=det_u2d[0],
            u2d_mbps_p50=det_u2d[1],
            u2d_mbps_p95=det_u2d[2],
            u2d_pct_threshold=det_u2d[3],
            dte_mbps_p5=det_dte[0],
            dte_mbps_p50=det_dte[1],
            dte_mbps_p95=det_dte[2],
            dte_pct_threshold=det_dte[3],
            pnt_m_p5=det_pnt[0],
            pnt_m_p50=det_pnt[1],
            pnt_m_p95=det_pnt[2],
            pnt_pct_threshold=det_pnt[3],
        )


# ---------------------------- CSV output ----------------------------


def _get_fieldnames(
    mc_mode: bool, constellations: List[Constellation], requirements: Requirements
) -> List[str]:
    """CSV columns for a run: enough shell and spacecraft columns for its largest design."""
    fieldnames = [
        "config_name",
        "constellation_id",
        "low_periapsis",  # True if any orbit is below the warning altitude
        "n_sats",
        # Cost fields
        "launches",
        "launches_mass_limited",
        "launches_volume_limited",
        "limiting_factor",
        "total_dry_mass_kg",
        "total_prop_mass_kg",
        "total_wet_mass_kg",
        "total_volume_m3",
        "n_samples",
    ]

    if mc_mode:
        # MC mode: P0/P50/P100 of threshold percentages + P5/P50/P95 raw metrics
        fieldnames.extend(
            [
                "u2u_pct_p0",
                "u2u_pct_p50",
                "u2u_pct_p100",
                "u2d_pct_p0",
                "u2d_pct_p50",
                "u2d_pct_p100",
                "dte_pct_p0",
                "dte_pct_p50",
                "dte_pct_p100",
                "pnt_pct_p0",
                "pnt_pct_p50",
                "pnt_pct_p100",
                "avg_p50",
                # Flattened raw metrics
                "u2u_mbps_p5",
                "u2u_mbps_p50",
                "u2u_mbps_p95",
                "u2u_pct_threshold",
                "u2d_mbps_p5",
                "u2d_mbps_p50",
                "u2d_mbps_p95",
                "u2d_pct_threshold",
                "dte_mbps_p5",
                "dte_mbps_p50",
                "dte_mbps_p95",
                "dte_pct_threshold",
                "pnt_m_p5",
                "pnt_m_p50",
                "pnt_m_p95",
                "pnt_pct_threshold",
            ]
        )
    else:
        # Deterministic mode: P5/P50/P95 of raw values + threshold %
        fieldnames.extend(
            [
                "u2u_mbps_p5",
                "u2u_mbps_p50",
                "u2u_mbps_p95",
                "u2u_pct_threshold",
                "u2d_mbps_p5",
                "u2d_mbps_p50",
                "u2d_mbps_p95",
                "u2d_pct_threshold",
                "dte_mbps_p5",
                "dte_mbps_p50",
                "dte_mbps_p95",
                "dte_pct_threshold",
                "pnt_m_p5",
                "pnt_m_p50",
                "pnt_m_p95",
                "pnt_pct_threshold",
            ]
        )

    # Each requirement's score and status. The score is the % of samples that meet the limit, or
    # the value itself for metrics that don't change with time.
    for req in requirements.items:
        fieldnames.extend([f"req_{req.id}_score", f"req_{req.id}_status"])

    # Add per-spacecraft columns
    max_types = max(len({sh.spacecraft_id for sh in c.shells}) for c in constellations)
    for i in range(max_types):
        prefix = f"spacecraft_{i + 1}_"
        fieldnames.extend(
            [
                f"{prefix}id",
                f"{prefix}bus",
                f"{prefix}count",
                f"{prefix}dry_mass_kg",
                f"{prefix}prop_mass_kg",
                f"{prefix}wet_mass_kg",
                f"{prefix}volume_m3",
            ]
        )

    # Add per-shell columns, which describe the orbits
    shell_keys = dict.fromkeys(k for c in constellations for sh in c.shells for k in sh.summary())
    for i in range(max(len(c.shells) for c in constellations)):
        fieldnames.extend(f"shell_{i + 1}_{key}" for key in ("name", *shell_keys))

    return fieldnames


def _result_to_row(r: ConstellationResult, constel: Constellation, mc_mode: bool) -> Dict[str, Any]:
    """One CSV row: the results, then what the design was."""
    row = {
        "config_name": r.config_name,
        "constellation_id": r.constellation_id,
        "low_periapsis": constel.has_low_periapsis,
        "n_sats": r.n_sats,
        "launches": f"{r.launches:.2f}",
        "launches_mass_limited": f"{r.launches_mass_limited:.2f}",
        "launches_volume_limited": f"{r.launches_volume_limited:.2f}",
        "limiting_factor": r.limiting_factor,
        "total_dry_mass_kg": f"{r.total_dry_mass_kg:.1f}",
        "total_prop_mass_kg": f"{r.total_prop_mass_kg:.1f}",
        "total_wet_mass_kg": f"{r.total_wet_mass_kg:.1f}",
        "total_volume_m3": f"{r.total_volume_m3:.2f}",
        "n_samples": r.n_samples,
    }

    if mc_mode:
        # MC mode fields
        row.update(
            {
                "u2u_pct_p0": f"{r.u2u_pct_p0:.2f}",
                "u2u_pct_p50": f"{r.u2u_pct_p50:.2f}",
                "u2u_pct_p100": f"{r.u2u_pct_p100:.2f}",
                "u2d_pct_p0": f"{r.u2d_pct_p0:.2f}",
                "u2d_pct_p50": f"{r.u2d_pct_p50:.2f}",
                "u2d_pct_p100": f"{r.u2d_pct_p100:.2f}",
                "dte_pct_p0": f"{r.dte_pct_p0:.2f}",
                "dte_pct_p50": f"{r.dte_pct_p50:.2f}",
                "dte_pct_p100": f"{r.dte_pct_p100:.2f}",
                "pnt_pct_p0": f"{r.pnt_pct_p0:.2f}",
                "pnt_pct_p50": f"{r.pnt_pct_p50:.2f}",
                "pnt_pct_p100": f"{r.pnt_pct_p100:.2f}",
                "avg_p50": f"{r.avg_p50:.2f}",
                # Flattened raw metrics
                "u2u_mbps_p5": f"{r.u2u_mbps_p5:.2f}",
                "u2u_mbps_p50": f"{r.u2u_mbps_p50:.2f}",
                "u2u_mbps_p95": f"{r.u2u_mbps_p95:.2f}",
                "u2u_pct_threshold": f"{r.u2u_pct_threshold:.2f}",
                "u2d_mbps_p5": f"{r.u2d_mbps_p5:.2f}",
                "u2d_mbps_p50": f"{r.u2d_mbps_p50:.2f}",
                "u2d_mbps_p95": f"{r.u2d_mbps_p95:.2f}",
                "u2d_pct_threshold": f"{r.u2d_pct_threshold:.2f}",
                "dte_mbps_p5": f"{r.dte_mbps_p5:.2f}",
                "dte_mbps_p50": f"{r.dte_mbps_p50:.2f}",
                "dte_mbps_p95": f"{r.dte_mbps_p95:.2f}",
                "dte_pct_threshold": f"{r.dte_pct_threshold:.2f}",
                "pnt_m_p5": f"{r.pnt_m_p5:.2f}",
                "pnt_m_p50": f"{r.pnt_m_p50:.2f}",
                "pnt_m_p95": f"{r.pnt_m_p95:.2f}",
                "pnt_pct_threshold": f"{r.pnt_pct_threshold:.2f}",
            }
        )
    else:
        # Deterministic mode fields
        row.update(
            {
                "u2u_mbps_p5": f"{r.u2u_mbps_p5:.2f}",
                "u2u_mbps_p50": f"{r.u2u_mbps_p50:.2f}",
                "u2u_mbps_p95": f"{r.u2u_mbps_p95:.2f}",
                "u2u_pct_threshold": f"{r.u2u_pct_threshold:.2f}",
                "u2d_mbps_p5": f"{r.u2d_mbps_p5:.2f}",
                "u2d_mbps_p50": f"{r.u2d_mbps_p50:.2f}",
                "u2d_mbps_p95": f"{r.u2d_mbps_p95:.2f}",
                "u2d_pct_threshold": f"{r.u2d_pct_threshold:.2f}",
                "dte_mbps_p5": f"{r.dte_mbps_p5:.2f}",
                "dte_mbps_p50": f"{r.dte_mbps_p50:.2f}",
                "dte_mbps_p95": f"{r.dte_mbps_p95:.2f}",
                "dte_pct_threshold": f"{r.dte_pct_threshold:.2f}",
                "pnt_m_p5": f"{r.pnt_m_p5:.2f}",
                "pnt_m_p50": f"{r.pnt_m_p50:.2f}",
                "pnt_m_p95": f"{r.pnt_m_p95:.2f}",
                "pnt_pct_threshold": f"{r.pnt_pct_threshold:.2f}",
            }
        )

    for s in r.requirement_scores:
        row[f"req_{s.requirement.id}_score"] = "" if s.value is None else f"{s.value:.4f}"
        row[f"req_{s.requirement.id}_status"] = s.status

    # Add per-spacecraft data
    for i, tb in enumerate(r.spacecraft_budgets):
        prefix = f"spacecraft_{i + 1}_"
        row[f"{prefix}id"] = tb.spacecraft_id
        row[f"{prefix}bus"] = tb.bus
        row[f"{prefix}count"] = tb.count
        row[f"{prefix}dry_mass_kg"] = f"{tb.dry_mass_kg:.1f}"
        row[f"{prefix}prop_mass_kg"] = f"{tb.prop_mass_kg:.1f}"
        row[f"{prefix}wet_mass_kg"] = f"{tb.wet_mass_kg:.1f}"
        row[f"{prefix}volume_m3"] = f"{tb.volume_m3:.2f}"

    for i, sh in enumerate(constel.shells):
        row[f"shell_{i + 1}_name"] = sh.name
        row.update({f"shell_{i + 1}_{k}": v for k, v in sh.summary().items()})

    return row


class IncrementalCSVWriter:
    """Writes results incrementally to CSV, one row at a time."""

    def __init__(
        self,
        out_dir: Path,
        config_stem: str,
        mc_mode: bool,
        constellations: List[Constellation],
        requirements: Requirements,
    ):
        self.out_dir = out_dir
        self.mc_mode = mc_mode
        self.fieldnames = _get_fieldnames(mc_mode, constellations, requirements)

        out_dir.mkdir(parents=True, exist_ok=True)
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        self.filepath = out_dir / f"trade_study_results_{config_stem}_{timestamp}.csv"

        # Write header
        with self.filepath.open("w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=self.fieldnames)
            w.writeheader()

        print(f"[main] Incremental CSV: {self.filepath}")

    def append(self, result: ConstellationResult, constel: Constellation) -> None:
        """Append a single result to the CSV."""
        row = _result_to_row(result, constel, self.mc_mode)
        with self.filepath.open("a", newline="") as f:
            w = csv.DictWriter(f, fieldnames=self.fieldnames)
            w.writerow(row)


# ---------------------------- CLI ----------------------------


def _parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="Run Monte Carlo trade study for lunar constellation architectures."
    )
    p.add_argument("config", type=str, help="YAML configuration file")
    p.add_argument("--quiet", action="store_true", help="No effect; accepted so older commands still run")
    return p.parse_args()


def main() -> None:
    args = _parse_args()
    cfg_path = Path(args.config)

    if not cfg_path.is_file():
        raise FileNotFoundError(f"Config not found: {cfg_path}")

    # Load config
    raw_cfg = _load_yaml(cfg_path)

    # Load settings
    mc = MonteCarloSettings.from_yaml_dict(raw_cfg)
    original_mc_enabled = mc.enabled  # Track for CSV output format

    if not mc.enabled:
        print(
            "[main] Monte Carlo disabled in config. Running single deterministic evaluation."
        )
        mc = MonteCarloSettings(
            enabled=True,
            n_samples=1,
            random_seed=42,
            prob_spacecraft_failure=0.0,
            prob_prox_failure=0.0,
            prob_isl_failure=0.0,
            prob_dte_failure=0.0,
            prob_pnt_failure=0.0,
        )

    cov_cfg = CoverageConfig.from_yaml(str(cfg_path))

    # Load constellations
    obj = load_from_yaml_auto(str(cfg_path))
    constellations = obj if isinstance(obj, list) else [obj]
    dte_settings = DteSettings.from_yaml(cfg_path)
    requirements = load_requirements(raw_cfg)
    n_constellations = len(constellations)

    # Compute timesteps and satellite counts for runtime estimate
    n_timesteps = _compute_timesteps(cov_cfg)
    n_sats_approx = sum(len(c) for c in constellations) // max(n_constellations, 1)

    # Print run info
    print("=" * 60)
    print("Lunar Constellation Trade Study")
    print("=" * 60)
    print(f"Config: {cfg_path.name}")
    print(f"Constellations: {n_constellations}")
    print(f"MC samples per constellation: {mc.n_samples}")
    print(f"Timesteps per sample: {n_timesteps}")
    print(f"Avg satellites per constellation: {n_sats_approx}")
    print(
        f"Estimated runtime: {_estimate_runtime(n_constellations, mc.n_samples, n_timesteps, n_sats_approx)}"
    )
    print()
    print(f"Requirements ({raw_cfg['requirements']}):")
    for req in requirements.items:
        print(f"  {req.text}")
    print()
    print(f"MC settings:")
    print(f"  Spacecraft failure prob: {mc.prob_spacecraft_failure:.1%}")
    print("=" * 60)
    print()

    # Initialize SPICE once
    ensure_spice_initialized()

    # Run MC for each constellation
    results: List[ConstellationResult] = []
    start_time = time.time()

    # Set up incremental CSV writer
    outdir = Path("results/main_runs")
    csv_writer = IncrementalCSVWriter(
        out_dir=outdir,
        config_stem=cfg_path.stem,
        mc_mode=original_mc_enabled,
        constellations=constellations,
        requirements=requirements,
    )

    for idx, constel in enumerate(constellations):
        constel_id = constel.identifier
        constel_start = time.time()

        # Use constellation name if available (variants mode), otherwise filename
        this_config_name = constel.name if constel.name else cfg_path.stem

        print(f"\n[{idx + 1}/{n_constellations}] {constel_id}")
        print(f"    Satellites: {len(constel)}")
        for sh in constel.shells:
            print(f"    Shell {sh.name}: {len(sh)} x {sh.spacecraft_id}, {sh.shape}")
            if sh.orbit.has_low_periapsis:
                print(f"    !! WARNING: LOW PERIAPSIS in shell {sh.name}: {sh.orbit.periapsis_alt_km:.1f} km")
        print(f"    Running {mc.n_samples} MC samples...")

        try:
            f_dte_by_sat = compute_dte_visibility_fractions(
                constel, cov_cfg, dte_settings
            )
        except Exception as e:
            raise _evaluation_error("DTE duty factor", constel_id, None, e) from e

        result = run_monte_carlo_for_constellation(
            constel=constel,
            config_name=this_config_name,
            raw_cfg=raw_cfg,
            cfg_path=cfg_path,
            cov_cfg=cov_cfg,
            dte_settings=dte_settings,
            f_dte_by_sat=f_dte_by_sat,
            mc=mc,
            requirements=requirements,
            mc_enabled=original_mc_enabled,
        )

        results.append(result)

        # Save incrementally
        csv_writer.append(result, constel)

        constel_elapsed = time.time() - constel_start

        # Print summary for this constellation
        print(f"\n    Completed in {constel_elapsed:.1f}s")

        # Cost summary
        print(f"\n    === Cost Summary ===")
        print(
            f"    Launches: {result.launches:.2f} (mass-limited: {result.launches_mass_limited:.2f}, volume-limited: {result.launches_volume_limited:.2f}, limiting: {result.limiting_factor})"
        )
        print(f"    Total dry mass:  {result.total_dry_mass_kg:,.0f} kg")
        print(f"    Total prop mass: {result.total_prop_mass_kg:,.0f} kg")
        print(f"    Total wet mass:  {result.total_wet_mass_kg:,.0f} kg")
        print(f"    Total volume:    {result.total_volume_m3:,.1f} m^3")

        # Per-spacecraft breakdown
        print(f"\n    Per-spacecraft breakdown:")
        print(
            f"    {'ID':<10} {'Bus':<8} {'Count':>6} {'Dry kg':>10} {'Prop kg':>10} {'Wet kg':>10} {'Vol m3':>8}"
        )
        print(
            f"    {'-' * 10} {'-' * 8} {'-' * 6} {'-' * 10} {'-' * 10} {'-' * 10} {'-' * 8}"
        )
        for tb in result.spacecraft_budgets:
            print(
                f"    {tb.spacecraft_id:<10} {tb.bus:<8} {tb.count:>6} {tb.dry_mass_kg:>10.1f} {tb.prop_mass_kg:>10.1f} {tb.wet_mass_kg:>10.1f} {tb.volume_m3:>8.2f}"
            )

        # Performance metrics - output depends on mode
        if result.mc_enabled:
            print(f"\n    === Performance Metrics (MC P0/P50/P100 threshold %) ===")
            print(
                f"    User-to-User %>=thr:   P0={result.u2u_pct_p0:5.1f}  P50={result.u2u_pct_p50:5.1f}  P100={result.u2u_pct_p100:5.1f}"
            )
            print(
                f"    User-to-DTE  %>=thr:   P0={result.u2d_pct_p0:5.1f}  P50={result.u2d_pct_p50:5.1f}  P100={result.u2d_pct_p100:5.1f}"
            )
            print(
                f"    DTE trunk    %>=thr:   P0={result.dte_pct_p0:5.1f}  P50={result.dte_pct_p50:5.1f}  P100={result.dte_pct_p100:5.1f}"
            )
            print(
                f"    PNT          %>=thr:   P0={result.pnt_pct_p0:5.1f}  P50={result.pnt_pct_p50:5.1f}  P100={result.pnt_pct_p100:5.1f}"
            )
            print(f"    -------------------------------------------")
            print(f"    Average P50:          {result.avg_p50:5.1f}")
            print(f"\n    === Raw Metrics (Flattened P5/P50/P95) ===")
            print(
                f"    User-to-User (Mbps):   P5={result.u2u_mbps_p5:7.2f}  P50={result.u2u_mbps_p50:7.2f}  P95={result.u2u_mbps_p95:7.2f}  %>=thr={result.u2u_pct_threshold:5.1f}"
            )
            print(
                f"    User-to-DTE  (Mbps):   P5={result.u2d_mbps_p5:7.2f}  P50={result.u2d_mbps_p50:7.2f}  P95={result.u2d_mbps_p95:7.2f}  %>=thr={result.u2d_pct_threshold:5.1f}"
            )
            print(
                f"    DTE trunk    (Mbps):   P5={result.dte_mbps_p5:7.2f}  P50={result.dte_mbps_p50:7.2f}  P95={result.dte_mbps_p95:7.2f}  %>=thr={result.dte_pct_threshold:5.1f}"
            )
            print(
                f"    PNT sigma_2D (m):      P5={result.pnt_m_p5:7.2f}  P50={result.pnt_m_p50:7.2f}  P95={result.pnt_m_p95:7.2f}  %<=thr={result.pnt_pct_threshold:5.1f}"
            )
        else:
            print(f"\n    === Performance Metrics (Deterministic P5/P50/P95) ===")
            print(
                f"    User-to-User (Mbps):   P5={result.u2u_mbps_p5:7.2f}  P50={result.u2u_mbps_p50:7.2f}  P95={result.u2u_mbps_p95:7.2f}  %>=thr={result.u2u_pct_threshold:5.1f}"
            )
            print(
                f"    User-to-DTE  (Mbps):   P5={result.u2d_mbps_p5:7.2f}  P50={result.u2d_mbps_p50:7.2f}  P95={result.u2d_mbps_p95:7.2f}  %>=thr={result.u2d_pct_threshold:5.1f}"
            )
            print(
                f"    DTE trunk    (Mbps):   P5={result.dte_mbps_p5:7.2f}  P50={result.dte_mbps_p50:7.2f}  P95={result.dte_mbps_p95:7.2f}  %>=thr={result.dte_pct_threshold:5.1f}"
            )
            print(
                f"    PNT sigma_2D (m):      P5={result.pnt_m_p5:7.2f}  P50={result.pnt_m_p50:7.2f}  P95={result.pnt_m_p95:7.2f}  %<=thr={result.pnt_pct_threshold:5.1f}"
            )

        print("\n    === Requirements ===")
        for s in result.requirement_scores:
            unit = s.requirement.unit if s.requirement.availability_pct is None else "% of the time"
            got = "" if s.value is None else f"  ({s.value:,.4f} {unit})"
            print(f"    {s.status.upper():<13} {s.requirement.text}{got}")

    elapsed = time.time() - start_time
    print(f"\n[main] Total runtime: {elapsed:.1f} seconds")
    print(f"[main] Results saved incrementally to: {csv_writer.filepath}")

    print("\n[main] Done.")


if __name__ == "__main__":
    main()
