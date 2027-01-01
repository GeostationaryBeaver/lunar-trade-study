"""
Constellations: what a design is made of, and how a config file describes it.

- Orbit (orbits.py): one path around the Moon.
- Shell: satellites of one spacecraft type on one orbit, in one plane or several.
- Spacecraft: a catalogue entry with its payloads.
- Constellation: the whole design, i.e. one row of results. Its shells need not be related:
  any mix of orbits is allowed, and nothing assumes a symmetric pattern.

Config layout (see configurations/simple_lunar_config.yaml):

    orbits:
      south_ellipse: {sma_km: 6540, ecc: 0.6, inc_deg: 56.2, raan_deg: 30, argp_deg: 90}
    shells:
      - {name: RELAYS, orbit: south_ellipse, spacecraft: SAT_1, phases: [0, 0.25, 0.5]}

Satellites are placed in exactly one of these ways:
    phases               fractions of a period since periapsis
    true_anomalies_deg   the same thing as angles (Kepler orbits only)
    fill                 {method: even, sats: 4, start_phase: 0}; spreads them along the orbit
    planes               a list of {raan_offset_deg, and one of the three above}. You choose each
                         plane. The offset is added to the orbit's RAAN
    walker               {planes: 3, sats_per_plane: 5}; also spreads the planes around the Moon's
                         pole. Only for orbits that stay above 150 km

Modes:
    manual     one design
    sweep      an orbit element, `orbit`, `spacecraft`, or a value in `fill` or `walker` may be a
               list; every combination is run
    variants   named designs under `variants`, each with its own `shells`. Lists are
               expanded as in a sweep. `spacecraft_sweep` puts each listed type on every shell

The second half of this file turns payload names into the hardware in presets.py.
"""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass, field
from itertools import product
from pathlib import Path
from typing import Any, Dict, Iterable, Iterator, List, Optional, Tuple, Union

import numpy as np
import yaml

from constants import MOON_RADIUS_KM
from ephemeris import _kepler_states
from fill import FILL_METHODS, walker_layout
from orbits import (
    WARN_PERIAPSIS_ALT_KM,
    Orbit,
    check_keys,
    parse_orbit,
    wrap_phase,
)
from presets import BUS_SPECS

_TOP_KEYS = (
    "mode", "sim_settings", "dte_settings", "monte_carlo", "spacecraft", "orbits", "shells",
    "variants", "spacecraft_sweep",
)
_SECTION_KEYS = {
    "sim_settings": (
        "epoch", "duration_lunar_days", "step_s", "emin_deg", "site_lat_deg", "site_lon_deg_e", "ROI",
        "prox_losses", "isl_losses", "local_throughput_threshold_mbps", "positional_accuracy_threshold_m",
    ),
    "dte_settings": ("emin_deg", "selection_rule", "losses", "dte_throughput_threshold_mbps"),
    "monte_carlo": (
        "enabled", "n_samples", "random_seed", "prob_spacecraft_failure", "prob_prox_failure",
        "prob_isl_failure", "prob_dte_failure", "prob_pnt_failure", "dust",
    ),
}
_LIMITS = {
    "site_lat_deg": (-90.0, 90.0),
    "site_lon_deg_e": (-360.0, 360.0),
    "ROI": (0.0, math.pi * MOON_RADIUS_KM),
    "emin_deg": (-180.0, 180.0),
    "local_throughput_threshold_mbps": (0.0, math.inf),
    "dte_throughput_threshold_mbps": (0.0, math.inf),
    "positional_accuracy_threshold_m": (0.0, math.inf),
}
_SPACECRAFT_KEYS = (
    "id", "name", "bus", "proximity_comms", "crosslink_comms", "crosslink_terminals", "dte_comms",
    "pnt_payload", "science_instruments",
)
_PAYLOAD_KEYS = ("proximity_comms", "crosslink_comms", "dte_comms", "pnt_payload")  # all required
_POSITION_KEYS = ("phases", "true_anomalies_deg", "fill")  # within one plane
_LAYOUT_KEYS = (*_POSITION_KEYS, "planes", "walker")
_FILL_KEYS = ("method", "sats", "start_phase")
_WALKER_KEYS = ("planes", "sats_per_plane")
_SHELL_KEYS = ("name", "orbit", "spacecraft", *_LAYOUT_KEYS)
_OLD_SHELL_KEYS = {"altitude_km", "eccentricity", "inclination_deg", "sats_per_plane", "F", "spacecraft_id"}


