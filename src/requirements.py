"""
Requirements: what a design has to achieve, read from one YAML file.

A config names the file with `requirements: requirements/lunar.yaml`, a path from the repo root.
That file explains its own fields.

To add a requirement on something src/ already calculates, edit only the YAML file. For
something new, such as a science measurement:
  1. Add the entry with `not_yet_modelled: true`. Results report it as "not evaluated".
  2. Once one of the results below holds the metric, add a line to METRICS and remove the flag.
     A new kind of analysis also needs its results added to `outputs` in main.py.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

import numpy as np

from orbits import check_keys
from yaml_loader import load_yaml

ROOT = Path(__file__).resolve().parents[1]


@dataclass(frozen=True)
class Metric:
    unit: str
    limit: str  # 'at_least' if higher is better, 'at_most' if lower is better
    over_time: bool  # True: many values per design. False: one value per design
    source: str  # which result holds it: network, dte, pnt or cost, then the field's name

    def values(self, outputs: Dict[str, list]) -> Any:
        """All samples, or one number, from each module's results (one result per Monte Carlo sample)."""
        part, field = self.source.split(".")
        found = [getattr(result, field) for result in outputs[part]]
        if self.over_time:
            return np.concatenate(found)
        if len(found) != 1:
            raise ValueError(f"{self.source} has {len(found)} values, but this metric needs one per design.")
        return found[0]


METRICS = {
    "u2u_mbps": Metric("Mbps", "at_least", True, "network.user_to_user_samples_mbps"),  # user to user
    "u2d_mbps": Metric("Mbps", "at_least", True, "network.user_to_dte_samples_mbps"),  # user to a satellite that sees Earth
    "dte_mbps": Metric("Mbps", "at_least", True, "dte.samples_mbps"),  # satellites to Earth
    "pnt_m": Metric("m", "at_most", True, "pnt.sigma2d_samples_m"),  # horizontal position error
    "n_sats": Metric("satellites", "at_most", False, "cost.total_spacecraft"),
    "launches": Metric("launches", "at_most", False, "cost.launches_required"),
    "total_dry_mass_kg": Metric("kg", "at_most", False, "cost.total_dry_mass_kg"),
    "total_prop_mass_kg": Metric("kg", "at_most", False, "cost.total_prop_mass_kg"),
    "total_wet_mass_kg": Metric("kg", "at_most", False, "cost.total_wet_mass_kg"),
    "total_volume_m3": Metric("m3", "at_most", False, "cost.total_volume_m3"),
}
# The result columns that existed before this file need a limit for each of these.
CORE_METRICS = ("u2u_mbps", "u2d_mbps", "dte_mbps", "pnt_m")

_REQUIRED_KEYS = ("id", "name", "category", "metrics", "unit", "source", "placeholder")
_KEYS = (*_REQUIRED_KEYS, "at_least", "at_most", "availability_pct", "not_yet_modelled", "notes")


@dataclass(frozen=True)
class Requirement:
    id: str
    name: str
    category: str
    metrics: Tuple[str, ...]
    limit: str  # 'at_least' or 'at_most'
    value: float
    unit: str
    availability_pct: Optional[float]  # None for values that don't change with time
    source: str
    placeholder: bool
    modelled: bool

    @property
    def text(self) -> str:
        """One line for reports, e.g. 'COMM-01 User data rate: at least 10 Mbps, 95% of the time'."""
        often = "" if self.availability_pct is None else f", {self.availability_pct:g}% of the time"
        note = " (placeholder)" if self.placeholder else ""
        return f"{self.id} {self.name}: {self.limit.replace('_', ' ')} {self.value:g} {self.unit}{often}{note}"


@dataclass(frozen=True)
class Score:
    """How a design does against one requirement."""

    requirement: Requirement
    value: Optional[float]  # None if not evaluated
    status: str  # 'pass', 'fail' or 'not evaluated'


def score(req: Requirement, values: Dict[str, Any]) -> Score:
    """
    Score one requirement.

    values maps each metric to its samples over users, time steps and Monte Carlo samples,
    or to one number for metrics that don't change with time. The score is the percentage of
    samples that meet the limit, or that number. With several metrics the worst one counts.
    """
    if not req.modelled:
        return Score(req, None, "not evaluated")
    at_least = req.limit == "at_least"
    if req.availability_pct is None:
        numbers = [float(values[m]) for m in req.metrics]
        worst = min(numbers) if at_least else max(numbers)
        met = worst >= req.value if at_least else worst <= req.value
    else:
        shares = []
        for m in req.metrics:
            samples = np.asarray(values[m], dtype=float)
            good = samples >= req.value if at_least else samples <= req.value
            shares.append(100.0 * np.count_nonzero(good) / samples.size if samples.size else 0.0)
        worst = min(shares)
        met = worst >= req.availability_pct
    return Score(req, worst, "pass" if met else "fail")


@dataclass(frozen=True)
class Requirements:
    items: Tuple[Requirement, ...]

    def limit_for(self, metric: str) -> float:
        """The limit of the first requirement that uses this metric."""
        return next(r.value for r in self.items if r.modelled and metric in r.metrics)


