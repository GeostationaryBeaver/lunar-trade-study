# dte_performance.py
"""
DTE performance (orbiter -> Earth) -> SPICE-enabled.

Refactored to support both CLI usage and Monte Carlo integration via main.py.

Key features:
- SPICE kernels for Earth position relative to the Moon
- Range and lunar occultation computed from each satellite to Earth's centre
- Supports best_link, per_sat, sum selection rules
- No atmospheric/dust effects (the Moon has no atmosphere)

SPICE setup:
- Kernels loaded once at module import or first use
- Frame: J2000, Aberration: LT+S
"""

from __future__ import annotations

import argparse
import csv
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import math
import numpy as np
import yaml

import spiceypy as sp

from constellation import Constellation, load_from_yaml_auto, resolve_for_dte
from ephemeris import (  # SPICE names are re-exported for widest_path_dte.py and plot/
    INERTIAL_FRAME,
    ensure_spice_initialized,
    get_states,
    satellite_ids,
)
from throughput import estimate_data_rate
from presets import LinkParams
from roi_coverage import CoverageConfig, reject_moved_time_keys

# ---------------------------- Constants ----------------------------

ABERRATION = "LT+S"

# ---------------------------- Data structures ----------------------------


@dataclass
class DteSettings:
    """DTE link settings from YAML. The epoch and time grid come from sim_settings."""

    emin_deg: float
    selection_rule: str  # 'best_link' | 'per_sat' | 'sum'
    losses_db: List[float]
    throughput_threshold_mbps: float

    @classmethod
    def from_yaml(cls, cfg_path: Path) -> "DteSettings":
        raw = yaml.safe_load(Path(cfg_path).read_text()) or {}
        reject_moved_time_keys(raw)
        dte = raw.get("dte_settings") or {}

        emin = float(dte.get("emin_deg", 0.0))
        selection = str(dte.get("selection_rule", "best_link"))
        if selection not in {"best_link", "per_sat", "sum"}:
            raise ValueError(
                "dte_settings.selection_rule must be one of: best_link, per_sat, sum"
            )

        losses_db = [float(x) for x in (dte.get("losses", []) or [])]

        try:
            thr = float(dte["dte_throughput_threshold_mbps"])
        except KeyError:
            raise ValueError("dte_settings.dte_throughput_threshold_mbps is required")

        return cls(emin, selection, losses_db, thr)


@dataclass
class DteMetrics:
    """DTE performance metrics for a constellation."""

    constellation_id: str
    timesteps: int
    sats_with_dte: int
    threshold_mbps: float
    selection_rule: str

    mean_mbps: float
    p5_mbps: float
    p50_mbps: float
    p95_mbps: float
    pct_time_ge_threshold: float

    # Raw samples (Mbps) for MC aggregation - optional
    samples_mbps: Optional[np.ndarray] = None


# ---------------------------- SPICE helpers ----------------------------


def _moon_mean_radius_km() -> float:
    """Get Moon mean radius from SPICE PCK."""
    ensure_spice_initialized()
    radii = sp.bodvrd("MOON", "RADII", 3)[1]
    a, b, c = radii
    return (a * b * c) ** (1.0 / 3.0)


def _earth_positions_km(times_et: np.ndarray) -> np.ndarray:
    """
    Earth's apparent position from the Moon's centre at each time, (T, 3) km in J2000.

    LT+S corrects for the 1.3 s light time and for stellar aberration (about 20
    arcsec). Each satellite's own small aberration (about 1 arcsec) is ignored.
    """
    ensure_spice_initialized()
    pos, _ = sp.spkpos("EARTH", times_et, INERTIAL_FRAME, ABERRATION, "MOON")
    return np.asarray(pos, dtype=float).reshape(-1, 3)


# ---------------------------- Geometry ----------------------------


