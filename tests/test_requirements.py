"""The requirements file: what it accepts, and the mistakes it stops."""

import numpy as np
import pytest
import yaml

from requirements import METRICS, load_requirements, score

SHIPPED = "requirements/lunar.yaml"
SCIENCE = dict(
    id="SCI-01", name="Ice map resolution", category="science", metrics=["ice_map_m"], at_most=5, unit="m",
    source="test", placeholder=True, not_yet_modelled=True,
)
MASS = dict(
    id="MASS-01", name="Wet mass", category="mass", metrics=["total_wet_mass_kg"], at_most=4000, unit="kg",
    source="test", placeholder=True,
)


def _entries():
    """Three requirements like the original ones, whatever the shipped file holds now."""
    base = dict(source="test", placeholder=True, availability_pct=95)
    return [
        dict(base, id="COMM-01", name="User data rate", category="comms", metrics=["u2u_mbps", "u2d_mbps"],
             at_least=10, unit="Mbps"),
        dict(base, id="COMM-02", name="Earth data rate", category="comms", metrics=["dte_mbps"], at_least=10, unit="Mbps"),
        dict(base, id="PNT-01", name="Position", category="pnt", metrics=["pnt_m"], at_most=10, unit="m"),
    ]


def _load(tmp_path, entries):
    path = tmp_path / "reqs.yaml"
    path.write_text(yaml.safe_dump({"requirements": entries}))
    return load_requirements({"requirements": str(path)})


def test_the_shipped_file_loads():
    """Its contents are the user's to change, so this doesn't check them."""
    assert load_requirements({"requirements": SHIPPED}).items


def test_an_entry_is_read_as_written(tmp_path):
    first = _load(tmp_path, _entries()).items[0]
    assert (first.id, first.metrics, first.limit, first.value, first.availability_pct) == (
        "COMM-01", ("u2u_mbps", "u2d_mbps"), "at_least", 10.0, 95.0,
    )
    assert first.text == "COMM-01 User data rate: at least 10 Mbps, 95% of the time (placeholder)"


