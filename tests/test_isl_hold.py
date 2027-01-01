"""Keep until break, longest-lasting first: when ISLs change, and to what."""

import numpy as np
import pytest

import network_performance as net
from test_links import CONFIG


def link(i, j, gbps=1.0, km=1000.0):
    return net.IslLink(i, j, gbps * 1e9, gbps * 1e9, km)


def left(n, **steps):
    out = np.zeros((n, n), np.uint16)
    for pair, k in steps.items():
        out[int(pair[1]), int(pair[2])] = k
    return out


def pairs(links):
    return {(k.i, k.j) for k in links}


def test_steps_visible_counts_to_the_end_of_each_pass():
    seen = np.array([1, 1, 0, 1, 1, 1, 0], bool)
    feasible = np.zeros((7, 2, 2), bool)
    feasible[:, 0, 1] = seen
    assert net._steps_visible(feasible)[:, 0, 1].tolist() == [2, 1, 0, 3, 2, 1, 0]
    assert net._steps_visible(np.ones((70000, 1, 1), bool))[0, 0, 0] == 65535  # capped, not wrapped


def test_lasting_links_are_preferred_over_fast_ones():
    links = [link(0, 1, gbps=10), link(0, 2, gbps=1), link(1, 2, gbps=1)]
    got = net._update_isl_links(links, [2, 1, 1], set(), left(3, p01=2, p02=50, p12=90))
    assert pairs(got) == {(0, 2), (0, 1)}  # 1-2 lasts longest, but would strand 0
    got = net._update_isl_links(links, [2, 2, 2], set(), left(3, p01=2, p02=50, p12=90))
    assert [(k.i, k.j) for k in got] == [(1, 2), (0, 2), (0, 1)]


def test_links_are_held_until_one_is_lost():
    everything = [link(0, 1), link(1, 2), link(0, 2, gbps=10)]
    held = {(0, 1), (1, 2)}
    long_new = left(3, p01=1, p12=1, p02=99)
    # A faster, longer-lasting link is available, but nothing is broken
    assert pairs(net._update_isl_links(everything, [1, 2, 1], held, long_new)) == held
    # 1-2 is lost: 0-1 is kept, and 2 rejoins through the only end with a terminal
    now = [k for k in everything if (k.i, k.j) != (1, 2)]
    assert pairs(net._update_isl_links(now, [2, 2, 1], held, long_new)) == {(0, 1), (0, 2)}


def test_a_split_network_is_reconsidered_even_if_no_link_was_lost():
    links = [link(0, 1), link(2, 3), link(1, 2)]
    held = {(0, 1), (2, 3)}
    assert pairs(net._update_isl_links(links[:2], [2] * 4, held, left(4))) == held
    assert pairs(net._update_isl_links(links, [2] * 4, held, left(4))) == held | {(1, 2)}


def test_satellites_without_terminals_do_not_force_new_choices(monkeypatch):
    def never(*a, **k):
        raise AssertionError("links were chosen again")

    monkeypatch.setattr(net, "_select_isl_links", never)
    assert pairs(net._update_isl_links([link(0, 1)], [3, 3, 0], {(0, 1)}, left(3, p01=5))) == {(0, 1)}


@pytest.mark.parametrize("failed", [(), (3, 7)])
def test_real_run_holds_links_and_stays_connected(monkeypatch, tmp_path, failed):
    """Through the real network function: limits hold, nothing splits, and links change rarely."""
    import yaml
    from constellation import load_from_yaml_auto
    from roi_coverage import CoverageConfig

    raw = yaml.safe_load(CONFIG.read_text())
    raw["sim_settings"].update(duration_lunar_days=0.05, step_s=200)
    path = tmp_path / "c.yaml"
    path.write_text(yaml.safe_dump(raw))
    constel = load_from_yaml_auto(path)
    names = [s["name"] for s in constel.to_satellite_dicts()]
    raw["satellite_overrides"] = {names[k]: {"crosslink_comms": "none"} for k in failed}
    steps, previous, real = [], [], net._update_isl_links

    def record(links, terminals, held, steps_left):
        out = real(links, terminals, held, steps_left)
        # steps_left must be this step's: a pair in view now lasts at least one step
        assert all(steps_left[k.i, k.j] >= 1 for k in links)
        for k in steps[-1] if steps else []:
            last = previous[-1][k.i, k.j]
            assert steps_left[k.i, k.j] == last - 1 or last == 1
        previous.append(steps_left)
        assert [n == 0 for n in terminals] == [k in failed for k in range(15)]
        assert held == (pairs(steps[-1]) if steps else set())
        degree = np.bincount([x for k in out for x in (k.i, k.j)], minlength=15)
        assert np.all(degree <= terminals)
        label = net._components(out, 15)
        assert len({label[k] for k in range(15) if k not in failed}) == 1
        steps.append(out)
        return out

    monkeypatch.setattr(net, "_update_isl_links", record)
    monkeypatch.chdir(tmp_path)
    net.run_network_throughput_for_constellation(
        cfg_path=path, constel=constel, raw_cfg=raw, cov_cfg=CoverageConfig.from_yaml(str(path)),
        u2u_threshold_mbps=10.0, u2d_threshold_mbps=10.0, dte_emin_deg=0.0,
    )
    new = sum(len(pairs(b) - pairs(a)) for a, b in zip(steps, steps[1:]))
    hours = (len(steps) - 1) * 200 / 3600
    assert len(steps) > 500 and 2 * new / (15 - len(failed)) / hours < 4.0


def test_working_links_are_given_up_only_to_join_groups():
    rng = np.random.default_rng(5)
    given_up = 0
    for _ in range(400):
        n = int(rng.integers(4, 11))
        terminals = [int(x) for x in rng.integers(1, 4, n)]
        every = [link(i, j, gbps=float(rng.uniform(1, 9))) for i in range(n) for j in range(i + 1, n) if rng.random() < 0.5]
        steps_left = rng.integers(1, 50, (n, n)).astype(np.uint16)
        held = pairs(net._update_isl_links([k for k in every if rng.random() < 0.6], terminals, set(), steps_left))
        now = [k for k in every if (k.i, k.j) in held or rng.random() < 0.7]
        got = net._update_isl_links(now, terminals, held, steps_left)
        groups = [len(set(net._components(x, n))) for x in ([k for k in now if (k.i, k.j) in held], got)]
        if not held <= pairs(got):
            given_up += 1
            assert groups[1] < groups[0]
    assert given_up > 10


def test_a_lost_link_is_replaced_even_if_the_network_stays_connected():
    square = [link(0, 1), link(1, 2), link(2, 3), link(0, 3), link(1, 3)]
    got = net._update_isl_links(square[1:], [2] * 4, pairs(square[:4]), left(4))  # 0-1 is lost
    assert pairs(got) == {(1, 2), (2, 3), (0, 3)}  # 1-3 has no terminal free at 3
    got = net._update_isl_links(square[1:], [2, 2, 2, 3], pairs(square[:4]), left(4))
    assert (1, 3) in pairs(got)