def _los_mask_spherical(
    r_km: np.ndarray,
    u_earth: np.ndarray,
    body_R_km: float,
    emin_deg: float,
) -> np.ndarray:
    """
    Check line-of-sight to a target so distant that its rays are parallel.

    Only widest_path_dte.py uses this. For the Moon, use earth_visibility_mask.

    Args:
        r_km: (S, 3) satellite positions in the central-body-centered frame
        u_earth: (3,) unit vector central body -> Earth
        body_R_km: central-body (occluder) mean radius
        emin_deg: Minimum elevation angle

    Returns:
        (S,) boolean mask, True where LOS exists
    """
    r_norm = np.linalg.norm(r_km, axis=1)
    r_hat = r_km / np.clip(r_norm[:, None], 1e-9, None)
    cos_alpha = r_hat @ u_earth

    # Planet occultation angle
    sin_theta = np.clip(body_R_km / np.maximum(r_norm, body_R_km + 1e-6), 0.0, 1.0)
    cos_theta = np.sqrt(np.clip(1.0 - sin_theta**2, 0.0, 1.0))

    # Elevation mask
    e = math.radians(max(0.0, emin_deg))
    cos_e, sin_e = math.cos(e), math.sin(e)
    cos_thresh = cos_theta * cos_e - sin_theta * sin_e

    # Earth is hidden when the satellite-to-Earth ray points within (theta + e) of nadir,
    # i.e. angle(-r_hat, u_earth) < theta + e  <=>  cos_alpha < -cos_thresh
    return cos_alpha >= -cos_thresh


def _earth_visibility(
    r_sat_km: np.ndarray, r_earth_km: np.ndarray, body_R_km: float, emin_deg: float
) -> Tuple[np.ndarray, np.ndarray]:
    """
    Earth visibility and range from each satellite.

    Args:
        r_sat_km: (T, N, 3) Moon-centred satellite positions
        r_earth_km: (T, 3) Moon-centred Earth positions
        body_R_km: Moon radius
        emin_deg: how far Earth must be above the Moon's limb, as seen from the
            satellite. Negative values count as 0.

    Returns:
        (visible, range_km), each (T, N). Exactly emin_deg above the limb is visible.
    """
    to_earth = r_earth_km[:, None, :] - r_sat_km
    range_km = np.linalg.norm(to_earth, axis=2)
    r = np.linalg.norm(r_sat_km, axis=2)

    # Angle at the satellite between the Moon's centre and Earth
    cross = np.linalg.norm(np.cross(-r_sat_km, to_earth), axis=2)
    earth_from_nadir = np.arctan2(cross, np.sum(-r_sat_km * to_earth, axis=2))
    limb_from_nadir = np.arcsin(np.minimum(body_R_km / r, 1.0))
    above_limb = earth_from_nadir - limb_from_nadir >= math.radians(max(0.0, emin_deg))

    # The Moon can only block Earth from in front of it, i.e. nearer than the limb
    limb_distance = np.sqrt(np.maximum(r**2 - body_R_km**2, 0.0))
    outside_moon = r > body_R_km
    return outside_moon & (above_limb | (range_km < limb_distance)), range_km


def earth_visibility_mask(
    sats: List[Dict[str, Any]], cov_cfg: CoverageConfig, emin_deg: float
) -> np.ndarray:
    """
    Which satellites can see Earth: (T, N) bool, on the shared time grid.

    Columns follow the order of `sats`. Use dte_settings.emin_deg for `emin_deg` to
    match the DTE results. Whether a satellite has a DTE payload is not considered.
    """
    return _earth_links(sats, cov_cfg, emin_deg)[0]


def _earth_links(
    sats: List[Dict[str, Any]], cov_cfg: CoverageConfig, emin_deg: float
) -> Tuple[np.ndarray, np.ndarray]:
    """(visible, range_km), each (T, N), for satellites on the shared time grid."""
    _, times_et, epoch_et = cov_cfg.time_grid()
    r_km, _ = get_states(sats, times_et, epoch_et=epoch_et)
    return _earth_visibility(
        r_km, _earth_positions_km(times_et), _moon_mean_radius_km(), emin_deg
    )


# ---------------------------- Link budget helpers ----------------------------


def _extra_loss_linear_from_db(losses_db: List[float]) -> float:
    """Convert list of dB losses to linear multiplier."""
    acc = 1.0
    for d in losses_db:
        acc *= 10 ** (d / 10.0)
    return acc