@dataclass(frozen=True)
class Plane:
    """One copy of a shell's orbit: how far its RAAN is turned, and each satellite's phase."""

    raan_offset_deg: float
    phases: Tuple[float, ...]


@dataclass(frozen=True)
class Shell:
    """
    Satellites of one spacecraft type on one orbit, in one or more planes.

    Planes are copies of the same orbit turned about the Moon's pole, so they share its size,
    shape, inclination and argument of periapsis, and differ only in RAAN. They can sit at
    any RAANs; they need not be evenly spread. Use separate shells for different orbits.

    A shell is only a sphere if its orbit is circular. With any eccentricity, altitude changes
    along the orbit, so the satellites move between two altitudes instead of staying on one
    surface. That matters when reading results: a non-spherical shell has no single altitude,
    its satellites spend most of their time near the high end, and coverage is better under
    that end than under the other. Use is_spherical and shape to tell which kind it is.
    """

    name: str
    orbit: Orbit
    planes: Tuple[Plane, ...]
    spacecraft_id: Optional[str] = None

    def __len__(self) -> int:
        return sum(len(p.phases) for p in self.planes)

    @property
    def is_spherical(self) -> bool:
        """True only for an exactly circular orbit."""
        return self.orbit.is_circular

    @property
    def shape(self) -> str:
        """One line for reports, e.g. 'NOT spherical: altitude 100.0 to 4,000.0 km'."""
        low, high = self.orbit.periapsis_alt_km, self.orbit.apoapsis_alt_km
        if self.is_spherical:
            return f"spherical: altitude {low:,.1f} km"
        return f"NOT spherical: altitude {low:,.1f} to {high:,.1f} km"

    def summary(self) -> Dict[str, Any]:
        """The shell as flat values, for result files."""
        o = self.orbit
        return {
            "orbit": o.name,
            "spacecraft": self.spacecraft_id,
            "n_sats": len(self),
            "n_planes": len(self.planes),
            "spherical": self.is_spherical,
            "periapsis_alt_km": o.periapsis_alt_km,
            "apoapsis_alt_km": o.apoapsis_alt_km,
            "low_periapsis": o.has_low_periapsis,
            # Where each satellite starts: "RAAN offset: phases", planes separated by "|"
            "layout": " | ".join(
                f"{p.raan_offset_deg:g}: " + " ".join(f"{x:.6g}" for x in p.phases) for p in self.planes
            ),
            "orbit_type": o.type,
            **o.summary(),
        }

    def to_satellite_dicts(self, group_id: int) -> List[Dict[str, Any]]:
        """
        One dict per satellite, as used by the rest of src/.

        For Kepler orbits it includes the elements. `altitude_km` is then the semi-major axis
        minus the Moon's radius, which is the altitude only if the shell is spherical.
        """
        out: List[Dict[str, Any]] = []
        for k, plane in enumerate(self.planes):
            for j, phase in enumerate(plane.phases):
                sat = {
                    "name": f"{self.name}_p{k}_s{j}",
                    "shell_name": self.name,
                    "group_id": group_id,
                    "orbit_type": self.orbit.type,
                    "plane_index": k,
                    "sat_index": j,
                }
                inputs = self.orbit.state_inputs(phase, plane.raan_offset_deg)
                if self.orbit.type == "kepler":
                    sat.update(inputs)
                else:
                    sat["state_inputs"] = inputs
                if self.spacecraft_id:
                    sat["spacecraft_id"] = self.spacecraft_id
                out.append(sat)
        return out


@dataclass(frozen=True)
class Spacecraft:
    id: str
    name: Optional[str] = None
    meta: Dict[str, Any] = field(default_factory=dict)


def _rounded(inputs: Dict[str, Any]) -> Dict[str, Any]:
    """Numbers rounded so that rounding error, or 360 deg more, doesn't change a label."""
    out = dict(inputs)
    for key, value in inputs.items():
        if isinstance(value, float):
            out[key] = round(value % 360.0, 6) % 360.0 if key.endswith("_deg") else round(value, 9)
    return out


