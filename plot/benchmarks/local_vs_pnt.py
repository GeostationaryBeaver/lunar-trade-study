#!/usr/bin/env python3
"""
Plot Local Throughput vs PNT Accuracy tradespace.

X-axis: Average local throughput (Mbps)
Y-axis: Horizontal position accuracy σ_2D (m)
"""

import argparse
import csv
from pathlib import Path
import pandas as pd
import numpy as np
import matplotlib.pyplot as plt


def main():
    parser = argparse.ArgumentParser(description="Plot Throughput vs PNT tradespace")
    parser.add_argument("csv", help="Path to compiled results CSV")
    parser.add_argument(
        "--output",
        "-o",
        default="plot/images/throughput_vs_pnt.png",
        help="Output file",
    )
    parser.add_argument(
        "--label",
        "-l",
        choices=["config", "constellation"],
        default="constellation",
        help="Label source: 'config' for config_name, 'constellation' for constellation_id",
    )
    args = parser.parse_args()

    # Ensure output directory exists
    Path(args.output).parent.mkdir(parents=True, exist_ok=True)

    # Load data - handle variable columns by reading as CSV
    rows = []
    with open(args.csv, "r") as f:
        reader = csv.reader(f)
        header = next(reader)

        # Find column indices
        idx_config = header.index("config_name")
        idx_constellation = header.index("constellation_id")
        idx_launches = header.index("launches")
        idx_u2u_p50 = header.index("u2u_mbps_p50")
        idx_u2d_p50 = header.index("u2d_mbps_p50")
        idx_pnt_p50 = header.index("pnt_m_p50")

        for row in reader:
            try:
                u2u = float(row[idx_u2u_p50])
                u2d = float(row[idx_u2d_p50])
                pnt = float(row[idx_pnt_p50])

                rows.append(
                    {
                        "config_name": row[idx_config],
                        "constellation_id": row[idx_constellation],
                        "launches": float(row[idx_launches]),
                        "u2u_mbps_p50": u2u,
                        "u2d_mbps_p50": u2d,
                        "avg_throughput": (u2u + u2d) / 2,
                        "pnt_m_p50": pnt,
                    }
                )
            except (IndexError, ValueError) as e:
                continue

    df = pd.DataFrame(rows)

    if df.empty:
        print("No valid results to plot (need both PNT and throughput data)")
        return

    # Extract columns
    x = df["avg_throughput"]
    y = df["pnt_m_p50"]
    labels = df["config_name"] if args.label == "config" else df["constellation_id"]

    # Create plot
    fig, ax = plt.subplots(figsize=(10, 7))

    ax.scatter(x, y, s=80, color="steelblue", alpha=0.8, zorder=3)

    # Add labels
    for i, label in enumerate(labels):
        clean_label = (
            label.replace("S1(", "").replace(")", "").replace("_WALKER_SAT", "")
        )
        if clean_label.startswith("lit_"):
            clean_label = clean_label[4:]
        ax.annotate(
            clean_label,
            (x.iloc[i], y.iloc[i]),
            textcoords="offset points",
            xytext=(-10, -15),
            fontsize=7,
            alpha=0.9,
            ha="right",
            va="top",
            arrowprops=dict(
                arrowstyle="-",
                color="gray",
                alpha=0.4,
                lw=0.5,
            ),
        )

    ax.set_xlabel("Average Local Throughput (Mbps)", fontsize=12)
    ax.set_ylabel("Horizontal Position Accuracy, σ$_{2D}$ (m)", fontsize=12)
    ax.set_title("Local Throughput vs PNT Performance", fontsize=14)

    # Set axis limits
    ax.set_ylim(0, 100)
    ax.set_xlim(0, None)

    ax.grid(True, alpha=0.3)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)

    plt.tight_layout()

    # Save
    plt.savefig(args.output, dpi=150)
    print(f"Saved: {args.output}")

    plt.show()


if __name__ == "__main__":
    main()
