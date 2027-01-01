"""Filling one plane."""

import numpy as np
import pytest

from ephemeris import MOON_MU_KM3_S2, get_states, utc_to_et
from test_constellation import config, load  # noqa: F401  (load is a fixture)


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
    """Filling uses the plane it is given."""
    (c,) = load(config(shells=one_shell(fill={"sats": 6})))
    assert {s["raan_deg"] for s in c.to_satellite_dicts()} == {10.0}
    planes = [{"fill": {"sats": 2}}, {"raan_offset_deg": 37, "fill": {"sats": 3, "start_phase": 0.2}}]
    (c,) = load(config(shells=one_shell(planes=planes)))
    assert [s["raan_deg"] for s in c.to_satellite_dicts()] == [10, 10, 47, 47, 47]
    assert c.shells[0].planes[1].phases == pytest.approx((0.2, 0.2 + 1 / 3, 0.2 + 2 / 3))


def test_counts_can_be_swept(load):
    sweep = one_shell(fill={"sats": [2, 5]})
    assert [len(c) for c in load(config(mode="sweep", shells=sweep))] == [2, 5]
    with pytest.raises(ValueError, match="only modes 'sweep'"):
        load(config(shells=sweep))


@pytest.mark.parametrize(
    "layout",
    [{"fill": x} for x in ({"sats": 0}, {"sats": 2.5}, {"sats": 2, "method": "x"}, {"sats": 2, "planes": 3}, 5)],
)
def test_bad_layouts_raise(load, layout):
    with pytest.raises(ValueError, match=next(iter(layout))):
        load(config(shells=one_shell(**layout)))