def test_the_path_is_from_the_repo_root_wherever_the_run_starts(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert load_requirements({"requirements": SHIPPED}).items


def test_new_requirements_leave_the_existing_ones_alone(tmp_path):
    before = _load(tmp_path, _entries()).items
    after = _load(tmp_path, [*_entries(), SCIENCE, MASS]).items
    assert after[:3] == before
    assert [(r.id, r.modelled, r.availability_pct) for r in after[3:]] == [
        ("SCI-01", False, None), ("MASS-01", True, None),
    ]


def test_the_first_requirement_on_a_metric_sets_its_main_limit(tmp_path):
    second = {**_entries()[0], "id": "COMM-09", "at_least": 50}
    assert _load(tmp_path, [*_entries(), second]).limit_for("u2u_mbps") == 10.0
    assert _load(tmp_path, [second, *_entries()]).limit_for("u2u_mbps") == 50.0


@pytest.mark.parametrize(
    "change, message",
    [
        ({"id": "pnt-01"}, "more than once"),
        ({"id": "COMM 01"}, "letters, digits"),
        ({"metrics": ["u2u_mpbs", "u2d_mbps"]}, "unknown metrics .*u2u_mpbs"),
        ({"metrics": "u2u_mbps"}, "must be a list"),
        ({"metrics": ["u2u_mbps", "u2u_mbps"]}, "twice"),
        ({"unit": "Gbps"}, "is in Mbps, not Gbps"),
        ({"at_most": 10}, "exactly one"),
        ({"at_least": None}, "finite number"),
        ({"at_least": "10"}, "finite number"),
        ({"at_least": float("nan")}, "finite number"),
        ({"at_least": 10**400}, "finite number"),
        ({"at_least": -10}, "0 or more"),
        ({"availability_pct": None}, "give availability_pct"),
        ({"availability_pct": 0}, "above 0"),
        ({"availability_pct": 101}, "above 0"),
        ({"placeholder": "yes"}, "true or false"),
        ({"source": None}, r"missing \['source'\]"),
        ({"at_lest": 10}, "unknown keys"),
        ({"not_yet_modelled": True}, "remove not_yet_modelled"),
        ({"metrics": ["u2u_mbps"]}, r"no requirement uses \['u2d_mbps'\]"),
    ],
)
def test_mistakes_stop_the_run(tmp_path, change, message):
    entries = _entries()
    entries[0].update(change)
    with pytest.raises(ValueError, match=message) as e:
        _load(tmp_path, entries)
    assert "reqs.yaml" in str(e.value)


def test_a_limit_in_the_wrong_direction_is_rejected(tmp_path):
    entries = _entries()
    entries[2]["at_least"] = entries[2].pop("at_most")
    with pytest.raises(ValueError, match="pnt_m needs at_most"):
        _load(tmp_path, entries)


def test_one_value_per_design_takes_no_availability(tmp_path):
    with pytest.raises(ValueError, match="remove availability_pct"):
        _load(tmp_path, [*_entries(), {**MASS, "availability_pct": 95}])


@pytest.mark.parametrize("cfg", [{}, {"requirements": None}, {"requirements": []}])
def test_a_config_must_name_a_file(cfg):
    with pytest.raises(ValueError, match="needs a requirements file"):
        load_requirements(cfg)


def test_a_missing_file_and_repeated_keys_are_reported(tmp_path):
    with pytest.raises(FileNotFoundError, match="from the repo root"):
        load_requirements({"requirements": "requirements/nope.yaml"})
    path = tmp_path / "twice.yaml"
    path.write_text("requirements:\n  - id: A\n    id: B\n")
    with pytest.raises(ValueError, match="twice.yaml: Line 2: repeated keys"):
        load_requirements({"requirements": str(path)})


@pytest.mark.parametrize("text", ["", "[]", "requirements: []", "requirements: 3", "- a", "requirements: [3]", "other: 1"])
def test_a_malformed_file_is_rejected(tmp_path, text):
    path = tmp_path / "bad.yaml"
    path.write_text(text)
    with pytest.raises(ValueError, match="bad.yaml"):
        load_requirements({"requirements": str(path)})


# ---------------------------- Scoring ----------------------------

GOOD = {"u2u_mbps": [10, 10, 10, 10], "u2d_mbps": [10, 50, 10, 99]}


def _scores(tmp_path, entries, values):
    return [(s.value, s.status) for s in (score(r, values) for r in _load(tmp_path, entries).items)]


def test_a_limit_counts_as_met_when_equal_and_the_worst_metric_decides(tmp_path):
    values = {**GOOD, "dte_mbps": [10] * 19 + [9.99], "pnt_m": [10.0] * 18 + [10.01] * 2}
    assert _scores(tmp_path, _entries(), values) == [(100.0, "pass"), (95.0, "pass"), (90.0, "fail")]
    values["u2d_mbps"] = [0, 50, 10, 99]
    assert _scores(tmp_path, _entries(), values)[0] == (75.0, "fail")


def test_single_values_and_requirements_not_modelled_yet(tmp_path):
    values = {**GOOD, "dte_mbps": [10], "pnt_m": [1], "total_wet_mass_kg": 4000.0}
    entries = [*_entries(), MASS, SCIENCE]
    assert _scores(tmp_path, entries, values)[3:] == [(4000.0, "pass"), (None, "not evaluated")]
    values["total_wet_mass_kg"] = 4000.1
    assert _scores(tmp_path, entries, values)[3] == (4000.1, "fail")


def test_no_samples_is_a_fail_and_a_missing_metric_is_an_error(tmp_path):
    values = {**GOOD, "dte_mbps": np.array([]), "pnt_m": [1]}
    assert _scores(tmp_path, _entries(), values)[1] == (0.0, "fail")
    del values["pnt_m"]
    with pytest.raises(KeyError):
        _scores(tmp_path, _entries(), values)


def test_a_single_value_metric_rejects_one_value_per_sample():
    from types import SimpleNamespace

    metric = METRICS["launches"]
    one = SimpleNamespace(launches_required=2.0)
    assert metric.values({"cost": [one]}) == 2.0
    with pytest.raises(ValueError, match="one per design"):
        metric.values({"cost": [one, one]})


def test_every_metric_names_a_real_output():
    from cost import ConstellationCostSummary
    from dte_performance import DteMetrics
    from network_performance import ConstellationNetworkMetrics
    from pnt_performance import PntMetrics

    outputs = dict(network=ConstellationNetworkMetrics, dte=DteMetrics, pnt=PntMetrics, cost=ConstellationCostSummary)
    for name, metric in METRICS.items():
        part, field = metric.source.split(".")
        assert field in outputs[part].__dataclass_fields__, name
        assert metric.over_time == (part != "cost"), name
