"""
Where main.py spends its time, by stage, excluding time spent in other listed stages.

    python for_agents/perf/profile_stages.py [config] [--mc N]     # --mc: N Monte Carlo samples

Runs twice: cold, then with the ISL file saved by the first run.
"""
import argparse, collections, contextlib, functools, io, sys, time
from pathlib import Path

from common import CONFIG, enter_scratch_dir
import yaml

import cost, dte_performance as dte, ephemeris, isl_performance as isl, main as M  # noqa: E401
import network_performance as net, pnt_performance as pnt, power, roi_coverage as roi

spent, calls, stack = collections.defaultdict(float), collections.Counter(), []


def stage(label, name, *modules):
    """Time modules[0].name, and replace every imported reference to it."""
    f = getattr(modules[0], name)

    @functools.wraps(f)
    def timed(*a, **k):
        start = time.perf_counter()
        stack.append(0.0)
        try:
            return f(*a, **k)
        finally:
            total = time.perf_counter() - start
            spent[label] += total - stack.pop()
            calls[label] += 1
            if stack:
                stack[-1] += total

    for m in modules:
        assert getattr(m, name) is f, f"{m.__name__}.{name} is a different function"
        setattr(m, name, timed)


stage("satellite states", "get_states", ephemeris, isl, dte, roi)
stage("sites", "_site_states", roi)
stage("Earth visibility", "_earth_links", dte)
stage("user visibility dicts", "simulate_visible_ephemerides_roi", roi, net, pnt, power)
stage("ISL pair check", "_pairwise_visibility_one_step", isl)
stage("ISL file: write", "export_isl_primitives", isl, net)
stage("ISL file: read", "_load_isl_npz", net)
stage("ISL capacity", "_candidate_isl_links", net)
stage("ISL link selection", "_update_isl_links", net)
stage("ISL steps in view", "_steps_visible", net)
stage("routing to DTE", "_widest_path_to_sinks", net)
stage("routing to users", "_widest_path_to_user", net)
stage("network: rest, incl. proximity rates", "run_network_throughput_for_constellation", net, M)
stage("DTE rates", "run_dte_for_constellation", dte, M)
stage("PNT solve", "_compute_pnt_timeseries", pnt)
stage("PNT: rest", "run_pnt_for_constellation", pnt, M)
stage("cost and power", "run_cost_for_constellation", cost, M)
stage("main: rest", "main", M)

if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("config", nargs="?", type=lambda p: Path(p).resolve(), default=CONFIG[15])
    ap.add_argument("--mc", type=int, default=0)
    a = ap.parse_args()
    raw = yaml.safe_load(a.config.read_text())
    if a.mc:
        raw["monte_carlo"].update(enabled=True, n_samples=a.mc)
    enter_scratch_dir()
    Path("profile.yaml").write_text(yaml.safe_dump(raw))
    sys.argv = ["main.py", "profile.yaml"]
    for run in ("cold", "ISL file saved"):
        spent.clear(), calls.clear()
        with contextlib.redirect_stdout(io.StringIO()):
            M.main()
        total = sum(spent.values())
        print(f"\n{run}: {total:.2f} s" + (f", {a.mc} samples" if a.mc else ""))
        for k, v in sorted(spent.items(), key=lambda x: -x[1]):
            print(f"{v:9.3f} s {100 * v / total:5.1f}%  n={calls[k]:<8d} {k}", flush=True)