@dataclass(frozen=True)
class Constellation:
    shells: List[Shell]
    spacecraft_catalog: List[Spacecraft] = field(default_factory=list)
    name: Optional[str] = None  # set in variants mode

    @property
    def identifier(self) -> str:
        """
        A readable label plus a short hash of the whole design, e.g.
        'low_polar_15xSAT_1-3fa9c2d1'.

        The hash covers every orbit, position and payload, so designs that differ in any of
        them get different labels. Angles that differ by less than about 1e-6 deg count as equal.
        Names of shells and orbits don't affect the hash, but the order of shells and satellites does.
        """
        label = "+".join(
            f"{sh.orbit.name}_{len(sh)}x{sh.spacecraft_id or 'none'}" for sh in self.shells
        )
        return f"{label}-{hashlib.sha256(self.contents.encode('utf-8')).hexdigest()[:8]}"

    @property
    def contents(self) -> str:
        """The whole design as text, without names. Equal text means the same satellites and payloads."""
        payloads = {sc.id: sc.meta for sc in self.spacecraft_catalog}
        design = [
            [
                sh.orbit.type,
                [
                    _rounded(sh.orbit.state_inputs(phase, plane.raan_offset_deg))
                    for plane in sh.planes
                    for phase in plane.phases
                ],
                payloads.get(sh.spacecraft_id, sh.spacecraft_id),
            ]
            for sh in self.shells
        ]
        return json.dumps(design, sort_keys=True, default=str)

    def to_satellite_dicts(self) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        for gid, sh in enumerate(self.shells):
            out.extend(sh.to_satellite_dicts(group_id=gid))
        id_str = self.identifier
        payloads = {sc.id: sc.meta for sc in self.spacecraft_catalog}
        for d in out:
            d["constellation"] = id_str
            d["meta"] = {}
            sc_id = d.get("spacecraft_id")
            if sc_id:
                d["meta"] = {**payloads.get(sc_id, {}), "spacecraft_id": sc_id}
        return out

    def __len__(self) -> int:
        return sum(map(len, self.shells))

    @property
    def has_low_periapsis(self) -> bool:
        return any(sh.orbit.has_low_periapsis for sh in self.shells)


# ---------------------------- Config checks ----------------------------


class _UniqueKeyLoader(yaml.SafeLoader):
    """YAML silently keeps the last of two equal keys; raise instead."""

    def compose_mapping_node(self, anchor):
        node = super().compose_mapping_node(anchor)  # before merge keys (<<) are expanded
        keys = [k.value for k, _ in node.value if isinstance(k, yaml.ScalarNode)]
        repeated = sorted({k for k in keys if keys.count(k) > 1})
        if repeated:
            raise ValueError(f"Config line {node.start_mark.line + 1}: repeated keys {repeated}.")
        return node


def load_yaml(path: Union[str, Path]) -> Dict[str, Any]:
    with open(Path(path), "r") as f:
        return yaml.load(f, Loader=_UniqueKeyLoader) or {}


def _check_settings(cfg: Dict[str, Any]) -> None:
    """Raise on settings that would run but give meaningless scores."""
    for section in _SECTION_KEYS:
        if not isinstance(cfg.get(section), dict):
            raise ValueError(f"Config needs a {section!r} section.")
        for key, value in cfg[section].items():
            where = f"{section}.{key}"
            if key in ("epoch", "selection_rule", "dust"):
                continue
            if key == "enabled":
                if not isinstance(value, bool):
                    raise ValueError(f"{where} must be true or false, got {value!r}.")
            elif key == "n_samples":
                _count(section, cfg[section], key)
            elif key.endswith("losses"):
                if value is not None and not isinstance(value, list):
                    raise ValueError(f"{where} must be a list of dB values, got {value!r}.")
                for v in value or []:
                    if _number(where, v) < 0.0:
                        raise ValueError(f"{where} must be 0 dB or more, got {v!r}. Losses are positive dB.")
            else:
                number = _number(where, value)
                if where == "sim_settings.emin_deg" and not -90.0 <= number <= 90.0:
                    raise ValueError(f"{where} must be from -90 to 90, got {value!r}.")
                low, high = _LIMITS.get(key, (0.0, 1.0) if key.startswith("prob_") else (-math.inf, math.inf))
                if not low <= number <= high:
                    raise ValueError(f"{where} must be from {low:g} to {high:g}, got {value!r}.")