def _copy_with_margin(p: LinkParams, margin_linear: float) -> LinkParams:
    """Create a copy of LinkParams with modified derating factor."""
    return LinkParams(
        wavelength_m=p.wavelength_m,
        tx_power_w=p.tx_power_w,
        tx_effective_aperture_m2=p.tx_effective_aperture_m2,
        rx_effective_aperture_m2=p.rx_effective_aperture_m2,
        derating_factor_linear=margin_linear,
        beams_per_terminal=getattr(p, "beams_per_terminal", 1),
        # RF parameters (may be None for optical)
        noise_temp_K=getattr(p, "noise_temp_K", None),
        required_ebn0_db=getattr(p, "required_ebn0_db", None),
        # Optical parameter (may be None for RF)
        photons_per_bit=getattr(p, "photons_per_bit", None),
    )


# ---------------------------- Core computation ----------------------------


def run_dte_for_constellation(
    constel: Constellation,
    raw_cfg: Dict[str, Any],
    cov_cfg: CoverageConfig,
    dte_settings: DteSettings,
) -> DteMetrics:
    """
    Compute DTE throughput metrics for one constellation.

    Args:
        constel: Constellation object
        raw_cfg: Raw YAML config dict (with spacecraft definitions for failure handling)
        cov_cfg: Simulation settings (epoch and time grid)
        dte_settings: DTE link settings

    Returns:
        DteMetrics dataclass with throughput statistics
    """
    constel_id = constel.identifier

    T = cov_cfg.n_steps

    # Resolve DTE hardware using raw_cfg (handles MC failures via satellite_overrides)
    sats_raw = constel.to_satellite_dicts()

    # Build spacecraft lookup from raw_cfg
    spacecraft_by_id = {}
    for sc in raw_cfg.get("spacecraft", []):
        spacecraft_by_id[sc["id"]] = sc

    # Per-satellite overrides from Monte Carlo failures
    sat_overrides = raw_cfg.get("satellite_overrides", {})

    # Update sat metadata with current spacecraft config, applying overrides
    for sat in sats_raw:
        sat_name = str(sat.get("name", ""))
        sc_id = sat.get("spacecraft_id") or sat.get("meta", {}).get("spacecraft_id")

        # Get base value from spacecraft template
        base_dte = "none"
        if sc_id and sc_id in spacecraft_by_id:
            sc = spacecraft_by_id[sc_id]
            base_dte = sc.get("dte_comms", "none")

        # Apply per-satellite override if present
        override = sat_overrides.get(sat_name, {})
        dte_comms = override.get("dte_comms", base_dte)

        if "meta" not in sat:
            sat["meta"] = {}
        sat["meta"]["dte_comms"] = dte_comms

    resolved = resolve_for_dte(sats_raw, allow_none=True, strict=True)

    # Filter to sats with DTE links
    satellite_ids(sats_raw)  # raises on duplicate names, which the lookups below would merge
    dte_links: Dict[str, List[LinkParams]] = {}
    sats_kept: List[Dict[str, Any]] = []

    for s in resolved:
        sid = str(s.get("name", s.get("sat_id", "")))
        links = s.get("resolved", {}).get("dte_comms", []) or []
        links = [lp for lp in links if hasattr(lp, "wavelength_m")]
        if links:
            dte_links[sid] = links
            sats_kept.append(s)

    S = len(sats_kept)
    sat_ids = satellite_ids(sats_kept)

    # Handle no DTE sats case
    if S == 0:
        return DteMetrics(
            constellation_id=constel_id,
            timesteps=T,
            sats_with_dte=0,
            threshold_mbps=dte_settings.throughput_threshold_mbps,
            selection_rule=dte_settings.selection_rule,
            mean_mbps=0.0,
            p5_mbps=0.0,
            p50_mbps=0.0,
            p95_mbps=0.0,
            pct_time_ge_threshold=0.0,
            samples_mbps=np.zeros(T, dtype=float),
        )

    visible, range_km = _earth_links(sats_kept, cov_cfg, dte_settings.emin_deg)

    # Precompute margin
    extra_loss_lin = _extra_loss_linear_from_db(dte_settings.losses_db)

    # Compute throughput per timestep
    if dte_settings.selection_rule in {"best_link", "sum"}:
        per_step_mbps = np.zeros(T, dtype=float)
    else:  # per_sat
        per_step_mbps = {sid: np.zeros(T, dtype=float) for sid in sat_ids}

    for ti in range(T):
        # Evaluate rate per sat
        per_sat_best: Dict[str, float] = {}
        for sid, links in dte_links.items():
            idx = sat_ids.index(sid)
            if not visible[ti, idx]:
                per_sat_best[sid] = 0.0
                continue

            d_m = float(range_km[ti, idx]) * 1e3
            sat_best = 0.0
            for p in links:
                eff_margin = (
                    float(getattr(p, "derating_factor_linear", 1.0)) * extra_loss_lin
                )
                p_eff = _copy_with_margin(p, eff_margin)
                res = estimate_data_rate(d_m, p_eff)
                sat_best = max(sat_best, float(res.get("data_rate_bps", 0.0)))
            per_sat_best[sid] = sat_best

        # Apply selection rule
        if dte_settings.selection_rule == "best_link":
            per_step_mbps[ti] = (
                max(per_sat_best.values()) / 1e6 if per_sat_best else 0.0
            )
        elif dte_settings.selection_rule == "sum":
            per_step_mbps[ti] = (
                sum(per_sat_best.values()) / 1e6 if per_sat_best else 0.0
            )
        else:  # per_sat
            for sid in sat_ids:
                per_step_mbps[sid][ti] = per_sat_best.get(sid, 0.0) / 1e6

    # Aggregate metrics
    if dte_settings.selection_rule == "per_sat" and S > 0:
        stack = np.stack([per_step_mbps[sid] for sid in sat_ids], axis=0)
        agg = np.sum(stack, axis=0)
    else:
        agg = per_step_mbps if isinstance(per_step_mbps, np.ndarray) else np.zeros(T)

    mean_mbps = float(np.mean(agg)) if agg.size else 0.0
    p5_mbps = float(np.percentile(agg, 5)) if agg.size else 0.0
    p50_mbps = float(np.percentile(agg, 50)) if agg.size else 0.0
    p95_mbps = float(np.percentile(agg, 95)) if agg.size else 0.0
    pct_ge = (
        100.0 * float(np.sum(agg >= dte_settings.throughput_threshold_mbps)) / T
        if T > 0
        else 0.0
    )

    return DteMetrics(
        constellation_id=constel_id,
        timesteps=T,
        sats_with_dte=S,
        threshold_mbps=dte_settings.throughput_threshold_mbps,
        selection_rule=dte_settings.selection_rule,
        mean_mbps=mean_mbps,
        p5_mbps=p5_mbps,
        p50_mbps=p50_mbps,
        p95_mbps=p95_mbps,
        pct_time_ge_threshold=pct_ge,
        samples_mbps=agg.copy(),
    )


