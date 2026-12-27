# dte_performance.py
"""
DTE performance (orbiter -> Earth) -> SPICE-enabled.

Refactored to support both CLI usage and Monte Carlo integration via main.py.

Key features:
- SPICE kernels for Earth position relative to the Moon
- Lunar spherical horizon occultation check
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
from orbit_utils import create_orbit
from throughput import estimate_data_rate
from presets import LinkParams
from constants import LUNAR_DAY_SECONDS

# ---------------------------- Constants ----------------------------

INERTIAL_FRAME = "J2000"
ABERRATION = "LT+S"

# Module-level flag to track SPICE initialization
_SPICE_INITIALIZED = False

# SPICE kernel configuration
SPICE_DIR = Path("spice")
SPICE_KERNELS = {
    "naif0012.tls": "https://naif.jpl.nasa.gov/pub/naif/generic_kernels/lsk/naif0012.tls",
    "pck00011.tpc": "https://naif.jpl.nasa.gov/pub/naif/generic_kernels/pck/pck00011.tpc",
    "de440s.bsp": "https://naif.jpl.nasa.gov/pub/naif/generic_kernels/spk/planets/de440s.bsp",
}


# ---------------------------- Data structures ----------------------------


@dataclass
class DteSettings:
    """DTE simulation settings from YAML."""

    epoch_iso_utc: str
    duration_lunar_days: float
    steps_lunar_days: float
    emin_deg: float
    selection_rule: str  # 'best_link' | 'per_sat' | 'sum'
    losses_db: List[float]
    throughput_threshold_mbps: float

    @classmethod
    def from_yaml(cls, cfg_path: Path) -> "DteSettings":
        raw = yaml.safe_load(Path(cfg_path).read_text()) or {}
        dte = raw.get("dte_settings") or {}

        epoch = dte.get("epoch")
        if not epoch:
            raise ValueError("dte_settings.epoch (UTC) is required in YAML")

        try:
            duration_lunar_days = float(dte["duration_lunar_days"])
            steps_lunar_days = float(dte["steps_lunar_days"])
        except KeyError as e:
            raise ValueError(f"Missing required dte_settings key: {e}")

        if duration_lunar_days <= 0 or steps_lunar_days <= 0:
            raise ValueError(
                "dte_settings.duration_lunar_days and steps_lunar_days must be > 0"
            )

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

        return cls(
            epoch, duration_lunar_days, steps_lunar_days, emin, selection, losses_db, thr
        )

    @property
    def duration_s(self) -> float:
        return self.duration_lunar_days * LUNAR_DAY_SECONDS

    @property
    def step_s(self) -> float:
        return self.steps_lunar_days * LUNAR_DAY_SECONDS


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


def _download_kernel(name: str, url: str, dest: Path) -> None:
    """Download a SPICE kernel from NAIF if not present."""
    import urllib.request
    import sys

    if dest.exists():
        return

    print(f"[dte] Downloading SPICE kernel: {name} (first run only)")
    dest.parent.mkdir(parents=True, exist_ok=True)

    try:
        with urllib.request.urlopen(url, timeout=120) as response:
            total_size = response.getheader("Content-Length")
            total_size = int(total_size) if total_size else None

            downloaded = 0
            chunk_size = 64 * 1024  # 64 KB chunks

            with open(dest, "wb") as f:
                while True:
                    chunk = response.read(chunk_size)
                    if not chunk:
                        break
                    f.write(chunk)
                    downloaded += len(chunk)

                    if total_size:
                        pct = 100 * downloaded / total_size
                        mb_down = downloaded / (1024 * 1024)
                        mb_total = total_size / (1024 * 1024)
                        sys.stdout.write(
                            f"\r[dte]   {mb_down:.1f}/{mb_total:.1f} MB ({pct:.0f}%)"
                        )
                        sys.stdout.flush()

            if total_size:
                print()  # Newline after progress
        print(f"[dte] Saved: {dest}")
    except Exception as e:
        # Clean up partial download
        if dest.exists():
            dest.unlink()
        raise RuntimeError(f"Failed to download {name} from {url}: {e}")


def ensure_spice_initialized() -> None:
    """Load SPICE kernels, downloading from NAIF if not present."""
    global _SPICE_INITIALIZED
    if _SPICE_INITIALIZED:
        return

    # Download any missing kernels
    for name, url in SPICE_KERNELS.items():
        dest = SPICE_DIR / name
        _download_kernel(name, url, dest)

    # Load kernels
    try:
        sp.furnsh(str(SPICE_DIR / "naif0012.tls"))  # Leapseconds
        sp.furnsh(str(SPICE_DIR / "pck00011.tpc"))  # Planetary constants
        sp.furnsh(str(SPICE_DIR / "de440s.bsp"))  # Ephemeris
        _SPICE_INITIALIZED = True
    except Exception as e:
        raise RuntimeError(f"Failed to load SPICE kernels: {e}")


def _moon_mean_radius_km() -> float:
    """Get Moon mean radius from SPICE PCK."""
    ensure_spice_initialized()
    radii = sp.bodvrd("MOON", "RADII", 3)[1]
    a, b, c = radii
    return (a * b * c) ** (1.0 / 3.0)


def _earth_direction_and_range_from_moon(et: float) -> Tuple[np.ndarray, float]:
    """
    Get unit vector Moon -> Earth and range in km at epoch ET.

    Returns:
        (u_earth, dist_km): unit vector and distance
    """
    ensure_spice_initialized()
    state, _lt = sp.spkezr("EARTH", et, INERTIAL_FRAME, ABERRATION, "MOON")
    vec_km = np.array(state[:3], dtype=float)
    dist_km = float(np.linalg.norm(vec_km))
    return vec_km / dist_km, dist_km


# ---------------------------- Geometry ----------------------------


def _los_mask_spherical(
    r_km: np.ndarray,
    u_earth: np.ndarray,
    body_R_km: float,
    emin_deg: float,
) -> np.ndarray:
    """
    Check line-of-sight to Earth for satellites.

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


