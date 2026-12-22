# monte_carlo.py
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Tuple

import copy
import numpy as np

from constellation import Constellation
from presets import MARS_DUST_BINS, DustCondition


@dataclass
class MonteCarloSettings:
    """Monte Carlo settings loaded from the YAML config."""

    enabled: bool
    n_samples: int
    random_seed: int

    prob_spacecraft_failure: float
    prob_prox_failure: float
    prob_isl_failure: float
    prob_dte_failure: float
    prob_pnt_failure: float

    dust_enabled: bool
    dust_storm_multiplier: float
    dust_percentile: int  # For deterministic runs: which dust bin to use (0-100)

    @classmethod
    def from_yaml_dict(cls, cfg: Dict[str, Any]) -> MonteCarloSettings:
        """Create MonteCarloSettings from the top-level YAML dict.

        Supports two dust schemas:
        - New (preferred): dust.enabled, dust.storm_multiplier, dust.percentile
        - Old (deprecated): dust.prob_global_storm, dust.coverage_fraction
          (converts to enabled=True if prob_global_storm > 0)

        dust.percentile (default 50) is used when mc.enabled=False but dust.enabled=True.
        """
        mc_cfg = cfg["monte_carlo"]
        enabled = bool(mc_cfg["enabled"])
        n_samples = int(mc_cfg["n_samples"])
        random_seed = int(mc_cfg["random_seed"])

        prob_spacecraft_failure = float(mc_cfg["prob_spacecraft_failure"])
        prob_prox_failure = float(mc_cfg["prob_prox_failure"])
        prob_isl_failure = float(mc_cfg["prob_isl_failure"])
        prob_dte_failure = float(mc_cfg["prob_dte_failure"])
        prob_pnt_failure = float(mc_cfg["prob_pnt_failure"])

        dust_cfg = mc_cfg.get("dust", {})

        # Check for new schema first
        if "enabled" in dust_cfg:
            dust_enabled = bool(dust_cfg.get("enabled", False))
            dust_storm_multiplier = float(dust_cfg.get("storm_multiplier", 1.0))
            dust_percentile = int(dust_cfg.get("percentile", 50))
        # Fallback to old schema
        elif "prob_global_storm" in dust_cfg:
            prob_storm = float(dust_cfg.get("prob_global_storm", 0.0))
            dust_enabled = prob_storm > 0.0
            # Convert old prob_global_storm to approximate storm_multiplier
            # Higher prob_global_storm -> higher storm_multiplier
            dust_storm_multiplier = (
                1.0 + prob_storm
            )  # e.g., 0.3 -> 1.3x storm weighting
            dust_percentile = 50
        else:
            dust_enabled = False
            dust_storm_multiplier = 1.0
            dust_percentile = 50

        return cls(
            enabled=enabled,
            n_samples=n_samples,
            random_seed=random_seed,
            prob_spacecraft_failure=prob_spacecraft_failure,
            prob_prox_failure=prob_prox_failure,
            prob_isl_failure=prob_isl_failure,
            prob_dte_failure=prob_dte_failure,
            prob_pnt_failure=prob_pnt_failure,
            dust_enabled=dust_enabled,
            dust_storm_multiplier=dust_storm_multiplier,
            dust_percentile=dust_percentile,
        )


@dataclass
class ScenarioEvents:
    """Random failures and dust conditions for one Monte Carlo realization.

    Failures are tracked per individual satellite (e.g., "SHELL_1_p0_s0"),
    not per spacecraft template. Each satellite and each subsystem has an
    independent probability of failure.
    """

    # Complete satellite failures (all subsystems dead)
    failed_satellites: List[str]

    # Per-subsystem failures (satellite name -> failed)
    failed_prox: List[str]
    failed_isl: List[str]
    failed_dte: List[str]
    failed_pnt: List[str]

    # Dust conditions: shape (n_users, n_timesteps), values index into MARS_DUST_BINS
    dust_conditions: np.ndarray


def adjust_dust_probabilities(
    storm_multiplier: float,
) -> List[Tuple[DustCondition, float]]:
    """Apply storm_multiplier to P95+ bins and renormalize probabilities.

    Args:
        storm_multiplier: Multiplier for severe storm probabilities (>=P95)
                         Default 1.0 = MSL statistics; >1.0 = more conservative

    Returns:
        List of (DustCondition, adjusted_probability) tuples
    """
    adjusted = []
    for d in MARS_DUST_BINS:
        p = d.probability
        # Apply multiplier to severe storm conditions (>=95th percentile)
        if d.label in ("P95", "P99", "P99.7"):
            p *= storm_multiplier
        adjusted.append((d, p))

    # Renormalize so probabilities sum to 1.0
    total = sum(p for _, p in adjusted)
    return [(d, p / total) for d, p in adjusted]


def sample_dust_conditions(
    n_users: int,
    n_timesteps: int,
    storm_multiplier: float,
    rng: np.random.Generator,
) -> np.ndarray:
    """Sample dust conditions per user per timestep.

    Each (user, timestep) gets an independent dust condition sampled from
    the adjusted probability distribution.

    Args:
        n_users: Number of ROI user points
        n_timesteps: Number of simulation timesteps
        storm_multiplier: Multiplier for storm probabilities
        rng: NumPy random number generator

    Returns:
        Array of shape (n_users, n_timesteps) with values 0-6 indexing MARS_DUST_BINS
    """
    adjusted = adjust_dust_probabilities(storm_multiplier)
    conditions = [d for d, _ in adjusted]
    probs = [p for _, p in adjusted]

    # Sample dust bin index for each (user, timestep) combination
    dust_indices = rng.choice(len(conditions), size=(n_users, n_timesteps), p=probs)
    return dust_indices


