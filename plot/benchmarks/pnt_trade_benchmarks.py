#!/usr/bin/env python3
"""
Plot PNT tradespace: horizontal position accuracy vs launches.
Simple version with labels only (no Pareto frontier analysis).
"""

import argparse
import csv
import pandas as pd
import matplotlib.pyplot as plt
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description="Plot PNT tradespace")
    parser.add_argument("csv", help="Results CSV file")
    parser.add_argument("-o", "--output", default="plot/images/pnt_tradespace.png")
    parser.add_argument(
        "-l",
        "--label",
        choices=["config", "constellation"],
        default="constellation",
        help="Label source: config name or constellation ID",
    )
    args = parser.parse_args()

    # Load data - handle variable columns by reading as CSV and extracting needed columns
    rows = []
    with open(args.csv, "r") as f:
        reader = csv.reader(f)
        header = next(reader)

        # Find column indices
        idx_config = header.index("config_name")
        idx_constellation = header.index("constellation_id")
        idx_launches = header.index("launches")
        idx_p5 = header.index("pnt_m_p5")
        idx_p50 = header.index("pnt_m_p50")
        idx_p95 = header.index("pnt_m_p95")

        for row in reader:
            try:
                rows.append(
                    {
                        "config_name": row[idx_config],
                        "constellation_id": row[idx_constellation],
                        "launches": float(row[idx_launches]),
                        "pnt_m_p5": float(row[idx_p5]),
                        "pnt_m_p50": float(row[idx_p50]),
                        "pnt_m_p95": float(row[idx_p95]),
                    }
                )
            except (IndexError, ValueError) as e:
                print(f"Skipping row: {e}")
                continue

    df = pd.DataFrame(rows)

    if df.empty:
        print("No valid PNT results to plot")
        return

    # Filter invalid data
    df = df[df["pnt_m_p50"].notna() & (df["pnt_m_p50"] > 0)]

    # Extract data
    x = df["launches"]
    y = df["pnt_m_p50"]

    if args.label == "config":
        labels = df["config_name"]
    else:
        labels = df["constellation_id"]

    # Create plot
    fig, ax = plt.subplots(figsize=(10, 7))

    ax.scatter(x, y, s=80, alpha=0.7, color="steelblue", zorder=3)

    # Add labels with offset to avoid overlaps
    for i, label in enumerate(labels):
        # Clean up label (remove "lit_" prefix)
        clean_label = label.replace("lit_", "").replace("_", " ").title()

        # Default offset
        x_val = x.iloc[i]
        y_val = y.iloc[i]
        x_off, y_off = 8, 4

        # Check if another point is close (within 0.05 launches)
        for j in range(len(x)):
            if i != j and abs(x.iloc[j] - x_val) < 0.05:
                # Offset this label down if it's the second one at similar x
                if i > j:
                    y_off = -15  # adjust as needed

        ax.annotate(
            clean_label,
            (x_val, y_val),
            textcoords="offset points",
            xytext=(x_off, y_off),
            fontsize=9,
        )

    ax.set_xlabel("Launches", fontsize=12)
    ax.set_ylabel("Horizontal Position Accuracy, σ$_{2D}$ (m)", fontsize=12)
    ax.set_title("PNT Performance vs Cost", fontsize=14)

    # Set axis limits
    ax.set_ylim(0, 100)
    ax.set_xlim(0, None)

    # Add utopia point after axis limits are set
    ax.scatter(
        [ax.get_xlim()[1] * 0.02],
        [ax.get_ylim()[1] * 0.02],
        marker="*",
        s=300,
        c="gold",
        edgecolors="black",
        linewidths=0.5,
        zorder=5,
    )
    ax.annotate(
        "Utopia Point",
        xy=(ax.get_xlim()[1] * 0.02, ax.get_ylim()[1] * 0.02),
        xytext=(10, 10),
        textcoords="offset points",
        fontsize=10,
        fontweight="bold",
        ha="left",
    )

    ax.grid(True, alpha=0.3)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)

    plt.tight_layout()

    # Save
    Path(args.output).parent.mkdir(parents=True, exist_ok=True)
    plt.savefig(args.output, dpi=150)
    print(f"Saved: {args.output}")

    plt.show()


if __name__ == "__main__":
    main()