# ---------------------------- Propagation ----------------------------


def _time_grid_et(
    epoch_iso_utc: str, duration_s: float, step_s: float
) -> Tuple[np.ndarray, np.ndarray]:
    """
    Create time grids for propagation.

    Returns:
        (rel_times_s, times_et): relative seconds and SPICE ET
    """
    from astropy.time import Time, TimeDelta

    ensure_spice_initialized()

    T = int(math.floor(duration_s / step_s)) + 1
    rel_times_s = np.arange(T) * step_s

    epoch = Time(epoch_iso_utc, format="isot", scale="utc")
    et0 = sp.utc2et(epoch.isot)
    times_et = et0 + rel_times_s.astype(float)

    return rel_times_s, times_et


def _propagate_positions_km(
    sats: List[Dict[str, Any]], times_s: np.ndarray
) -> Tuple[np.ndarray, List[str]]:
    """
    Propagate satellite positions.

    Returns:
        (R, sat_ids): R is (S, T, 3) positions in km
    """
    from astropy.time import TimeDelta

    T = len(times_s)
    R = np.zeros((len(sats), T, 3), dtype=float)
    ids: List[str] = []

    for i, s in enumerate(sats):
        orb = create_orbit(s)
        for k, dt in enumerate(times_s):
            st = orb.propagate(TimeDelta(dt, format="sec"))
            R[i, k, :] = st.r.to("km").value
        ids.append(str(s.get("name", s.get("sat_id", f"sat{i}"))))

    return R, ids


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
    dte_settings: DteSettings,
) -> DteMetrics:
    """
    Compute DTE throughput metrics for one constellation.

    Args:
        constel: Constellation object
        raw_cfg: Raw YAML config dict (with spacecraft definitions for failure handling)
        dte_settings: DTE simulation settings

    Returns:
        DteMetrics dataclass with throughput statistics
    """
    constel_id = constel.identifier

    # Get Moon radius
    moon_R_km = _moon_mean_radius_km()

    # Time grid
    rel_times_s, times_et = _time_grid_et(
        dte_settings.epoch_iso_utc,
        dte_settings.duration_s,
        dte_settings.step_s,
    )
    T = len(times_et)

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

    # Propagate positions
    R_km, sat_ids = _propagate_positions_km(sats_kept, rel_times_s)

    # Precompute margin
    extra_loss_lin = _extra_loss_linear_from_db(dte_settings.losses_db)

    # Compute throughput per timestep
    if dte_settings.selection_rule in {"best_link", "sum"}:
        per_step_mbps = np.zeros(T, dtype=float)
    else:  # per_sat
        per_step_mbps = {sid: np.zeros(T, dtype=float) for sid in sat_ids}

    for ti, et in enumerate(times_et):
        u_e, dist_km = _earth_direction_and_range_from_moon(et)
        los = _los_mask_spherical(R_km[:, ti, :], u_e, moon_R_km, dte_settings.emin_deg)
        d_m = dist_km * 1e3

        # Evaluate rate per sat
        per_sat_best: Dict[str, float] = {}
        for sid, links in dte_links.items():
            idx = sat_ids.index(sid)
            if not los[idx]:
                per_sat_best[sid] = 0.0
                continue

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
    dte_settings = DteSettings.from_yaml(cfg_path)

    # Load constellation
    constellations = load_from_yaml_auto(cfg_path)
    if not isinstance(constellations, list):
        constellations = [constellations]
    constel = constellations[0]

    moon_R_km = _moon_mean_radius_km()

    # Time grid
    rel_times_s, times_et = _time_grid_et(
        dte_settings.epoch_iso_utc,
        dte_settings.duration_s,
        dte_settings.step_s,
    )
    T = len(times_et)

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

    # Propagate
    R_km, sat_ids = _propagate_positions_km(sats_kept, rel_times_s)
    S = len(sat_ids)

    # Compute visibility
    los_time = np.zeros((S, T), dtype=bool)
    for ti, et in enumerate(times_et):
        u_e, _ = _earth_direction_and_range_from_moon(et)
        los = _los_mask_spherical(R_km[:, ti, :], u_e, moon_R_km, dte_settings.emin_deg)
        los_time[:, ti] = los

    return {sat_ids[i]: float(los_time[i].sum() / T) for i in range(S)}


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
    dte_settings = DteSettings.from_yaml(cfg_path)

    # Initialize SPICE
    ensure_spice_initialized()
    print("[dte] SPICE kernels loaded")
    print(
        f"[dte] epoch={dte_settings.epoch_iso_utc}, duration={dte_settings.duration_lunar_days:.3f} lunar days"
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
