#!/usr/bin/env python3
"""
csv_to_variants.py

Generate a variants-mode YAML file from a results CSV.
Parses constellation_id to reconstruct shell configurations.

Usage:
    python csv_to_variants.py <input.csv> [output.yaml]
"""

import re
import sys
from pathlib import Path
import pandas as pd
import yaml


def parse_constellation_id(cid: str) -> list[dict]:
    """
    Parse constellation_id string into list of shell dicts.

    Example input:
    S1(17031km_e0.0_0deg_R190_1x2F0C60_AREO_SAT)_S2(15000km_e0.0_55deg_R190_2x3F1_WALKER_SAT)

    Returns list of shell configurations.
    """
    shells = []

    # Pattern: S#(altitude_e#_inc_R#_PxSF#[C#]_ID)
    shell_pattern = r"S(\d+)\((\d+)km_e([\d.]+)_([\d.]+)deg_R(\d+)_(\d+)x(\d+)F(\d+)(C(\d+))?_([A-Z][A-Z0-9_]*)\)"

    for match in re.finditer(shell_pattern, cid):
        shell = {
            "name": f"S{match.group(1)}",
            "altitude_km": int(match.group(2)),
            "eccentricity": float(match.group(3)),
            "inclination_deg": float(match.group(4)),
            "raan_deg": int(match.group(5)),
            "planes": int(match.group(6)),
            "sats_per_plane": int(match.group(7)),
            "F": int(match.group(8)),
            "spacecraft_id": match.group(11),
        }

        if match.group(10):
            shell["longitude_cluster_deg"] = int(match.group(10))

        shells.append(shell)

    return shells


def generate_yaml(df: pd.DataFrame, output_path: Path):
    """Generate variants YAML from DataFrame."""

    # Extract unique spacecraft IDs from all constellation_ids
    all_spacecraft = set()
    for cid in df["constellation_id"].unique():
        shells = parse_constellation_id(cid)
        for sh in shells:
            all_spacecraft.add(sh["spacecraft_id"])

    # Build minimal spacecraft catalog
    spacecraft = [
        {
            "id": sc_id,
            "bus": "unknown",
            "proximity_comms": "unknown",
            "crosslink_comms": "unknown",
            "crosslink_terminals": 0,
            "dte_comms": "unknown",
            "pnt_payload": "unknown",
        }
        for sc_id in sorted(all_spacecraft)
    ]

    config = {
        "mode": "variants",
        "spacecraft": spacecraft,
        "variants": [],
    }

    # Generate variants from unique constellation_ids
    seen = set()
    for _, row in df.iterrows():
        cid = row["constellation_id"]
        if cid in seen:
            continue
        seen.add(cid)

        shells = parse_constellation_id(cid)
        if not shells:
            print(f"Warning: Could not parse: {cid}")
            continue

        # Use config_name from CSV
        name = row["config_name"]

        config["variants"].append(
            {
                "name": name,
                "shells": shells,
            }
        )

    with open(output_path, "w") as f:
        yaml.dump(config, f, default_flow_style=False, sort_keys=False)

    print(f"Generated {len(config['variants'])} variants")
    print(f"Spacecraft: {[s['id'] for s in spacecraft]}")
    print(f"Saved: {output_path}")


def main():
    if len(sys.argv) < 2:
        print("Usage: python csv_to_variants.py <input.csv> [output.yaml]")
        sys.exit(1)

    input_path = Path(sys.argv[1])
    output_path = (
        Path(sys.argv[2]) if len(sys.argv) >= 3 else input_path.with_suffix(".yaml")
    )

    print(f"Reading: {input_path}")
    df = pd.read_csv(input_path)
    print(f"Rows: {len(df)}")

    generate_yaml(df, output_path)


if __name__ == "__main__":
    main()