def percentile_to_dust_bin(percentile: int) -> int:
    """Map a percentile value (0-100) to MARS_DUST_BINS index.

    Bins: P25(0), P50(1), P75(2), P90(3), P95(4), P99(5), P99.7(6)

    Args:
        percentile: Percentile value 0-100

    Returns:
        Index into MARS_DUST_BINS (0-6)
    """
    if percentile <= 25:
        return 0  # P25
    elif percentile <= 50:
        return 1  # P50
    elif percentile <= 75:
        return 2  # P75
    elif percentile <= 90:
        return 3  # P90
    elif percentile <= 95:
        return 4  # P95
    elif percentile <= 99:
        return 5  # P99
    else:
        return 6  # P99.7


def sample_failures_for_satellites(
    satellite_names: List[str],
    n_users: int,
    n_timesteps: int,
    mc: MonteCarloSettings,
    rng: np.random.Generator,
    deterministic_dust: bool = False,
) -> ScenarioEvents:
    """Draw random failures and dust conditions for one MC run.

    Each individual satellite has independent failure probabilities for:
    - Complete spacecraft failure (all subsystems)
    - Proximity comms failure
    - ISL failure
    - DTE failure
    - PNT failure

    Args:
        satellite_names: List of individual satellite names (e.g., "SHELL_1_p0_s0")
        n_users: Number of ROI user points
        n_timesteps: Number of simulation timesteps
        mc: Monte Carlo settings
        rng: NumPy random number generator
        deterministic_dust: If True and dust_enabled, use mc.dust_percentile
            for all users/timesteps instead of sampling

    Returns:
        ScenarioEvents with per-satellite failures and dust conditions
    """
    failed_satellites: List[str] = []
    failed_prox: List[str] = []
    failed_isl: List[str] = []
    failed_dte: List[str] = []
    failed_pnt: List[str] = []

    for sat_name in satellite_names:
        # Complete spacecraft failure - if this happens, skip subsystem checks
        if rng.uniform(0.0, 1.0) < mc.prob_spacecraft_failure:
            failed_satellites.append(sat_name)
            continue

        # Independent subsystem failures
        if rng.uniform(0.0, 1.0) < mc.prob_prox_failure:
            failed_prox.append(sat_name)
        if rng.uniform(0.0, 1.0) < mc.prob_isl_failure:
            failed_isl.append(sat_name)
        if rng.uniform(0.0, 1.0) < mc.prob_dte_failure:
            failed_dte.append(sat_name)
        if rng.uniform(0.0, 1.0) < mc.prob_pnt_failure:
            failed_pnt.append(sat_name)

    # Sample or set dust conditions
    if mc.dust_enabled:
        if deterministic_dust:
            # Use fixed percentile for all users/timesteps
            dust_bin = percentile_to_dust_bin(mc.dust_percentile)
            dust_conditions = np.full((n_users, n_timesteps), dust_bin, dtype=int)
        else:
            # Sample from distribution (MC mode)
            dust_conditions = sample_dust_conditions(
                n_users=n_users,
                n_timesteps=n_timesteps,
                storm_multiplier=mc.dust_storm_multiplier,
                rng=rng,
            )
    else:
        # No dust: all conditions are P25 (clearest bin)
        dust_conditions = np.zeros((n_users, n_timesteps), dtype=int)

    return ScenarioEvents(
        failed_satellites=failed_satellites,
        failed_prox=failed_prox,
        failed_isl=failed_isl,
        failed_dte=failed_dte,
        failed_pnt=failed_pnt,
        dust_conditions=dust_conditions,
    )


def apply_events_to_constellation_and_config(
    constel: Constellation,
    raw_cfg: Dict[str, Any],
    events: ScenarioEvents,
) -> Tuple[Constellation, Dict[str, Any]]:
    """Apply per-satellite failures to a copy of the config.

    Instead of mutating spacecraft templates (which would affect all satellites
    using that spacecraft), we add a `satellite_overrides` dict that downstream
    modules check first.

    Args:
        constel: Constellation object (returned unchanged)
        raw_cfg: Raw YAML config dict
        events: ScenarioEvents with per-satellite failures

    Returns:
        (constel, cfg_copy) where cfg_copy has satellite_overrides added
    """
    cfg_copy: Dict[str, Any] = copy.deepcopy(raw_cfg)

    # Convert lists to sets for O(1) lookup
    failed_sats = set(events.failed_satellites)
    failed_prox = set(events.failed_prox)
    failed_isl = set(events.failed_isl)
    failed_dte = set(events.failed_dte)
    failed_pnt = set(events.failed_pnt)

    # Build per-satellite overrides
    # Only include satellites that have at least one failure
    overrides: Dict[str, Dict[str, str]] = {}

    all_failed_names = failed_sats | failed_prox | failed_isl | failed_dte | failed_pnt

    for sat_name in all_failed_names:
        override: Dict[str, str] = {}

        if sat_name in failed_sats:
            # Complete failure - all subsystems dead
            override["proximity_comms"] = "none"
            override["crosslink_comms"] = "none"
            override["dte_comms"] = "none"
            override["pnt_payload"] = "none"
        else:
            # Individual subsystem failures
            if sat_name in failed_prox:
                override["proximity_comms"] = "none"
            if sat_name in failed_isl:
                override["crosslink_comms"] = "none"
            if sat_name in failed_dte:
                override["dte_comms"] = "none"
            if sat_name in failed_pnt:
                override["pnt_payload"] = "none"

        if override:
            overrides[sat_name] = override

    cfg_copy["satellite_overrides"] = overrides

    return constel, cfg_copy