def compute_dte_visibility_fractions(config_path: str) -> Dict[str, float]:
    """
    Compute DTE visibility fractions for power calculations.

    Returns:
        {sat_id: fraction_of_time_visible_to_earth}
    """
    cfg_path = Path(config_path)
    cov_cfg = CoverageConfig.from_yaml(str(cfg_path))
    dte_settings = DteSettings.from_yaml(cfg_path)

    # Load constellation
    constellations = load_from_yaml_auto(cfg_path)
    if not isinstance(constellations, list):
        constellations = [constellations]
    constel = constellations[0]

    # Resolve DTE hardware
    sats_all = constel.to_satellite_dicts()
    resolved = resolve_for_dte(sats_all, allow_none=True, strict=True)

    sats_kept = []
    for s in resolved:
        links = s.get("resolved", {}).get("dte_comms", []) or []
        links = [lp for lp in links if hasattr(lp, "wavelength_m")]
        if links:
            sats_kept.append(s)

    if not sats_kept:
        return {}

    visible = earth_visibility_mask(sats_kept, cov_cfg, dte_settings.emin_deg)
    return dict(zip(satellite_ids(sats_kept), visible.mean(axis=0).tolist()))


# ---------------------------- CSV output ----------------------------


def _save_metrics_csv(out_path: Path, rows: List[DteMetrics], config_name: str) -> None:
    """Write metrics CSV with timestamp in filename."""
    if not rows:
        return

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    final = (
        out_path.parent / f"{out_path.stem}_{config_name}_{timestamp}{out_path.suffix}"
    )

    fieldnames = [
        "constellation_id",
        "timesteps",
        "sats_with_dte",
        "threshold_mbps",
        "selection_rule",
        "mean_mbps",
        "p50_mbps",
        "p95_mbps",
        "pct_time_ge_threshold",
    ]

    with final.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        for r in rows:
            w.writerow(
                {
                    "constellation_id": r.constellation_id,
                    "timesteps": r.timesteps,
                    "sats_with_dte": r.sats_with_dte,
                    "threshold_mbps": r.threshold_mbps,
                    "selection_rule": r.selection_rule,
                    "mean_mbps": r.mean_mbps,
                    "p50_mbps": r.p50_mbps,
                    "p95_mbps": r.p95_mbps,
                    "pct_time_ge_threshold": r.pct_time_ge_threshold,
                }
            )

    print(f"[dte] Wrote metrics CSV: {final}")


