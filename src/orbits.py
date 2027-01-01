"""
Orbits, and where satellites sit on them.

A satellite's place on its orbit is a *phase*: the fraction of one period since a reference
point (periapsis, for a Kepler orbit), from 0 up to 1, at the simulation epoch. Phase is used
instead of an angle because it works for any orbit that repeats, including halos and cyclers,
which have no true anomaly.

Kepler orbits are the only type so far. Frozen orbits need no type of their own: they are
Kepler orbits with the right elements, though only a better gravity model can show them
staying frozen. To add a type, e.g. multi-body trajectories from SPICE SPK files:
  1. Subclass Orbit and add the class to ORBIT_TYPES below.
  2. Add a function that returns its states to STATE_SOURCES in ephemeris.py.
  3. If states come from a file, put a hash of its contents in state_inputs. Saved ISL geometry
     and design labels are keyed on state_inputs, so a path alone would reuse old results after
     the file changes.
Nothing else in src/ looks at orbital elements.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Dict, Iterable, Tuple, Type

import numpy as np

from constants import MOON_RADIUS_KM
from ephemeris import _solve_kepler

# Periapsis limits, in km above the Moon's mean radius (1737.4 km). The highest lunar peaks
# reach about 11 km, and LRO flew as low as about 20 km.
MIN_PERIAPSIS_ALT_KM = 12.0  # lower orbits are rejected
WARN_PERIAPSIS_ALT_KM = 20.0  # lower orbits run, but are flagged


def check_keys(where: str, given: Iterable[str], allowed: Iterable[str]) -> None:
    """Raise if a config section has a key the code would otherwise ignore."""
    unknown = sorted(set(map(str, given)) - set(allowed))
    if unknown:
        raise ValueError(f"{where}: unknown keys {unknown}. Allowed: {sorted(allowed)}.")


class Orbit:
    """
    What the rest of src/ needs to know about an orbit, whatever produces it.

    A subclass is a frozen dataclass with a `name`. It must define everything below that
    raises NotImplementedError.
    """

    name: str
    type: str  # the config's `type`, and the key in ephemeris.STATE_SOURCES
    config_keys: Tuple[str, ...]  # allowed in the config besides `type`
    required_keys: Tuple[str, ...]

    @property
    def periapsis_alt_km(self) -> float:
        """Lowest altitude above the Moon's mean radius."""
        raise NotImplementedError

    @property
    def apoapsis_alt_km(self) -> float:
        """Highest altitude above the Moon's mean radius."""
        raise NotImplementedError

    def summary(self) -> Dict[str, Any]:
        """What defines this orbit, as flat values for result files and design labels."""
        raise NotImplementedError

    def state_inputs(self, phase: float, raan_offset_deg: float = 0.0) -> Dict[str, Any]:
        """
        What ephemeris.STATE_SOURCES[type] needs to place one satellite. JSON-friendly.

        It must change whenever the trajectory does: saved ISL geometry and design labels are
        keyed on it. For trajectories read from a file, include a hash of the file's contents.
        """
        raise NotImplementedError

    def phase_from_true_anomaly(self, nu_deg: float) -> float:
        raise ValueError(f"Orbit {self.name!r}: {self.type} orbits have no true anomaly; use phases.")

    @property
    def can_turn(self) -> bool:
        """True if the orbit may be turned about the Moon's pole to make another plane."""
        return False

    @property
    def is_circular(self) -> bool:
        return self.periapsis_alt_km == self.apoapsis_alt_km

    @property
    def has_low_periapsis(self) -> bool:
        """True if the orbit is allowed but passes close to the highest terrain."""
        return self.periapsis_alt_km < WARN_PERIAPSIS_ALT_KM

    def reject_if_too_low(self) -> None:
        # Written so that a NaN altitude is rejected too
        if not self.periapsis_alt_km >= MIN_PERIAPSIS_ALT_KM:
            raise ValueError(
                f"Orbit {self.name!r} {self.summary()} is rejected: its periapsis altitude is "
                f"{self.periapsis_alt_km:,.1f} km, and lunar terrain needs at least "
                f"{MIN_PERIAPSIS_ALT_KM:g} km."
            )


