#!/usr/bin/env python3
"""
Classify constellation archetypes from constellation_id field.

Archetypes:
- Sync Only: 0 Walker sats
- Pure Walker: 0 Sync sats
- Minimal Sync + Walker: 2 sync (areo only) + any Walker
- Sync + Small Walker: 3-6 sync + 1-6 Walker
- Sync + Large Walker: 3-6 sync + 7+ Walker
- Large Sync + Walker: 7+ sync + any Walker
"""

import re
import pandas as pd
import sys
from pathlib import Path


def parse_shell_sats(constellation_id: str) -> tuple[int, int]:
    """
    Parse constellation_id and return (sync_sats, walker_sats).

    Sync = satellites at ~17031 km (areostationary altitude)
    Walker = satellites at other altitudes (MEO)
    """
    # Pattern to extract altitude and sat count from each shell
    # Example: S1(17031km_e0.0_0deg_R190_1x2F0C60_AREO_SAT)
    # The 1x2 means 1 plane × 2 sats = 2 total
    shell_pattern = r"S\d+\((\d+)km_[^)]*?_(\d+)x(\d+)F"

    sync_sats = 0
    walker_sats = 0

    for match in re.finditer(shell_pattern, constellation_id):
        altitude_km = int(match.group(1))
        planes = int(match.group(2))
        sats_per_plane = int(match.group(3))
        total_sats = planes * sats_per_plane

        # 17031 km is areostationary altitude (sync orbit)
        # Allow some tolerance for rounding
        if 17000 <= altitude_km <= 17100:
            sync_sats += total_sats
        else:
            walker_sats += total_sats

    return sync_sats, walker_sats


def classify_archetype(sync_sats: int, walker_sats: int) -> str:
    """
    Classify into archetype based on sync and walker sat counts.
    """
    if walker_sats == 0:
        return "Sync Only"
    elif sync_sats == 0:
        return "Pure Walker"
    elif sync_sats <= 2:
        return "Minimal Sync + Walker"
    elif sync_sats <= 6:
        if walker_sats <= 6:
            return "Sync + Small Walker"
        else:
            return "Sync + Large Walker"
    else:  # sync_sats >= 7
        return "Large Sync + Walker"


def add_archetype_column(df: pd.DataFrame) -> pd.DataFrame:
    """
    Add 'archetype' column to dataframe based on constellation_id.
    """
    archetypes = []
    sync_counts = []
    walker_counts = []

    for cid in df["constellation_id"]:
        sync, walker = parse_shell_sats(str(cid))
        sync_counts.append(sync)
        walker_counts.append(walker)
        archetypes.append(classify_archetype(sync, walker))

    df = df.copy()
    df["sync_sats"] = sync_counts
    df["walker_sats"] = walker_counts
    df["archetype"] = archetypes

    return df


def main():
    if len(sys.argv) < 2:
        print("Usage: python classify_archetypes.py <input.csv> [output.csv]")
        print("  If output not specified, adds '_classified' suffix to input name")
        sys.exit(1)

    input_path = Path(sys.argv[1])

    if len(sys.argv) >= 3:
        output_path = Path(sys.argv[2])
    else:
        output_path = (
            input_path.parent / f"{input_path.stem}_classified{input_path.suffix}"
        )

    print(f"Reading: {input_path}")
    df = pd.read_csv(input_path)

    print(f"Classifying {len(df)} constellations...")
    df = add_archetype_column(df)

    # Print summary
    print("\nArchetype distribution:")
    print(df["archetype"].value_counts().to_string())

    print(f"\nWriting: {output_path}")
    df.to_csv(output_path, index=False)

    print("Done!")


if __name__ == "__main__":
    main()
