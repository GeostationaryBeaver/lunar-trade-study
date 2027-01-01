"""Filling one plane, and the opt-in walker layout."""

import numpy as np
import pytest

from ephemeris import MOON_MU_KM3_S2, get_states, utc_to_et
from fill import closest_approach_km, even_phases, walker_layout
from orbits import KeplerOrbit
from test_constellation import config, load  # noqa: F401  (load is a fixture)

FROZEN = KeplerOrbit("frozen", 6540.0, 0.6, 56.0, 10.0, 90.0)
LOW = KeplerOrbit("low", 2237.4, 0.0, 60.0)


def one_shell(**layout):
    return [{"name": "A", "orbit": "frozen", "spacecraft": "SAT_1", **layout}]


def test_filled_satellites_follow_each_other_at_equal_times(load):
    """Each one must reach the place of the one ahead exactly a quarter period later."""
    (c,) = load(config(shells=one_shell(fill={"sats": 4, "start_phase": 0.1})))
    sats = c.to_satellite_dicts()
    period = 2 * np.pi * np.sqrt(6540.0**3 / MOON_MU_KM3_S2)
    et = utc_to_et("2024-01-01T00:00:00")
    t = et + np.linspace(0, period, 50)
    now, _ = get_states(sats, t, epoch_et=et)
    later, _ = get_states(sats, t + period / 4, epoch_et=et)
    for j in range(4):
        np.testing.assert_allclose(later[:, j], now[:, (j + 1) % 4], atol=1e-5)


def test_fill_never_moves_planes(load):
    """Filling uses the plane it is given, and only walker adds planes."""
    (c,) = load(config(shells=one_shell(fill={"sats": 6})))
    assert {s["raan_deg"] for s in c.to_satellite_dicts()} == {10.0}
    planes = [{"fill": {"sats": 2}}, {"raan_offset_deg": 37, "fill": {"sats": 3, "start_phase": 0.2}}]
    (c,) = load(config(shells=one_shell(planes=planes)))
    assert [s["raan_deg"] for s in c.to_satellite_dicts()] == [10, 10, 47, 47, 47]
    assert c.shells[0].planes[1].phases == pytest.approx((0.2, 0.2 + 1 / 3, 0.2 + 2 / 3))


@pytest.mark.parametrize("orbit", [FROZEN, LOW])
@pytest.mark.parametrize("planes, sats", [(3, 1), (3, 5), (4, 2), (6, 4)])
def test_walker_is_rotationally_symmetric(orbit, planes, sats):
    layout = walker_layout(orbit, planes, sats)
    np.testing.assert_allclose([o for o, _ in layout], 360 * np.arange(planes) / planes)
    starts = np.array([p[0] for _, p in layout])
    step = (starts[1] - starts[0]) * sats
    for k, (_, phases) in enumerate(layout):
        p = np.sort(phases)
        np.testing.assert_allclose(np.diff(np.append(p, p[0] + 1)), 1 / sats)
        # Going once round the planes must come back to the first plane's pattern
        assert ((starts[(k + 1) % planes] - starts[k]) * sats - step + 0.5) % 1 - 0.5 == pytest.approx(0, abs=1e-9)


def test_near_polar_walker_planes_do_not_coincide():
    polar = KeplerOrbit("polar", 2237.4, 0.0, 90.0)
    assert [o for o, _ in walker_layout(polar, 2, 3)] == [0, 90]
    assert [o for o, _ in walker_layout(polar, 3, 3)] == [0, 120, 240]  # an odd number never coincides


@pytest.mark.parametrize("inc", [30.0, 56.0, 85.0, 90.0, 120.0])
@pytest.mark.parametrize("ecc", [0.0, 0.5])
@pytest.mark.parametrize("planes, sats", [(2, 3), (3, 3), (4, 2), (3, 5)])
def test_walker_satellites_keep_their_distance(inc, ecc, planes, sats):
    orbit = KeplerOrbit("o", 5000.0, ecc, inc, 0.0, 90.0)
    layout = walker_layout(orbit, planes, sats)
    same_start = [(o, even_phases(sats)) for o, _ in layout]
    best = closest_approach_km(orbit, layout)
    assert best >= closest_approach_km(orbit, same_start) - 1e-3
    assert best > 50.0


def test_walker_is_refused_where_it_makes_no_sense(load):
    for periapsis, ok in ((149.9, False), (150.0, True)):
        cfg = config(shells=one_shell(walker={"planes": 3, "sats_per_plane": 2}))
        cfg["orbits"]["frozen"].update(sma_km=(1737.4 + periapsis) / 0.4)
        if ok:
            assert len(load(cfg)[0].shells[0].planes) == 3
        else:
            with pytest.raises(ValueError, match="at least 150 km"):
                load(cfg)
    with pytest.raises(ValueError, match="fewer planes"):
        walker_layout(KeplerOrbit("eq", 2237.4, 0.0, 0.0), 3, 2)


def test_counts_can_be_swept(load):
    sweep = one_shell(walker={"planes": [1, 2], "sats_per_plane": [3, 4]})
    designs = load(config(mode="sweep", shells=sweep))
    assert [(len(c.shells[0].planes), len(c)) for c in designs] == [(1, 3), (1, 4), (2, 6), (2, 8)]
    assert [len(c) for c in load(config(mode="sweep", shells=one_shell(fill={"sats": [2, 5]})))] == [2, 5]
    with pytest.raises(ValueError, match="only modes 'sweep'"):
        load(config(shells=sweep))


@pytest.mark.parametrize(
    "layout",
    [{"fill": x} for x in ({"sats": 0}, {"sats": 2.5}, {"sats": 2, "method": "x"}, {"sats": 2, "planes": 3}, 5)]
    + [{"walker": x} for x in ({"planes": 3}, {"planes": True, "sats_per_plane": 2}, 5)],
)
def test_bad_layouts_raise(load, layout):
    with pytest.raises(ValueError, match=next(iter(layout))):
        load(config(shells=one_shell(**layout)))
