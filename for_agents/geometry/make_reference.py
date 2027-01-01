"""
Rebuild the test reference data in tests/data/ from the independent oracle.

Run it only when a constant or convention changes on purpose, e.g. the Moon's GM. First
update oracle.py by hand, then run this. It never reads src/, so the tests stay independent.

    python for_agents/geometry/make_reference.py            # compare with the stored files
    python for_agents/geometry/make_reference.py --write    # replace them
"""
import argparse
import json
import math

import numpy as np
import spiceypy as sp

import oracle as o

DATA = o.ROOT / "tests" / "data"
KEYS = ("altitude_km", "eccentricity", "inclination_deg", "raan_deg", "arg_perigee_deg", "true_anomaly_deg")
SITE, ROI_KM, EMIN_DEG = (-85.0, 0.0), 500.0, 15.0
SIGMA_RANGE_M, SIGMA_UP_M = 10.0, 1.0  # the gnss_10m preset


def orbit(*values):
    return dict(zip(KEYS, values))


# 3 planes of 5, as in simple_lunar_config.yaml
WALKER = [
    orbit(500, 0.001, 85, 120 * k, 0, (72 * j + 120 * k) % 360) for k in range(3) for j in range(5)
]
OTHERS = [  # the rest of FLEET in tests/test_reference.py
    orbit(35000, 0.9, 90, 0, 90, 180), orbit(8000, 0.7, 57, 120, 270, 180), orbit(100, 0, 90, 30, 0, 45)
]
NAMED = {
    "config_like": orbit(500, 0.001, 85, 0, 0, 0),
    "elliptic_e07": orbit(8000, 0.7, 57, 120, 270, 180),
    "wrap_725": orbit(1500, 0.1, 60, 725, 400, 500),
    "retro_ecc": orbit(3000, 0.3, 180, 70, 80, 90),
}


def geometry():
    et0 = sp.utc2et("2024-01-01T00:00:00")
    dt = np.arange(16) * 150000.0
    ets = et0 + dt
    walker, walker_v = o.states(WALKER, dt, et0)
    fleet, _ = o.states(WALKER + OTHERS, dt, et0)
    states_r, states_v = o.states(list(NAMED.values()), dt, et0)
    points = o.roi_points(*SITE, ROI_KM)
    site, site_v = o.site_states(points, ets)
    elev, rho = o.elevation(walker, site)
    to_sat = walker[None] - site.transpose(1, 0, 2)[:, :, None]
    e_hat = to_sat / rho[..., None]
    rho_dot = np.sum((walker_v[None] - site_v.transpose(1, 0, 2)[:, :, None]) * e_hat, axis=-1)
    sigma = np.array([
        [o.pnt_sigma2d(e_hat[u, t][elev[u, t] >= EMIN_DEG], site[t, u] / o.R, SIGMA_RANGE_M, SIGMA_UP_M)
         for t in range(len(dt))] for u in range(len(points))
    ])
    n = len(WALKER)
    clear = np.array([
        [[i != j and not o.segment_blocked(r[i], r[j]) for j in range(n)] for i in range(n)] for r in walker
    ])
    earth = o.earth(ets)
    margin, earth_range = o.limb_margin(fleet, earth)
    return dict(
        dt=dt, walker_r=walker, elev_deg=elev, az_deg=o.azimuth(walker, points, ets), rho_km=rho,
        rho_dot_km_s=rho_dot, sigma2d_m=sigma[..., 0], sigma2d_cond=sigma[..., 1], isl_feasible=clear,
        r_earth=earth, earth_margin_deg=margin, earth_range_km=earth_range,
        names=np.array(list(NAMED)), states_r=states_r, states_v=states_v,
    )


def kepler(cases):
    """States in the orbit's own axes, with no frame rotation."""
    out = []
    for c in cases:
        a, e, *angles = (c["sat"][k] for k in KEYS)
        a, (inc, raan, argp, nu) = a + o.R, map(math.radians, angles)
        E = 2 * math.atan2(math.sqrt(1 - e) * math.sin(nu / 2), math.sqrt(1 + e) * math.cos(nu / 2))
        s = sp.conics([a * (1 - e), e, inc, raan, argp, E - e * math.sin(E), 0.0, o.MU], c["t"])
        out.append({**c, "r": s[:3].tolist(), "v": s[3:].tolist()})
    return out


def main():
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--write", action="store_true", help="replace the files in tests/data/")
    write = p.parse_args().write
    npz, js = DATA / "geometry_reference.npz", DATA / "kepler_reference_states.json"
    new, cases = geometry(), json.loads(js.read_text())
    new_cases = kepler(cases)
    with np.load(npz) as z:
        old = dict(z)
    rows = [list(old["names"]).index(n) for n in NAMED]
    for k, v in new.items():
        was = old[k][:, rows] if k.startswith("states_") else old[k]
        if k == "names":
            continue
        if k == "sigma2d_m":
            diff = np.max(np.abs(v / was - 1) / np.maximum(1, 1e-8 * old["sigma2d_cond"]))
            print(f"{k:18} {diff:.2e} relative, scaled by conditioning")
        elif k == "sigma2d_cond":
            print(f"{k:18} {np.max(np.abs(np.log10(v / was))):.2e} in log10")
        elif k == "az_deg":
            print(f"{k:18} {np.max(np.abs((v - was + 180) % 360 - 180)):.2e}")
        else:
            print(f"{k:18} {np.max(np.abs(v.astype(float) - was)):.2e}")
    for k in "rv":
        print(f"kepler {k:11} {max(np.linalg.norm(np.subtract(a[k], b[k])) for a, b in zip(new_cases, cases)):.2e}")
    if write:
        np.savez_compressed(npz, **new)
        js.write_text(json.dumps(new_cases))
        print("written")


if __name__ == "__main__":
    main()