def _check_config_keys(cfg: Dict[str, Any]) -> None:
    """Raise on keys nothing reads, which are usually typing mistakes."""
    check_keys("Config", cfg, _TOP_KEYS)
    for section, allowed in _SECTION_KEYS.items():
        check_keys(section, cfg.get(section) or {}, allowed)
    for sc in cfg.get("spacecraft") or []:
        check_keys(f"Spacecraft {sc.get('id')!r}", sc, _SPACECRAFT_KEYS)
        for key in ("id", "bus", "proximity_comms", "crosslink_comms", "dte_comms", "pnt_payload"):
            if sc.get(key) is not None and not isinstance(sc[key], str):
                raise ValueError(f"Spacecraft {sc.get('id')!r}: {key} must be one name, got {sc[key]!r}.")
        for key, presets in (("proximity_comms", _PROX), ("crosslink_comms", _XLINK), ("dte_comms", _DTE), ("pnt_payload", _PNT)):
            name = sc.get(key) or "none"
            if name != "none" and name not in presets:
                raise ValueError(f"Spacecraft {sc.get('id')!r}: unknown {key} {name!r}. Available: {sorted(presets)}.")
            if key in sc and not sc[key] and key != "crosslink_comms":
                raise ValueError(f"Spacecraft {sc.get('id')!r}: {key} is blank. Write 'none' if it has none.")


def _check_payloads_stated(cfg: Dict[str, Any]) -> None:
    """Raise if a spacecraft leaves out a payload key, which would silently mean it has none."""
    for sc in cfg.get("spacecraft") or []:
        missing = [key for key in _PAYLOAD_KEYS if key not in sc]
        if missing:
            raise ValueError(
                f"Spacecraft {sc.get('id')!r}: missing {missing}. Name a payload for each, or write 'none' if it has none."
            )