# ---------------------------- CLI ----------------------------


def _parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="DTE downlink performance -ÃƒÆ’Ã¢â‚¬Å¡Ãƒâ€šÃ‚Â SPICE-enabled"
    )
    p.add_argument("config", type=str, help="YAML with constellation + dte_settings")
    p.add_argument("--save-csv", action="store_true")
    return p.parse_args()


def main() -> None:
    args = _parse_args()
    cfg_path = Path(args.config)

    if not cfg_path.is_file():
        raise FileNotFoundError(f"Config file not found: {cfg_path}")

    # Load settings
    cov_cfg = CoverageConfig.from_yaml(str(cfg_path))
    dte_settings = DteSettings.from_yaml(cfg_path)

    # Initialize SPICE
    ensure_spice_initialized()
    print("[dte] SPICE kernels loaded")
    print(
        f"[dte] epoch={cov_cfg.epoch} UTC, duration={cov_cfg.duration_lunar_days:.3f} lunar days, step={cov_cfg.step_s:g} s"
    )
    print(
        f"[dte] threshold={dte_settings.throughput_threshold_mbps:.0f} Mbps, rule={dte_settings.selection_rule}"
    )

    # Load config
    with cfg_path.open("r") as f:
        raw_cfg = yaml.safe_load(f) or {}

    # Load constellation(s)
    constellations = load_from_yaml_auto(cfg_path)
    if not isinstance(constellations, list):
        constellations = [constellations]

    print(f"[dte] Evaluating {len(constellations)} constellation(s)")

    rows: List[DteMetrics] = []

    for constel in constellations:
        metrics = run_dte_for_constellation(
            constel=constel,
            raw_cfg=raw_cfg,
            cov_cfg=cov_cfg,
            dte_settings=dte_settings,
        )

        print(f"\n=== DTE throughput for {metrics.constellation_id} ===")
        print(
            f"  Sats with DTE: {metrics.sats_with_dte}   Timesteps: {metrics.timesteps}"
        )
        print(
            f"  mean={metrics.mean_mbps:7.2f}  p50={metrics.p50_mbps:7.2f}  p95={metrics.p95_mbps:7.2f} Mbps"
        )
        print(
            f"  % time >={metrics.threshold_mbps:.0f} Mbps: {metrics.pct_time_ge_threshold:.2f}%"
        )

        rows.append(metrics)

    if args.save_csv:
        outdir = Path("results/dte_runs")
        outdir.mkdir(parents=True, exist_ok=True)
        out = outdir / "dte_metrics.csv"
        _save_metrics_csv(out, rows, cfg_path.stem)

    print("\n[dte] Done.")


if __name__ == "__main__":
    main()
