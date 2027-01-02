"""
Ways to place satellites without listing every position.

`fill` puts satellites in ONE plane. It never decides where planes go, because that is a design
choice: low lunar orbits are sensitive to the plane they are in, and a design for one place,
such as the south pole, may not want planes spread around the Moon at all.

`walker` also places the planes, evenly around the Moon's pole. It is only used when a config
asks for it by name, and only for orbits that stay above WALKER_MIN_PERIAPSIS_ALT_KM.

Even filling is TENTATIVE: a sensible start for communications and navigation coverage, not an
optimum. To swap in another method, write a function with the arguments and result of
even_phases and add it to FILL_METHODS. Configs pick one with `fill: {method: ...}`.
"""

from __future__ import annotations

import math
from typing import Callable, Dict, List, Tuple

import numpy as np

from ephemeris import MOON_MU_KM3_S2, _kepler_states
from orbits import KeplerOrbit, Orbit, wrap_phase

# Each plane is (RAAN offset in degrees, phases)
Layout = List[Tuple[float, Tuple[float, ...]]]

# Turning a low orbit's plane changes how lunar gravity acts on it, so copies of a low orbit
# are not equivalent orbits. The team set this limit.
WALKER_MIN_PERIAPSIS_ALT_KM = 150.0
MIN_PLANE_ANGLE_DEG = 1.0  # planes closer than this are treated as the same plane


def even_phases(n: int, start: float = 0.0) -> Tuple[float, ...]:
    """
    n positions spread evenly in time along one orbit, the first at phase `start`.

    Each satellite passes every point of the orbit 1/n of a period after the one ahead. That
    is even spacing in angle on a circular orbit, but not on an eccentric one, where it stops
    satellites bunching near periapsis. It works for any orbit that repeats, so it is also the
    rule to use for halos and cyclers.
    """
    return tuple(wrap_phase(start + j / n) for j in range(n))


FILL_METHODS: Dict[str, Callable[[int, float], Tuple[float, ...]]] = {"even": even_phases}


def walker_layout(orbit: Orbit, planes: int, sats_per_plane: int) -> Layout:
    """
    Copies of one orbit turned evenly about the Moon's pole, each filled evenly in time.

    - Planes are spread over 360 deg of RAAN, which makes the pattern rotationally symmetric.
      With an even number of planes, those 180 deg apart are mirror images, and on a polar
      orbit they coincide, with satellites meeting head-on. So if spreading over 180 deg puts
      the closest planes more than twice as far apart, that is used instead. It is not
      rotationally symmetric.
    - Each plane starts a little later than the one before. Of the `planes` possible delays,
      this uses the one that keeps the closest pair of satellites furthest apart.
    """
    if not (isinstance(orbit, KeplerOrbit) and orbit.can_turn):
        raise ValueError(f"Orbit {orbit.name!r}: {orbit.type} orbits can't be turned about the Moon's pole.")
    if orbit.periapsis_alt_km < WALKER_MIN_PERIAPSIS_ALT_KM:
        raise ValueError(
            f"Orbit {orbit.name!r}: walker needs a periapsis altitude of at least "
            f"{WALKER_MIN_PERIAPSIS_ALT_KM:g} km, got {orbit.periapsis_alt_km:,.1f} km. Lower orbits are "
            "sensitive to their plane, so choose each one under 'planes'."
        )
    if planes == 1:
        return [(0.0, even_phases(sats_per_plane))]
    full, half = (_closest_planes_deg(orbit.inc_deg, planes, arc) for arc in (360.0, 180.0))
    if max(full, half) < MIN_PLANE_ANGLE_DEG:
        raise ValueError(
            f"Orbit {orbit.name!r} (inc_deg {orbit.inc_deg:g}): {planes} planes would be less than "
            f"{MIN_PLANE_ANGLE_DEG:g} deg apart. Use fewer planes, or one plane if it is nearly equatorial."
        )
    arc = 180.0 if full < half / 2.0 else 360.0
    options = [
        [(arc * k / planes, even_phases(sats_per_plane, k * f / (planes * sats_per_plane))) for k in range(planes)]
        for f in range(planes)
    ]
    return max(options, key=lambda layout: round(closest_approach_km(orbit, layout), 3))


def _closest_planes_deg(inc_deg: float, planes: int, arc_deg: float) -> float:
    """Smallest angle between any two of the planes, ignoring direction of travel."""
    inc = math.radians(inc_deg)
    angles = []
    for k in range(1, planes):
        cos = math.cos(inc) ** 2 + math.sin(inc) ** 2 * math.cos(math.radians(arc_deg * k / planes))
        angles.append(math.degrees(math.acos(min(1.0, abs(cos)))))
    return min(angles)


def closest_approach_km(orbit: KeplerOrbit, layout: Layout, steps: int = 360) -> float:
    """Smallest distance between two satellites over one period, sampled at `steps` times."""
    sats = [orbit.state_inputs(phase, offset) for offset, phases in layout for phase in phases]
    if len(sats) < 2:
        return math.inf
    period_s = 2.0 * math.pi * math.sqrt(orbit.sma_km**3 / MOON_MU_KM3_S2)
    r, _ = _kepler_states(sats, np.arange(steps) * period_s / steps)
    i, j = np.triu_indices(len(sats), 1)
    return float(np.linalg.norm(r[:, i] - r[:, j], axis=2).min())
