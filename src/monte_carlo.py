# monte_carlo.py
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Tuple

import copy
import numpy as np

from constellation import Constellation, reject_enabled_dust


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

    @classmethod
    def from_yaml_dict(cls, cfg: Dict[str, Any]) -> MonteCarloSettings:
        """Create MonteCarloSettings from the top-level YAML dict.

        Raises ValueError if a leftover ``dust`` block is still enabled. A disabled
        block is ignored.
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

        reject_enabled_dust(cfg)

        return cls(
            enabled=enabled,
            n_samples=n_samples,
            random_seed=random_seed,
            prob_spacecraft_failure=prob_spacecraft_failure,
            prob_prox_failure=prob_prox_failure,
            prob_isl_failure=prob_isl_failure,
            prob_dte_failure=prob_dte_failure,
            prob_pnt_failure=prob_pnt_failure,
        )


@dataclass
class ScenarioEvents:
    """Random failures for one Monte Carlo realization.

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


def sample_failures_for_satellites(
    satellite_names: List[str],
    mc: MonteCarloSettings,
    rng: np.random.Generator,
) -> ScenarioEvents:
    """Draw random failures for one MC run.

    Each individual satellite has independent failure probabilities for:
    - Complete spacecraft failure (all subsystems)
    - Proximity comms failure
    - ISL failure
    - DTE failure
    - PNT failure

    Args:
        satellite_names: List of individual satellite names (e.g., "SHELL_1_p0_s0")
        mc: Monte Carlo settings
        rng: NumPy random number generator

    Returns:
        ScenarioEvents with per-satellite failures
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

    return ScenarioEvents(
        failed_satellites=failed_satellites,
        failed_prox=failed_prox,
        failed_isl=failed_isl,
        failed_dte=failed_dte,
        failed_pnt=failed_pnt,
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