def reject_enabled_dust(cfg: Dict[str, Any]) -> None:
    """Fail loudly if a config still turns on dust, which the Moon has no atmosphere to suspend.

    Covers both forms the removed dust model used: ``enabled`` and the older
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


def bus_choice(sc: Dict[str, Any]) -> str:
    """The bus a spacecraft entry asks for, in lower case: a name in BUS_SPECS, or 'auto'.

    'auto' is a request, not a bus: power.py replaces it with a real one.
    """
    bus = sc.get("bus")
    choice = str(bus or "").lower()
    if choice != "auto" and choice not in BUS_SPECS:
        problem = f"unknown bus {bus!r}" if choice.strip() else "bus is missing or blank"
        raise ValueError(
            f"Spacecraft {sc.get('id')!r}: {problem}. Choose one of {list(BUS_SPECS)}, "
            "or write 'auto' to pick one from payload power."
        )
    return choice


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
    ids = [sc.id for sc in out]
    if len(set(ids)) != len(ids):
        raise ValueError(f"Spacecraft ids must be unique, got {ids}.")
    return out


# ---------------------------- Shells and designs ----------------------------


def _positions(where: str, cfg: Dict[str, Any], orbit: Orbit) -> Tuple[float, ...]:
    """Phases in one plane, from any way of giving them."""
    given = [k for k in _POSITION_KEYS if cfg.get(k) is not None]
    if len(given) != 1:
        raise ValueError(f"{where}: give exactly one of {list(_POSITION_KEYS)}.")
    if given[0] == "fill":
        return _fill(where, cfg["fill"])
    values = cfg[given[0]]
    if not isinstance(values, list) or not values:
        raise ValueError(f"{where}: {given[0]} must be a non-empty list.")
    values = [_number(f"{where}, {given[0]}", v) for v in values]
    if given[0] == "true_anomalies_deg":
        phases = tuple(orbit.phase_from_true_anomaly(v) for v in values)
    elif all(0.0 <= v < 1.0 for v in values):
        phases = tuple(values)
    else:
        raise ValueError(f"{where}: phases are fractions of a period, from 0 up to 1, got {values}.")
    if len({round(p, 9) % 1.0 for p in phases}) != len(phases):
        raise ValueError(f"{where}: two satellites share the same position.")
    return phases


def _number(where: str, value: Any) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f"{where}: expected a finite number, got {value!r}.")
    return float(value)


def _count(where: str, cfg: Dict[str, Any], key: str) -> int:
    n = cfg.get(key)
    if not isinstance(n, int) or isinstance(n, bool) or n < 1:
        raise ValueError(f"{where}: {key} must be a whole number of at least 1, got {n!r}.")
    return n


def _fill(where: str, cfg: Dict[str, Any]) -> Tuple[float, ...]:
    where = f"{where}, fill"
    check_keys(where, cfg, _FILL_KEYS)
    method = cfg.get("method", "even")
    if method not in FILL_METHODS:
        raise ValueError(f"{where}: unknown method {method!r}. Available: {sorted(FILL_METHODS)}.")
    return FILL_METHODS[method](_count(where, cfg, "sats"), _number(where, cfg.get("start_phase", 0.0)))


def parse_shell(cfg: Dict[str, Any], orbit: Orbit) -> Shell:
    """
    Build a Shell from one entry of the config's `shells` section, on the given orbit.

    The result is a sphere only if the orbit is circular. Otherwise the satellites move
    between two altitudes; see Shell for what that means.
    """
    where = f"Shell {cfg['name']!r}"
    given = [k for k in _LAYOUT_KEYS if cfg.get(k) is not None]
    if len(given) != 1:
        raise ValueError(f"{where}: give exactly one of {list(_LAYOUT_KEYS)}, got {given}.")
    if given[0] == "walker":
        check_keys(f"{where}, walker", cfg["walker"], _WALKER_KEYS)
        counts = [_count(f"{where}, walker", cfg["walker"], k) for k in _WALKER_KEYS]
        planes = [Plane(offset, phases) for offset, phases in walker_layout(orbit, *counts)]
    elif given[0] == "planes":
        if not isinstance(cfg["planes"], list) or not cfg["planes"]:
            raise ValueError(f"{where}: planes must be a non-empty list.")
        planes = []
        for k, plane in enumerate(cfg["planes"]):
            here = f"{where}, plane {k}"
            if not isinstance(plane, dict):
                raise ValueError(f"{here} must be a mapping.")
            check_keys(here, plane, ("raan_offset_deg", *_POSITION_KEYS))
            if plane.get("fill") is not None and not isinstance(plane["fill"], dict):
                raise ValueError(f"{here}: fill must be a mapping.")
            offset = _number(here, plane.get("raan_offset_deg", 0.0))
            if offset and not orbit.can_turn:
                raise ValueError(f"{here}: {orbit.type} orbits can't be turned; give each plane its own shell.")
            planes.append(Plane(offset, _positions(here, plane, orbit)))
    else:
        planes = [Plane(0.0, _positions(where, cfg, orbit))]
    return Shell(name=cfg["name"], orbit=orbit, planes=tuple(planes), spacecraft_id=cfg["spacecraft"])


def _check_shells(shells: Any, where: str) -> None:
    if not isinstance(shells, list) or not shells:
        raise ValueError(f"{where} needs a non-empty 'shells' list.")
    for sh in shells:
        if not isinstance(sh, dict):
            raise ValueError(f"{where}: each shell must be a mapping.")
        if _OLD_SHELL_KEYS & set(sh):
            raise ValueError(
                f"{where}: shell {sh.get('name')!r} uses the old Walker format. Describe the orbit "
                "under 'orbits' and refer to it by name; see configurations/simple_lunar_config.yaml."
            )
        check_keys(f"{where}, shell {sh.get('name')!r}", sh, _SHELL_KEYS)
        for key in ("fill", "walker"):
            if sh.get(key) is not None and not isinstance(sh[key], dict):
                raise ValueError(f"{where}, shell {sh.get('name')!r}: {key} must be a mapping.")
        if sh.get("name") is not None and not isinstance(sh["name"], str):
            raise ValueError(f"{where}: shell name must be text, got {sh['name']!r}.")
        missing = [k for k in ("name", "orbit", "spacecraft") if sh.get(k) is None]
        if missing:
            raise ValueError(f"{where}, shell {sh.get('name')!r}: missing {missing}.")
    names = [str(sh["name"]) for sh in shells]
    if len(set(names)) != len(names):
        raise ValueError(f"{where}: shell names must be unique, got {names}.")


def _options(cfg: Dict[str, Any], keys: Iterable[str]) -> List[Dict[str, Any]]:
    """Copies of cfg with every combination of the listed keys' values."""
    keys = [k for k in keys if k in cfg]
    empty = [k for k in keys if cfg[k] == []]
    if empty:
        raise ValueError(f"{empty} are empty lists, which would leave no designs to run.")
    values = [cfg[k] if isinstance(cfg[k], list) else [cfg[k]] for k in keys]
    return [{**cfg, **dict(zip(keys, combo))} for combo in product(*values)]


