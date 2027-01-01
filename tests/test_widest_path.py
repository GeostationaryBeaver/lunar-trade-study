"""The relay route search in widest_path_dte.py."""
import math
from itertools import permutations

import numpy as np
import pytest

from widest_path_dte import MAX_RELAYS, widest_path_rate_bps


def _network(rng, n, density, ties, sinks=("E",)):
    """Random one-way hop rates between n nodes, and from some of them to each sink."""
    draw = (lambda: float(rng.integers(1, 4))) if ties else (lambda: float(rng.random()))
    nodes = [f"n{i}" for i in range(n)]
    hops = {(a, b): draw() if rng.random() < density else 0.0 for a, b in permutations(nodes, 2)}
    hops.update({(a, s): draw() if rng.random() < 0.3 else 0.0 for a in nodes for s in sinks})
    return nodes, hops


def _route_rate(hops, route):
    return min(hops.get(hop, 0.0) for hop in zip(route, route[1:]))


def _by_brute_force(hops, source, relays, sinks, max_relays):
    """Best rate over every route, and the fewest relays that reach it."""
    best = (0.0, 0)
    for k in range(min(max_relays, len(relays)) + 1):
        for middle in permutations(relays, k):
            for sink in sinks:
                rate = _route_rate(hops, (source, *middle, sink))
                if rate > best[0]:
                    best = (rate, k)
    return best


@pytest.mark.parametrize("n, density, cases", [(5, 0.9, 300), (6, 0.5, 200), (8, 0.25, 25)])
@pytest.mark.parametrize("ties", [False, True])
def test_best_route_matches_trying_every_route(n, density, cases, ties):
    rng = np.random.default_rng(n)
    limited = 0
    for case in range(cases):
        sinks = ("E", "F") if case % 3 == 0 else ("E",)
        (source, *relays), hops = _network(rng, n, density, ties, sinks)
        full = _by_brute_force(hops, source, relays, sinks, n)[0]
        for max_relays in (0, 1, 2, 3, MAX_RELAYS):
            rate, route = widest_path_rate_bps(hops, [source], relays, list(sinks), max_relays)
            want, fewest = _by_brute_force(hops, source, relays, sinks, max_relays)
            assert rate == want
            limited += want < full
            if rate == 0.0:
                assert route == "none"
                continue
            route = route.split("->")
            assert route[0] == source and route[-1] in sinks and len(set(route)) == len(route)
            assert len(route) - 2 == fewest  # a tie goes to the shorter route
            assert _route_rate(hops, route) == rate
    assert limited > 10  # the limit matters in some of these


def test_six_relays_are_allowed_by_default_and_seven_are_not():
    assert MAX_RELAYS == 6
    for relays in (4, 6, 7):
        names = [f"n{i}" for i in range(relays + 1)]
        hops = {hop: 5.0 for hop in zip(names, [*names[1:], "E"])}
        found = widest_path_rate_bps(hops, names[:1], names[1:], ["E"])
        assert found == ((5.0, "->".join([*names, "E"])) if relays <= 6 else (0.0, "none"))
        assert widest_path_rate_bps(hops, names[:1], names[1:], ["E"], max_relays=relays)[0] == 5.0


def test_several_sources_share_nothing():
    """A fast arrival from one source must not hide a route from another."""
    hops = {("a", "r"): 9.0, ("b", "r"): 3.0, ("r", "E"): 9.0, ("b", "E"): 1.0}
    assert widest_path_rate_bps(hops, ["a", "b"], ["r"], ["E"]) == (9.0, "a->r->E")
    assert widest_path_rate_bps(hops, ["b"], ["r"], ["E"]) == (3.0, "b->r->E")


def test_missing_nodes_give_no_route():
    hops = {("a", "r"): 2.0, ("r", "E"): 2.0}
    assert widest_path_rate_bps(hops, [], ["r"], ["E"]) == (0.0, "none")
    assert widest_path_rate_bps(hops, ["a"], ["r"], []) == (0.0, "none")
    assert widest_path_rate_bps(hops, ["a"], [], ["E"]) == (0.0, "none")
    assert widest_path_rate_bps({**hops, ("a", "r"): math.inf}, ["a"], ["r"], ["E"]) == (2.0, "a->r->E")
