"""
Ways to place satellites without listing every position.

`fill` puts satellites in ONE plane. It never decides where planes go, because that is a design
choice: low lunar orbits are sensitive to the plane they are in, and a design for one place,
such as the south pole, may not want planes spread around the Moon at all.

Even filling is TENTATIVE: a sensible start for communications and navigation coverage, not an
optimum. To swap in another method, write a function with the arguments and result of
even_phases and add it to FILL_METHODS. Configs pick one with `fill: {method: ...}`.
"""

from __future__ import annotations

from typing import Callable, Dict, Tuple

from orbits import wrap_phase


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