def _orbit_options(cfg: Any) -> List[Any]:
    return _options(cfg, [k for k in cfg if k != "type"]) if isinstance(cfg, dict) else [cfg]


def _shell_options(sh: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Every combination of one shell's list-valued fields."""
    out = _options(sh, ("orbit", "spacecraft"))
    for key, allowed in (("fill", _FILL_KEYS), ("walker", _WALKER_KEYS)):
        if sh.get(key) is not None:
            out = [{**option, key: value} for option in out for value in _options(sh[key], allowed)]
    return out


def _settings(shells: Iterable[Dict[str, Any]], orbits: Dict[str, Any]) -> Dict[str, Any]:
    """Every setting a sweep can vary, keyed by where it is in the config."""
    out = {f"orbit {name!r}, {k}": v for name, cfg in orbits.items() for k, v in cfg.items()}
    for sh in shells:
        where = f"shell {sh['name']!r}"
        out.update({f"{where}, {k}": sh[k] for k in ("orbit", "spacecraft")})
        out.update({f"{where}, {key} {k}": v for key in ("fill", "walker") for k, v in (sh.get(key) or {}).items()})
    return out


def _check_repeat(
    where: str, label: str, design: Constellation, chosen: Tuple[Any, Any], listed: Tuple[Any, Any], seen: Dict[str, Any]
) -> None:
    """Raise if `seen` already has this design, whatever its orbits and spacecraft are called."""
    same_hash = seen.setdefault(label.rsplit("-", 1)[1], [])
    # The short hash can match by chance in a large sweep, so compare the designs themselves
    repeats = [s for s in same_hash if s[0].contents == design.contents]
    same_hash.append((design, label, chosen))
    if not repeats:
        return
    _, first_label, first_chosen = repeats[0]
    old, new = _settings(*first_chosen), _settings(*chosen)
    for k in [k for k in new if k.endswith(", orbit") and old[k] != new[k]]:
        # Show the elements too: two swept orbits may overlap at only some values
        old[k], new[k] = {old[k]: first_chosen[1][old[k]]}, {new[k]: chosen[1][new[k]]}
    causes = [f"{k}: {old[k]!r} and {v!r} give the same design" for k, v in new.items() if k in old and old[k] != v]
    causes = causes or [
        f"{k} lists {next(x for x in v if v.count(x) > 1)!r} more than once"
        for k, v in _settings(*listed).items() if isinstance(v, list) and any(v.count(x) > 1 for x in v)
    ]
    labels = repr(label) if label == first_label else f"{first_label!r} and {label!r} (only names differ)"
    raise ValueError(f"{where} contains the same design twice: {labels}. {'; '.join(causes)}. Remove the repeated value.")


def _designs(
    shells_cfg: List[Dict[str, Any]], orbits_cfg: Dict[str, Any], catalog: List[Spacecraft], where: str, seen: Dict[str, Any]
) -> Iterator[Constellation]:
    """
    Every combination of the list-valued fields. An orbit two shells share varies once.

    `seen` collects the designs so far, and a design already in it is an error.
    """
    known = {sc.id for sc in catalog}
    shell_options = [_shell_options(sh) for sh in shells_cfg]
    for shells in product(*shell_options):
        for sh in shells:
            if sh["orbit"] not in orbits_cfg:
                raise ValueError(f"Shell {sh['name']!r}: no orbit named {sh['orbit']!r} under 'orbits'.")
            if str(sh["spacecraft"]) not in known:
                raise ValueError(f"Shell {sh['name']!r}: no spacecraft with id {sh['spacecraft']!r}.")
        used = list(dict.fromkeys(sh["orbit"] for sh in shells))
        per_orbit = []
        for name in used:
            cfg = orbits_cfg[name]
            per_orbit.append(_orbit_options(cfg))
        for combo in product(*per_orbit):
            orbits = {name: parse_orbit(name, cfg) for name, cfg in zip(used, combo)}
            design = Constellation(
                shells=[
                    parse_shell({**sh, "name": str(sh["name"]), "spacecraft": str(sh["spacecraft"])}, orbits[sh["orbit"]])
                    for sh in shells
                ],
                spacecraft_catalog=list(catalog),
            )
            label = _check_separate(design)
            listed = (shells_cfg, {name: orbits_cfg[name] for name in used})
            _check_repeat(where, label, design, (shells, dict(zip(used, combo))), listed, seen)
            yield design


def _check_separate(design: Constellation) -> str:
    """Raise if two satellites start in the same place, even if described differently. Returns the label."""
    seen: Dict[Any, str] = {}
    sats = design.to_satellite_dicts()
    kepler = [s for s in sats if s["orbit_type"] == "kepler"]
    places = [tuple(np.round(r, 3) + 0.0) for r in _kepler_states(kepler, np.zeros(1))[0][0]] if kepler else []
    others = [s for s in sats if s["orbit_type"] != "kepler"]
    places += [json.dumps([s["orbit_type"], _rounded(s["state_inputs"])], sort_keys=True) for s in others]
    for sat, place in zip(kepler + others, places):
        if place in seen:
            raise ValueError(f"Satellites {seen[place]!r} and {sat['name']!r} start in the same place.")
        seen[place] = sat["name"]
    return sats[0]["constellation"]  # computing it again would slow large sweeps


def _variant_designs(
    cfg: Dict[str, Any], orbits_cfg: Dict[str, Any], catalog: List[Spacecraft]
) -> Iterator[Constellation]:
    """Named designs. The spacecraft ids are added to the name where they vary."""
    variants = cfg.get("variants")
    if not isinstance(variants, list) or not variants:
        raise ValueError("mode 'variants' needs a non-empty 'variants' list.")
    sweep = cfg.get("spacecraft_sweep")
    if sweep == []:
        raise ValueError("spacecraft_sweep is an empty list, which would leave no designs to run.")
    sweep_ids = [str(v) for v in sweep] if isinstance(sweep, list) else []
    if any(isinstance(v, (list, dict)) for v in (sweep if isinstance(sweep, list) else [sweep])):
        raise ValueError(f"spacecraft_sweep must be a list of single spacecraft ids, got {sweep!r}.")
    repeated = sorted({v for v in sweep_ids if sweep_ids.count(v) > 1})
    if repeated:
        raise ValueError(f"spacecraft_sweep lists {repeated} more than once, which would run the same designs twice.")
    names = [str(v.get("name", "unnamed")) for v in variants if isinstance(v, dict)]
    if len(set(names)) != len(names):
        raise ValueError(f"Variant names must be unique, got {names}.")
    owner: Dict[str, str] = {}  # which variant each finished name came from
    for var in variants:
        if not isinstance(var, dict):
            raise ValueError("Each variant must be a mapping.")
        name = str(var.get("name", "unnamed"))
        where = f"Variant {name!r}"
        check_keys(where, var, ("name", "shells"))
        shells = var.get("shells")
        seen: Dict[str, Any] = {}  # per variant: two variants may describe the same design on purpose
        if sweep is None:
            _check_shells(shells, where)
            varies = any(isinstance(sh["spacecraft"], list) and len(sh["spacecraft"]) > 1 for sh in shells)
            for c in _designs(shells, orbits_cfg, catalog, where, seen):
                suffix = "_" + "_".join(sh.spacecraft_id for sh in c.shells) if varies else ""
                if owner.setdefault(name + suffix, name) != name:
                    raise ValueError(f"Variants {owner[name + suffix]!r} and {name!r} both give a design named {name + suffix!r}. Rename one.")
                yield Constellation(c.shells, c.spacecraft_catalog, name + suffix)
        else:
            for sc_id in sweep if isinstance(sweep, list) else [sweep]:
                replaced = [{**sh, "spacecraft": sc_id} if isinstance(sh, dict) else sh for sh in shells or []]
                _check_shells(replaced, where)
                if owner.setdefault(f"{name}_{sc_id}", name) != name:
                    raise ValueError(f"Variants {owner[f'{name}_{sc_id}']!r} and {name!r} both give a design named '{name}_{sc_id}'. Rename one.")
                for c in _designs(replaced, orbits_cfg, catalog, where, seen):
                    yield Constellation(c.shells, c.spacecraft_catalog, f"{name}_{sc_id}")


def load_from_yaml_auto(
    path: Union[str, Path],
) -> Union[Constellation, List[Constellation]]:
    """
    The design in a config file, or a list of them in sweep and variants modes.

    Prints a warning that names every orbit with a low periapsis.
    """
    obj = _load_designs(load_yaml(path))
    warning = low_periapsis_warning(obj if isinstance(obj, list) else [obj])
    if warning:
        print(warning)
    return obj


def low_periapsis_warning(designs: List[Constellation]) -> str:
    """A banner naming each orbit below the warning altitude, or '' if there are none."""
    low: Dict[str, set] = {}
    for sh in (sh for c in designs for sh in c.shells if sh.orbit.has_low_periapsis):
        low.setdefault(sh.orbit.name, set()).add(sh.orbit)
    if not low:
        return ""
    line = "!" * 78
    rows = []
    for name, orbits in low.items():
        worst = min(orbits, key=lambda o: o.periapsis_alt_km)
        count = f", the lowest of {len(orbits)} versions" if len(orbits) > 1 else ""
        rows.append(f"!!   {name}: periapsis altitude {worst.periapsis_alt_km:.1f} km{count} {worst.summary()}")
    return "\n".join([
        line,
        f"!! WARNING: LOW PERIAPSIS, below {WARN_PERIAPSIS_ALT_KM:g} km. The highest lunar peaks reach about 11 km.",
        *rows,
        line,
    ])


def _load_designs(cfg: Dict[str, Any]) -> Union[Constellation, List[Constellation]]:
    reject_enabled_dust(cfg)
    mode = str(cfg.get("mode") or "manual").lower()
    if mode not in ("manual", "sweep", "variants"):
        raise ValueError("mode must be 'manual', 'sweep', or 'variants'")
    if mode != "variants":
        _check_shells(cfg.get("shells"), "Config")  # first, so old configs get the clearest message
    _check_config_keys(cfg)
    _check_payloads_stated(cfg)
    _check_settings(cfg)
    unused = ["shells"] if mode == "variants" else ["variants", "spacecraft_sweep"]
    unused = [k for k in unused if cfg.get(k) is not None]
    if unused:
        raise ValueError(f"{unused} would be ignored in mode {mode!r}. Remove them or change the mode.")
    check_crosslink_terminals(cfg)
    orbits_cfg = cfg.get("orbits")
    if not isinstance(orbits_cfg, dict) or not orbits_cfg:
        raise ValueError("Config needs an 'orbits' section with at least one named orbit.")
    for name, orbit in orbits_cfg.items():  # including unused ones, so mistakes there show too
        for option in _orbit_options(orbit):
            parse_orbit(name, option)
    catalog = _parse_spacecraft_list(cfg)
    for sc in cfg.get("spacecraft") or []:
        bus_choice(sc)

    if mode == "variants":
        return list(_variant_designs(cfg, orbits_cfg, catalog))
    designs = _designs(cfg["shells"], orbits_cfg, catalog, "The sweep", {})
    if mode == "sweep":
        return list(designs)
    used = {name for sh in cfg["shells"] for name in (sh["orbit"] if isinstance(sh["orbit"], list) else [sh["orbit"]])}
    places = [*cfg["shells"], *(sh[k] for sh in cfg["shells"] for k in ("fill", "walker") if sh.get(k))]
    places += [*(orbits_cfg[n] for n in used if isinstance(orbits_cfg.get(n), dict))]
    lists = sorted({k for d in places for k, v in d.items() if isinstance(v, list) and not (d in cfg["shells"] and k in _LAYOUT_KEYS)})
    if lists:
        raise ValueError(f"{lists} are lists, which only modes 'sweep' and 'variants' expand.")
    return next(designs)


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
            if yaml_key == "crosslink_comms":
                choice = choice or "none"  # an empty name means none, as at load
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
    "Plane",
    "Shell",
    "Constellation",
    "Spacecraft",
    "load_yaml",
    "parse_shell",
    "load_from_yaml_auto",
    "low_periapsis_warning",
]