@dataclass(frozen=True)
class KeplerOrbit(Orbit):
    """
    A two-body orbit around the Moon, circular or elliptical.

    Angles use the Moon's axes at the epoch: inclination is from the lunar equator, and
    RAAN is the lunar longitude (E) of the ascending node at that instant.
    """

    name: str
    sma_km: float  # semi-major axis, from the Moon's centre
    ecc: float
    inc_deg: float
    raan_deg: float = 0.0
    argp_deg: float = 0.0  # argument of periapsis

    type = "kepler"
    config_keys = ("sma_km", "ecc", "inc_deg", "raan_deg", "argp_deg")
    required_keys = ("sma_km", "ecc", "inc_deg")
    can_turn = True

    def __post_init__(self) -> None:
        for key in self.config_keys:
            value = getattr(self, key)
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                raise ValueError(f"Orbit {self.name!r}: {key} must be a finite number, got {value!r}.")
            object.__setattr__(self, key, float(value))
        if self.sma_km <= 0.0 or not 0.0 <= self.ecc < 1.0:
            raise ValueError(f"Orbit {self.name!r}: needs sma_km > 0 and 0 <= ecc < 1.")
        if not 0.0 <= self.inc_deg <= 180.0:
            raise ValueError(f"Orbit {self.name!r}: inc_deg must be from 0 to 180.")

    @property
    def periapsis_alt_km(self) -> float:
        # Rounded to 1 mm so that rounding error can't push an orbit across a limit
        return round(self.sma_km * (1.0 - self.ecc) - MOON_RADIUS_KM, 6)

    @property
    def apoapsis_alt_km(self) -> float:
        return round(self.sma_km * (1.0 + self.ecc) - MOON_RADIUS_KM, 6)

    @property
    def is_circular(self) -> bool:
        return self.ecc == 0.0

    def summary(self) -> Dict[str, Any]:
        return {k: getattr(self, k) for k in self.config_keys}

    def state_inputs(self, phase: float, raan_offset_deg: float = 0.0) -> Dict[str, Any]:
        """
        Orbital elements. `altitude_km` is the semi-major axis minus the Moon's radius, which
        is the satellite's altitude only if the orbit is circular.
        """
        return {
            "altitude_km": self.sma_km - MOON_RADIUS_KM,
            "eccentricity": self.ecc,
            "inclination_deg": self.inc_deg,
            "raan_deg": (self.raan_deg + raan_offset_deg) % 360.0,
            "arg_perigee_deg": self.argp_deg,
            "true_anomaly_deg": phase_to_true_anomaly(phase, self.ecc),
        }

    def phase_from_true_anomaly(self, nu_deg: float) -> float:
        return true_anomaly_to_phase(nu_deg, self.ecc)


ORBIT_TYPES: Dict[str, Type[Orbit]] = {KeplerOrbit.type: KeplerOrbit}


def parse_orbit(name: str, cfg: Dict[str, Any]) -> Orbit:
    """Build an Orbit from one entry of the config's `orbits` section."""
    where = f"Orbit {name!r}"
    if not isinstance(cfg, dict):
        raise ValueError(f"{where} must be a mapping.")
    kind = cfg.get("type", KeplerOrbit.type)
    if kind not in ORBIT_TYPES:
        raise ValueError(
            f"{where}: type {kind!r} is not supported yet. Available: {sorted(ORBIT_TYPES)}. "
            "To add one, see the top of src/orbits.py."
        )
    cls = ORBIT_TYPES[kind]
    check_keys(where, cfg, ("type", *cls.config_keys))
    missing = [k for k in cls.required_keys if cfg.get(k) is None]
    if missing:
        raise ValueError(f"{where}: missing {missing}.")
    orbit = cls(name=str(name), **{k: v for k, v in cfg.items() if k != "type"})
    orbit.reject_if_too_low()
    return orbit


def wrap_phase(phase: float) -> float:
    """Phase in [0, 1). Rounding can turn a tiny negative number into exactly 1."""
    phase = float(phase) % 1.0
    return 0.0 if phase >= 1.0 else phase


def true_anomaly_to_phase(nu_deg: float, ecc: float) -> float:
    nu = math.radians(nu_deg)
    E = math.atan2(math.sqrt(1.0 - ecc**2) * math.sin(nu), ecc + math.cos(nu))
    return wrap_phase((E - ecc * math.sin(E)) / (2.0 * math.pi))


def phase_to_true_anomaly(phase: float, ecc: float) -> float:
    """True anomaly in degrees, from 0 up to 360."""
    E = float(_solve_kepler(np.array([2.0 * math.pi * phase]), np.array([ecc]))[0])
    nu = 2.0 * math.atan2(
        math.sqrt(1.0 + ecc) * math.sin(E / 2.0), math.sqrt(1.0 - ecc) * math.cos(E / 2.0)
    )
    return 360.0 * wrap_phase(nu / (2.0 * math.pi))
