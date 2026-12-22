"""
fix_constellation_ids.py

Add R0 RAAN field to old constellation_ids that are missing it.

Usage:
    python fix_constellation_ids.py input.csv -o output.csv
    python fix_constellation_ids.py input.csv  # overwrites input
"""

import argparse
import re
import sys
from pathlib import Path

import pandas as pd


def fix_constellation_id(cid: str) -> str:
    """
    Insert R0 after inclination if RAAN is missing.

    Old: S1(15000km_e0.0_60deg_4x3F0_WALKER_SAT)
    New: S1(15000km_e0.0_60deg_R0_4x3F0_WALKER_SAT)
    """
    # Pattern: digits followed by "deg_" then digits followed by "x"
    # Only replace if there's no _R already there
    return re.sub(r"(\d+deg)_(\d+x)", r"\1_R0_\2", cid)


def main():
    parser = argparse.ArgumentParser(
        description="Add R0 RAAN to old constellation_ids."
    )
    parser.add_argument("input_file", help="Input CSV file")
    parser.add_argument(
        "--output", "-o", help="Output CSV file (default: overwrite input)"
    )

    args = parser.parse_args()

    input_path = Path(args.input_file)
    if not input_path.exists():
        print(f"Error: File not found: {args.input_file}")
        sys.exit(1)

    output_path = Path(args.output) if args.output else input_path

    # Read CSV handling variable column counts
    with open(input_path, "r") as f:
        lines = f.readlines()

    # Parse header
    header = lines[0].strip().split(",")

    # Find max columns needed
    max_cols = max(len(line.strip().split(",")) for line in lines)

    # Extend header if needed
    while len(header) < max_cols:
        header.append(f"spacecraft_{(len(header) - 27) // 7}_extra")

    # Parse data rows
    data = []
    for line in lines[1:]:
        row = line.strip().split(",")
        # Pad row to max_cols
        while len(row) < max_cols:
            row.append("")
        data.append(row)

    df = pd.DataFrame(data, columns=header)

    # Count how many need fixing
    needs_fix = df["constellation_id"].str.contains(r"\d+deg_\d+x", regex=True)
    n_fixed = needs_fix.sum()

    # Apply fix
    df["constellation_id"] = df["constellation_id"].apply(fix_constellation_id)

    df.to_csv(output_path, index=False)

    print(f"Fixed {n_fixed}/{len(df)} constellation_ids")
    print(f"Saved: {output_path}")


if __name__ == "__main__":
    main()
