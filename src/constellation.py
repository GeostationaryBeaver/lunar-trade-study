"""
Constellation modeling and YAML parsing utilities.

This module defines simple dataclasses and helpers to describe satellite
constellations, expand them into per-satellite parameter dictionaries, and
optionally resolve hardware selections via preset catalogs.

Main components
- Shell: orbital shell specification (altitude, eccentricity, inclination,
  planes, satellites per plane, phasing F, RAAN/argument of perigee/true anomaly).
  Provides to_satellite_dicts() to synthesize evenly spaced satellites across
  planes and within planes using Walker-like phasing.
- Spacecraft: catalog entry keyed by an id with optional name and metadata; its
  metadata is merged into satellites that reference the id.
- Constellation: collection of shells with an optional spacecraft catalog.
  - identifier: stable label combining used spacecraft ids/names and shell
    altitudes (e.g., "SAT_1+SAT_2__alts_500-1200").
  - to_satellite_dicts(): flattens shells into per-satellite dicts and merges
    catalog metadata; preserves original fields under each satellite.
  - __len__(): returns the total satellite count across all shells.

YAML helpers
- load_yaml(path): safe load of a YAML file into a dict.
- parse_constellation_from_yaml(cfg): build a single constellation from a
  config with 'shells' and optional 'spacecraft' entries.
- iter_constellations_from_yaml_sweep(cfg): enumerate a parameter sweep where
  scalar fields may be provided as lists; yields one Constellation per combo.
- load_from_yaml_auto(path): select between 'manual' and 'sweep' modes based on
  cfg['mode'].

Hardware resolution
- resolve_hardware_for_sats(...): expand subsystem selections (bus, proximity
  comms, crosslink comms, DTE comms, PNT payload, science instruments) into
  concrete objects using preset dictionaries imported from presets.py. Behavior
  is configurable via allow_none and strict.
- Convenience wrappers: resolve_for_proximity, resolve_for_pnt,
  resolve_for_dte, resolve_for_crosslink.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from itertools import product
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Union, Iterable

import yaml


@dataclass(frozen=True)
class Shell:
    name: str
    altitude_km: float
    eccentricity: float
    inclination_deg: float
    raan_deg: float = 0.0
    arg_perigee_deg: float = 0.0
    true_anomaly_deg: float = 0.0
    planes: int = 1
    sats_per_plane: int = 1
    F: int = 0
    longitude_cluster_deg: Optional[float] = None  # For regional clustering
    meta: Dict[str, Any] = field(default_factory=dict)
    spacecraft_id: Optional[str] = None
    spacecraft_ids: Optional[List[str]] = None

    def to_satellite_dicts(self, group_id: int) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        P, S, Fp = self.planes, self.sats_per_plane, self.F
        cycle_ids = (
            list(self.spacecraft_ids) if isinstance(self.spacecraft_ids, list) else []
        )

        # Check if using longitude clustering (for regional coverage)
        use_clustering = self.longitude_cluster_deg is not None and P == 1 and S >= 2

        for k in range(P):
            raan_k = (self.raan_deg + (360.0 / P) * k) % 360.0
            for j in range(S):
                if use_clustering:
                    # Cluster satellites within longitude_cluster_deg, centered on raan_deg
                    # For S sats: spread evenly across cluster
                    if S == 1:
                        offset = 0.0
                    else:
                        # Offsets from -cluster/2 to +cluster/2
                        offset = (
                            -self.longitude_cluster_deg / 2
                            + (self.longitude_cluster_deg / (S - 1)) * j
                        )
                    nu_js = (self.true_anomaly_deg + offset) % 360.0
                else:
                    # Standard Walker phasing
                    nu_js = (
                        self.true_anomaly_deg + (360.0 * j / S + (360.0 * Fp / P) * k)
                    ) % 360.0

                sc_id = self.spacecraft_id
                if not sc_id and cycle_ids:
                    sc_id = cycle_ids[(k * S + j) % len(cycle_ids)]
                sat = {
                    "name": f"{self.name}_p{k}_s{j}",
                    "shell_name": self.name,
                    "group_id": group_id,
                    "altitude_km": float(self.altitude_km),
                    "eccentricity": float(self.eccentricity),
                    "inclination_deg": float(self.inclination_deg),
                    "raan_deg": float(raan_k),
                    "arg_perigee_deg": float(self.arg_perigee_deg),
                    "true_anomaly_deg": float(nu_js),
                    "plane_index": k,
                    "sat_index": j,
                }
                if sc_id:
                    sat["spacecraft_id"] = sc_id
                if self.meta:
                    sat["meta"] = self.meta
                out.append(sat)
        return out


@dataclass(frozen=True)
class Spacecraft:
    id: str
    name: Optional[str] = None
    meta: Dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Constellation:
    shells: List[Shell]
    spacecraft_catalog: List[Spacecraft] = field(default_factory=list)
    name: Optional[str] = None  # Optional name for variants mode

    @property
    def identifier(self) -> str:
        """
        Generate a unique, human-readable identifier for the constellation.

        Format per shell: {alt}km_e{ecc}_{inc}deg_R{raan}_{planes}x{spp}F{F}_{spacecraft}
        Full format: S1(...)_S2(...)_S3(...)

        Example:
        S1(500km_e0.001_68deg_R0_4x6F1_SAT1)_S2(4000km_e0.001_68deg_R0_3x3F1_SAT2)
        """
        parts = []
        for i, sh in enumerate(self.shells):
            shell_num = i + 1

            # Format altitude (keep decimals if present, otherwise integer)
            alt = sh.altitude_km
            if alt == int(alt):
                alt_str = f"{int(alt)}km"
            else:
                alt_str = f"{alt}km"

            # Format eccentricity
            ecc_str = f"e{sh.eccentricity}"

            # Format inclination (keep decimals if present, otherwise integer)
            inc = sh.inclination_deg
            if inc == int(inc):
                inc_str = f"{int(inc)}deg"
            else:
                inc_str = f"{inc}deg"

            # Format RAAN (keep decimals if present, otherwise integer)
            raan = sh.raan_deg
            if raan == int(raan):
                raan_str = f"R{int(raan)}"
            else:
                raan_str = f"R{raan}"

            # Format Walker-style: planes x sats_per_plane, F
            walker_str = f"{sh.planes}x{sh.sats_per_plane}F{sh.F}"

            # Add cluster suffix if using longitude clustering
            if sh.longitude_cluster_deg is not None:
                cluster = sh.longitude_cluster_deg
                if cluster == int(cluster):
                    walker_str += f"C{int(cluster)}"
                else:
                    walker_str += f"C{cluster}"

            # Spacecraft ID
            sc_id = sh.spacecraft_id or "none"

            shell_str = f"S{shell_num}({alt_str}_{ecc_str}_{inc_str}_{raan_str}_{walker_str}_{sc_id})"
            parts.append(shell_str)

        return "_".join(parts)

    def to_satellite_dicts(self) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        for gid, sh in enumerate(self.shells):
            out.extend(sh.to_satellite_dicts(group_id=gid))
        id_str = self.identifier

        sc_meta: Dict[str, Dict[str, Any]] = {}
        for sc in self.spacecraft_catalog or []:
            m = dict(sc.meta) if sc.meta else {}
            if "science_instruments" in m:
                m = {k: v for k, v in m.items() if k != "science_instruments"}
            sc_meta[sc.id] = m

        for d in out:
            d["constellation"] = id_str
            if "meta" not in d or not isinstance(d["meta"], dict):
                d["meta"] = {}
            sc_id = d.get("spacecraft_id")
            if sc_id:
                d["meta"].setdefault("spacecraft_id", sc_id)
                if sc_id in sc_meta:
                    merged = {**sc_meta[sc_id], **d["meta"]}
                    d["meta"] = merged
        return out

    def __len__(self) -> int:
        return sum(sh.planes * sh.sats_per_plane for sh in self.shells)


def _as_list(v: Any) -> List[Any]:
    return v if isinstance(v, list) else [v]


def _normalize_shell_dict(d: Dict[str, Any]) -> Dict[str, Any]:
    dd = dict(d)
    if "altitude_km" not in dd:
        raise ValueError("Shell must define altitude_km (+/-eccentricity).")
    dd["altitude_km"] = float(dd["altitude_km"])
    dd["eccentricity"] = float(dd.get("eccentricity", 0.0))
    return dd


def _shell_from_scalar_dict(d: Dict[str, Any]) -> Shell:
    dd = _normalize_shell_dict(d)
    name = str(dd.get("name", "Shell"))
    altitude_km = float(dd["altitude_km"])
    e = float(dd.get("eccentricity", 0.0))
    inc = float(dd["inclination_deg"])
    raan = float(dd.get("raan_deg", 0.0))
    argp = float(dd.get("arg_perigee_deg", 0.0))
    nu = float(dd.get("true_anomaly_deg", 0.0))
    planes = int(dd.get("planes", 1))
    spp = int(dd.get("sats_per_plane", 1))
    F = int(dd.get("F", 0))
    spacecraft_id = dd.get("spacecraft_id")
    spacecraft_ids = dd.get("spacecraft_ids")

    meta_keys = set(dd.keys()) - {
        "name",
        "altitude_km",
        "eccentricity",
        "inclination_deg",
        "raan_deg",
        "arg_perigee_deg",
        "true_anomaly_deg",
        "planes",
        "sats_per_plane",
        "F",
        "spacecraft_id",
        "spacecraft_ids",
    }
    meta = {k: dd[k] for k in meta_keys}

    return Shell(
        name=name,
        altitude_km=altitude_km,
        eccentricity=e,
        inclination_deg=inc,
        raan_deg=raan,
        arg_perigee_deg=argp,
        true_anomaly_deg=nu,
        planes=planes,
        sats_per_plane=spp,
        F=F,
        longitude_cluster_deg=float(dd["longitude_cluster_deg"])
        if dd.get("longitude_cluster_deg") is not None
        else None,
        meta=meta,
        spacecraft_id=str(spacecraft_id) if spacecraft_id is not None else None,
        spacecraft_ids=list(spacecraft_ids)
        if isinstance(spacecraft_ids, list)
        else None,
    )


def _enumerate_shell_options(sh_dict: Dict[str, Any]) -> List[Shell]:
    name_list = _as_list(sh_dict.get("name", "Shell"))
    inc_list = _as_list(sh_dict.get("inclination_deg", 0.0))
    planes_list = _as_list(sh_dict.get("planes", 1))
    spp_list = _as_list(sh_dict.get("sats_per_plane", 1))
    F_list = _as_list(sh_dict.get("F", 0))
    raan_base_list = _as_list(sh_dict.get("raan_deg", 0.0))
    argp_list = _as_list(sh_dict.get("arg_perigee_deg", 0.0))
    nu_base_list = _as_list(sh_dict.get("true_anomaly_deg", 0.0))
    alt_list = _as_list(sh_dict["altitude_km"])
    e_list = _as_list(sh_dict.get("eccentricity", 0.0))

    # sweep spacecraft bindings like other fields
    sc_id_values = sh_dict.get("spacecraft_id", None)
    sc_id_list = _as_list(sc_id_values) if sc_id_values is not None else [None]
    sc_ids_values = sh_dict.get("spacecraft_ids", None)
    sc_ids_list = _as_list(sc_ids_values) if sc_ids_values is not None else [None]

    # longitude clustering for regional coverage
    cluster_values = sh_dict.get("longitude_cluster_deg", None)
    cluster_list = _as_list(cluster_values) if cluster_values is not None else [None]

    shells: List[Shell] = []
    for (
        name,
        alt,
        e,
        inc,
        P,
        S,
        Fv,
        raan0,
        argp,
        nu0,
        sc_id,
        sc_ids,
        cluster,
    ) in product(
        name_list,
        alt_list,
        e_list,
        inc_list,
        planes_list,
        spp_list,
        F_list,
        raan_base_list,
        argp_list,
        nu_base_list,
        sc_id_list,
        sc_ids_list,
        cluster_list,
    ):
        shells.append(
            Shell(
                name=str(name),
                altitude_km=float(alt),
                eccentricity=float(e),
                inclination_deg=float(inc),
                raan_deg=float(raan0),
                arg_perigee_deg=float(argp),
                true_anomaly_deg=float(nu0),
                planes=int(P),
                sats_per_plane=int(S),
                F=int(Fv),
                longitude_cluster_deg=float(cluster) if cluster is not None else None,
                spacecraft_id=str(sc_id) if sc_id is not None else None,
                spacecraft_ids=list(sc_ids) if isinstance(sc_ids, list) else None,
            )
        )
    return shells


def load_yaml(path: Union[str, Path]) -> Dict[str, Any]:
    with open(Path(path), "r") as f:
        return yaml.safe_load(f) or {}


def reject_enabled_dust(cfg: Dict[str, Any]) -> None:
    """Fail loudly if a config still asks for the removed Mars dust model.

    Covers both schemas the model used: ``enabled`` and the older
    ``prob_global_storm``. A disabled or empty block is ignored. Called by
    load_from_yaml_auto so that every CLI that takes a config checks it.
    """
    dust_cfg = (cfg.get("monte_carlo") or {}).get("dust")
    if not dust_cfg:
        return
    if not isinstance(dust_cfg, dict):
        enabled = True
    elif "enabled" in dust_cfg:
        enabled = bool(dust_cfg["enabled"])
    else:
        enabled = float(dust_cfg.get("prob_global_storm") or 0.0) > 0.0
    if enabled:
        raise ValueError(
            "monte_carlo.dust is enabled, but the Mars dust model has been removed "
            "(the Moon has no atmosphere). Delete the dust block or set "
            "dust.enabled: false."
        )


def check_crosslink_terminals(cfg: Dict[str, Any]) -> None:
    """Raise if a spacecraft with an ISL payload has an unusable terminal count.

    The count may be left out, which means the default in power.py. It is ignored
    for spacecraft without an ISL payload.
    """
    for sc in cfg.get("spacecraft") or []:
        if (sc.get("crosslink_comms") or "none") == "none":
            continue
        n = sc.get("crosslink_terminals", 0)
        if not isinstance(n, int) or isinstance(n, bool) or n < 0:
            raise ValueError(
                f"Spacecraft {sc.get('id')!r}: crosslink_terminals must be a whole "
                f"number >= 0, got {n!r}."
            )


def _parse_spacecraft_list(cfg: Dict[str, Any]) -> List[Spacecraft]:
    out: List[Spacecraft] = []
    for s in cfg.get("spacecraft", []) or []:
        sid = s.get("id")
        if not sid:
            raise ValueError("Every spacecraft entry must have an 'id'.")
        meta = {
            k: v for k, v in s.items() if k not in ("id", "name", "science_instruments")
        }
        out.append(
            Spacecraft(
                id=str(sid),
                name=str(s.get("name")) if s.get("name") is not None else None,
                meta=meta,
            )
        )
    return out


def _has_compatible_crosslinks(sc_id_combo: tuple, catalog: List[Spacecraft]) -> bool:
    """
    Check if all spacecraft in a combination have compatible crosslink types.

    Returns True if all spacecraft use the same crosslink_comms type (or none).
    Returns False if there's a mismatch (e.g., ka_band and optical).
    """
    # Build lookup from catalog
    sc_meta = {sc.id: sc.meta for sc in catalog}

    crosslink_types = set()
    for sc_id in sc_id_combo:
        if sc_id is None:
            continue
        meta = sc_meta.get(sc_id, {})
        crosslink = meta.get("crosslink_comms", "none")
        if crosslink and crosslink != "none":
            crosslink_types.add(crosslink)

    # Compatible if all same type (or all none)
    return len(crosslink_types) <= 1


def parse_constellation_from_yaml(cfg: Dict[str, Any]) -> Constellation:
    shells_cfg = cfg.get("shells", [])
    if not isinstance(shells_cfg, list) or not shells_cfg:
        raise ValueError("YAML must contain a non-empty list under 'shells'.")
    shells: List[Shell] = []
    for sh in shells_cfg:
        if not isinstance(sh, dict):
            raise ValueError("Each shell entry must be a mapping/object.")
        sh = {k: v for k, v in sh.items() if k != "spacecraft"}
        shells.append(_shell_from_scalar_dict(sh))
    catalog = _parse_spacecraft_list(cfg)
    return Constellation(shells=list(shells), spacecraft_catalog=list(catalog))


def iter_constellations_from_yaml_sweep(cfg: Dict[str, Any]) -> Iterator[Constellation]:
    shells_cfg = cfg.get("shells", [])
    if not isinstance(shells_cfg, list) or not shells_cfg:
        return iter(())
    per_shell_options: List[List[Shell]] = []
    for sh in shells_cfg:
        sh = {k: v for k, v in sh.items() if k != "spacecraft"}
        per_shell_options.append(_enumerate_shell_options(sh))
    catalog = _parse_spacecraft_list(cfg)
    for combo in product(*per_shell_options):
        yield Constellation(shells=list(combo), spacecraft_catalog=list(catalog))


def iter_constellations_from_yaml_variants(
    cfg: Dict[str, Any],
) -> Iterator[Constellation]:
    """
    Parse variants mode - multiple named constellations in one file.

    Each variant has its own name and shells, but shares spacecraft catalog
    and settings with the parent config.

    Supports two sweep modes:

    1. spacecraft_sweep (top-level): applies same spacecraft_id to ALL shells
       in each variant. Generates one constellation per variant per spacecraft.

       Example:
           spacecraft_sweep: [HERITAGE, MEDIUM_TRL, LOW_TRL]
           variants:
             - name: "config_9sat"
               shells:
                 - name: S1
                   ...
                 - name: S2
                   ...

       Generates: config_9sat_HERITAGE, config_9sat_MEDIUM_TRL, config_9sat_LOW_TRL

    2. Per-shell spacecraft_id lists: generates cartesian product across shells.

       Example:
           variants:
             - name: "arch_reg3_walker2"
               shells:
                 - name: AREO
                   spacecraft_id: [SAT_KA, SAT_OPT]  # sweep
                 - name: WALKER
                   spacecraft_id: SAT_KA  # fixed

       Generates 2 constellations varying AREO's spacecraft_id.

    spacecraft_sweep takes precedence if specified (per-shell spacecraft_id ignored).
    """
    variants = cfg.get("variants", [])
    if not isinstance(variants, list) or not variants:
        return iter(())

    catalog = _parse_spacecraft_list(cfg)

    # Check for top-level spacecraft_sweep
    spacecraft_sweep = cfg.get("spacecraft_sweep")
    if spacecraft_sweep is not None:
        if not isinstance(spacecraft_sweep, list):
            spacecraft_sweep = [spacecraft_sweep]

    for var in variants:
        if not isinstance(var, dict):
            raise ValueError("Each variant entry must be a mapping/object.")

        var_name = var.get("name", "unnamed")
        shells_cfg = var.get("shells", [])

        if not isinstance(shells_cfg, list) or not shells_cfg:
            raise ValueError(
                f"Variant '{var_name}' must have a non-empty 'shells' list."
            )

        # If spacecraft_sweep is set, apply same spacecraft_id to all shells
        if spacecraft_sweep:
            for sc_id in spacecraft_sweep:
                shells: List[Shell] = []
                for sh in shells_cfg:
                    if not isinstance(sh, dict):
                        raise ValueError(
                            f"Each shell in variant '{var_name}' must be a mapping/object."
                        )
                    sh_copy = {k: v for k, v in sh.items() if k != "spacecraft"}
                    # Override spacecraft_id with sweep value
                    sh_copy["spacecraft_id"] = sc_id
                    shells.append(_shell_from_scalar_dict(sh_copy))

                full_name = f"{var_name}_{sc_id}"

                # Skip if crosslink types are incompatible (all same sc_id, so always compatible)
                # This check is here for consistency, but single sc_id is always compatible
                if not _has_compatible_crosslinks((sc_id,), catalog):
                    continue

                yield Constellation(
                    shells=list(shells),
                    spacecraft_catalog=list(catalog),
                    name=full_name,
                )
        else:
            # Original behavior: per-shell spacecraft_id sweeps (cartesian product)
            spacecraft_id_options: List[List[str]] = []
            for sh in shells_cfg:
                if not isinstance(sh, dict):
                    raise ValueError(
                        f"Each shell in variant '{var_name}' must be a mapping/object."
                    )
                sc_id = sh.get("spacecraft_id")
                if isinstance(sc_id, list):
                    spacecraft_id_options.append(sc_id)
                else:
                    # Single value or None - wrap in list for product
                    spacecraft_id_options.append([sc_id])

            # Generate all combinations of spacecraft_ids across shells
            for sc_id_combo in product(*spacecraft_id_options):
                # Skip if crosslink types are incompatible
                if not _has_compatible_crosslinks(sc_id_combo, catalog):
                    continue

                shells: List[Shell] = []
                for sh, sc_id in zip(shells_cfg, sc_id_combo):
                    sh_copy = {k: v for k, v in sh.items() if k != "spacecraft"}
                    # Override spacecraft_id with this combo's value
                    sh_copy["spacecraft_id"] = sc_id
                    shells.append(_shell_from_scalar_dict(sh_copy))

                # Generate name suffix if multiple combos
                n_combos = 1
                for opts in spacecraft_id_options:
                    n_combos *= len(opts)

                if n_combos > 1:
                    # Add spacecraft IDs to name for uniqueness
                    sc_suffix = "_".join(str(sc) for sc in sc_id_combo if sc)
                    full_name = f"{var_name}_{sc_suffix}"
                else:
                    full_name = var_name

                yield Constellation(
                    shells=list(shells),
                    spacecraft_catalog=list(catalog),
                    name=full_name,
                )


def load_from_yaml_auto(
    path: Union[str, Path],
) -> Union[Constellation, List[Constellation]]:
    cfg = load_yaml(path)
    reject_enabled_dust(cfg)
    check_crosslink_terminals(cfg)
    mode = (cfg.get("mode") or "manual").lower()
    if mode == "manual":
        return parse_constellation_from_yaml(cfg)
    elif mode == "sweep":
        return list(iter_constellations_from_yaml_sweep(cfg))
    elif mode == "variants":
        return list(iter_constellations_from_yaml_variants(cfg))
    else:
        raise ValueError("mode must be 'manual', 'sweep', or 'variants'")


# ---------------------- Shared hardware resolver utilities ----------------------
# Centralized expansion of YAML hardware selections into per-satellite parameter dicts.
# Modules like prox_performance, pnt_performance, DTE, and crosslink can reuse this.


try:
    # Only some dicts may exist depending on your current presets.py
    from presets import (
        PROXIMITY_PRESETS as _PROX,
        DTE_PRESETS as _DTE,
        CROSSLINK_PRESETS as _XLINK,
        PNT_PRESETS as _PNT,
    )
except Exception:
    _PROX, _DTE, _XLINK, _PNT = {}, {}, {}, {}

# Map: resolver key -> (yaml field name, preset dict, many)
_SUBSYS_MAP = {
    "bus": ("bus", {}, False),  # pass-through string (no BUS_PRESETS yet)
    "proximity_comms": ("proximity_comms", _PROX, True),
    "crosslink_comms": ("crosslink_comms", _XLINK, True),
    "dte_comms": ("dte_comms", _DTE, True),
    "pnt_payload": ("pnt_payload", _PNT, False),  # strict PNT presets (or 'none')
    "science_instruments": ("science_instruments", {}, True),  # pass-through list
}


def _expand_choice(choice, presets: dict, many: bool, allow_none: bool, strict: bool):
    """Return expanded preset(s): dict(s) when presets provided, else pass-through strings."""
    if many:
        if choice in (None, "none"):
            return (
                []
                if allow_none
                else (_ for _ in ()).throw(ValueError("`none` not allowed here."))
            )
        vals = choice if isinstance(choice, (list, tuple)) else [choice]
        out = []
        for name in vals:
            if name == "none":
                if allow_none:
                    continue
                raise ValueError("`none` not allowed here.")
            if presets:
                if name not in presets:
                    if strict:
                        raise ValueError(
                            f"Unknown preset '{name}'. Valid options: {sorted(presets.keys())}"
                        )
                    else:
                        continue
                out.append(presets[name])
            else:
                # No presets for this subsystem Ã‚Â -> pass through strings
                out.append(name)
        return out
    else:
        if choice in (None, "none"):
            return (
                None
                if allow_none
                else (_ for _ in ()).throw(ValueError("`none` not allowed here."))
            )
        if presets:
            if choice not in presets:
                if strict:
                    raise ValueError(
                        f"Unknown preset '{choice}'. Valid options: {sorted(presets.keys())}"
                    )
                else:
                    return None
            return presets[choice]
        else:
            return choice  # pass-through


def resolve_hardware_for_sats(
    sats: Iterable[Dict[str, Any]],
    *,
    include: Optional[Iterable[str]] = None,
    allow_none: bool = True,
    strict: bool = True,
) -> List[Dict[str, Any]]:
    """
    Expand YAML hardware selections into concrete parameter dicts per satellite.

    Args:
      sats: iterable of raw sat dicts (as produced by Constellation.to_satellite_dicts()).
      include: which subsystems to resolve (e.g., {"proximity_comms","pnt_payload"}).
               If None, resolves all supported subsystems.
      allow_none: if True, the string 'none' is treated as a valid choice.
      strict: if True, raise ValueError on unknown preset names; if False, skip.

    Returns:
      A list of sat dicts, one per input sat, augmented with:
        resolved: {
          bus: <str or None>,
          proximity_comms: [<dict>|<str>, ...],
          crosslink_comms: [<dict>|<str>, ...],
          dte_comms: [<dict>|<str>, ...],
          pnt_payload: <object or None>,  # PntParams from presets, or None
          science_instruments: [<str>, ...],
        }
    """
    want = set(include) if include else set(_SUBSYS_MAP.keys())
    out: List[Dict[str, Any]] = []

    for s in sats:
        r = {"resolved": {}}
        r.update(s)  # retain originals
        for key in want:
            yaml_key, presets, many = _SUBSYS_MAP[key]
            # Read from top-level, else from merged metadata
            choice = s.get(yaml_key, None)
            if choice is None:
                meta = s.get("meta", {})
                if isinstance(meta, dict):
                    choice = meta.get(yaml_key, None)
            r["resolved"][key] = _expand_choice(
                choice, presets, many, allow_none, strict
            )
        out.append(r)

    return out


# Convenience wrappers per module
def resolve_for_proximity(sats, *, allow_none=True, strict=True):
    return resolve_hardware_for_sats(
        sats, include={"bus", "proximity_comms"}, allow_none=allow_none, strict=strict
    )


def resolve_for_pnt(sats, *, allow_none=True, strict=True):
    return resolve_hardware_for_sats(
        sats, include={"bus", "pnt_payload"}, allow_none=allow_none, strict=strict
    )


def resolve_for_dte(sats, *, allow_none=True, strict=True):
    return resolve_hardware_for_sats(
        sats, include={"bus", "dte_comms"}, allow_none=allow_none, strict=strict
    )


def resolve_for_crosslink(sats, *, allow_none=True, strict=True):
    return resolve_hardware_for_sats(
        sats, include={"bus", "crosslink_comms"}, allow_none=allow_none, strict=strict
    )


# --------------------------------------------------------------------------------


__all__ = [
    "resolve_hardware_for_sats",
    "resolve_for_proximity",
    "resolve_for_pnt",
    "resolve_for_dte",
    "resolve_for_crosslink",
    "Shell",
    "Constellation",
    "Spacecraft",
    "load_yaml",
    "parse_constellation_from_yaml",
    "iter_constellations_from_yaml_sweep",
    "load_from_yaml_auto",
]
