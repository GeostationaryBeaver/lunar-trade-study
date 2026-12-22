#!/usr/bin/env python3
"""
Plot Local Throughput vs PNT Accuracy with Cost as color.

X-axis: Average local throughput (Mbps)
Y-axis: Horizontal position accuracy σ_2D (m)
Color: Launches (cost proxy)
"""

import argparse
import csv
from pathlib import Path
import pandas as pd
import numpy as np
import matplotlib.pyplot as plt
import matplotlib.cm as cm


def main():
    parser = argparse.ArgumentParser(
        description="Plot Throughput vs PNT vs Cost tradespace"
    )
    parser.add_argument("csv", help="Path to compiled results CSV")
    parser.add_argument(
        "--output",
        "-o",
        default="plot/images/throughput_pnt_cost.png",
        help="Output file",
    )
    parser.add_argument(
        "--label",
        "-l",
        choices=["config", "constellation"],
        default="config",
        help="Label source: 'config' for config_name, 'constellation' for constellation_id",
    )
    parser.add_argument(
        "--ylim",
        type=float,
        default=None,
        help="Y-axis upper limit (filters points above)",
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
                launches = float(row[idx_launches])

                rows.append(
                    {
                        "config_name": row[idx_config],
                        "constellation_id": row[idx_constellation],
                        "launches": launches,
                        "avg_throughput": (u2u + u2d) / 2,
                        "pnt_m_p50": pnt,
                    }
                )
            except (IndexError, ValueError) as e:
                continue

    df = pd.DataFrame(rows)

    if df.empty:
        print("No valid results to plot")
        return

    # Filter by ylim if specified
    if args.ylim:
        df = df[df["pnt_m_p50"] <= args.ylim]

    # Filter out no-solution PNT cases
    df = df[df["pnt_m_p50"] < 100000]

    # Extract columns
    x = df["avg_throughput"]
    y = df["pnt_m_p50"]
    cost = df["launches"]
    labels = df["config_name"] if args.label == "config" else df["constellation_id"]

    # Create plot
    fig, ax = plt.subplots(figsize=(10, 7))

    # Scatter with color = cost (lower cost = better = greener)
    scatter = ax.scatter(
        x,
        y,
        s=100,
        c=cost * 100,
        cmap="RdYlGn_r",
        alpha=0.85,
        edgecolors="black",
        linewidths=0.5,
        zorder=3,
    )

    # Colorbar
    cbar = plt.colorbar(scatter, ax=ax, pad=0.02)
    cbar.set_label("% FH Capacity", fontsize=11)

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
            xytext=(-30, 10),
            fontsize=8,
            alpha=0.9,
        )

    ax.set_xlabel("Average Local Throughput (Mbps)", fontsize=12)
    ax.set_ylabel("Horizontal Position Error P50, σ$_{2D}$ (m)", fontsize=12)
    ax.set_title("Throughput vs PNT Performance (colored by cost)", fontsize=14)

    # Set axis limits
    if args.ylim:
        ax.set_ylim(0, args.ylim)
    else:
        ax.set_ylim(0, max(y) * 1.1)
    ax.set_xlim(0, None)

    # Add utopia point (ideal: max throughput, zero error, shown in bottom right)
    ax.scatter(
        [ax.get_xlim()[1] * 0.98],
        [ax.get_ylim()[1] * 0.05],
        marker="*",
        s=300,
        c="gold",
        edgecolors="black",
        linewidths=0.5,
        zorder=5,
    )
    ax.annotate(
        "Utopia Point",
        xy=(ax.get_xlim()[1] * 0.95, ax.get_ylim()[1] * 0.05),
        xytext=(-10, 10),
        textcoords="offset points",
        fontsize=10,
        fontweight="bold",
        ha="center",
    )

    ax.grid(True, alpha=0.3)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)

    plt.tight_layout()

    # Save
    plt.savefig(args.output, dpi=300)
    print(f"Saved: {args.output}")

    plt.show()


if __name__ == "__main__":
    main()