def _number(where: str, value: Any) -> float:
    try:
        if not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(value):
            return float(value)
    except OverflowError:  # a whole number too large for a float
        pass
    raise ValueError(f"{where} must be a finite number, got {value!r}.")


def _parse(where: str, entry: Any) -> Requirement:
    if not isinstance(entry, dict):
        raise ValueError(f"{where} must be a set of fields, got {entry!r}.")
    where = f"{where} ({entry.get('id')!r})"
    check_keys(where, entry, _KEYS)
    missing = [k for k in _REQUIRED_KEYS if entry.get(k) is None]
    if missing:
        raise ValueError(f"{where}: missing {missing}.")
    for key in ("id", "name", "category", "unit", "source"):
        if not isinstance(entry[key], str) or not entry[key].strip():
            raise ValueError(f"{where}: {key} must be text, got {entry[key]!r}.")
    if not re.fullmatch(r"[A-Za-z0-9-]+", entry["id"]):
        raise ValueError(f"{where}: id may only have letters, digits and hyphens.")
    for key in ("placeholder", "not_yet_modelled"):
        if not isinstance(entry.get(key, False), bool):
            raise ValueError(f"{where}: {key} must be true or false, got {entry[key]!r}.")

    metrics = entry["metrics"]
    if not isinstance(metrics, list) or not metrics or not all(isinstance(m, str) for m in metrics):
        raise ValueError(f"{where}: metrics must be a list of names, got {metrics!r}.")
    if len(set(metrics)) < len(metrics):
        raise ValueError(f"{where}: metrics lists a name twice.")
    limits = [k for k in ("at_least", "at_most") if k in entry]
    if len(limits) != 1:
        raise ValueError(f"{where}: give exactly one of at_least and at_most.")
    limit = limits[0]
    value = _number(f"{where}: {limit}", entry[limit])
    availability = entry.get("availability_pct")
    if availability is not None:
        availability = _number(f"{where}: availability_pct", availability)
        if not 0.0 < availability <= 100.0:
            raise ValueError(f"{where}: availability_pct must be above 0 and at most 100, got {availability:g}.")

    modelled = not entry.get("not_yet_modelled", False)
    unknown = [m for m in metrics if m not in METRICS]
    if modelled and unknown:
        raise ValueError(
            f"{where}: unknown metrics {unknown}. Available: {sorted(METRICS)}. "
            "If src/ can't calculate it yet, add 'not_yet_modelled: true'."
        )
    if not modelled and not unknown:
        raise ValueError(f"{where}: src/ calculates {metrics}, so remove not_yet_modelled.")
    if modelled and value < 0.0:
        raise ValueError(f"{where}: {limit} must be 0 or more, got {value:g}.")
    for name in metrics:
        metric = METRICS.get(name)
        if metric is None:
            continue
        if entry["unit"] != metric.unit:
            raise ValueError(f"{where}: {name} is in {metric.unit}, not {entry['unit']}.")
        if limit != metric.limit:
            raise ValueError(f"{where}: {name} needs {metric.limit}, not {limit}.")
        if metric.over_time and availability is None:
            raise ValueError(f"{where}: {name} changes with time, so give availability_pct.")
        if not metric.over_time and availability is not None:
            raise ValueError(f"{where}: {name} is one value per design, so remove availability_pct.")
    return Requirement(
        entry["id"], entry["name"], entry["category"], tuple(metrics), limit, value, entry["unit"],
        availability, entry["source"], entry["placeholder"], modelled,
    )


def load_requirements(cfg: Dict[str, Any]) -> Requirements:
    """The requirements a config points to. Raises if the file has a mistake."""
    name = cfg.get("requirements")
    if not isinstance(name, str) or not name:
        raise ValueError("Config needs a requirements file, e.g. 'requirements: requirements/lunar.yaml'.")
    path = ROOT / name  # an absolute path stays as it is
    if not path.is_file():
        raise FileNotFoundError(f"Requirements file not found: {path}. Give its path from the repo root.")
    try:
        raw = load_yaml(path)
        if not isinstance(raw, dict):
            raise ValueError("expected a 'requirements' list.")
        check_keys("Top level", raw, ("requirements",))
        entries = raw.get("requirements")
        if not isinstance(entries, list) or not entries:
            raise ValueError("expected a 'requirements' list with at least one entry.")
        items = tuple(_parse(f"Requirement {i}", entry) for i, entry in enumerate(entries, 1))
        ids = [r.id.lower() for r in items]
        repeated = sorted({r.id for r in items if ids.count(r.id.lower()) > 1})
        if repeated:
            raise ValueError(f"ids used more than once: {repeated}.")
        missing = [m for m in CORE_METRICS if not any(r.modelled and m in r.metrics for r in items)]
        if missing:
            raise ValueError(f"no requirement uses {missing}. The result columns need a limit for each.")
    except ValueError as e:
        raise ValueError(f"{path.name}: {e}") from e
    return Requirements(items)
