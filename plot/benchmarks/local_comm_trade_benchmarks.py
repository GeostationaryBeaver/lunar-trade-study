#!/usr/bin/env python3
"""
Plot Local Communications Throughput vs Cost tradespace from literature comparison CSV.

X-axis: Launches (cost proxy)
Y-axis: Average of u2u and u2d P50 throughput (Mbps)
"""

import argparse
import csv
import pandas as pd
import matplotlib.pyplot as plt
import mplcursors


def main():
    parser = argparse.ArgumentParser(
        description="Plot Local Comm Throughput vs Cost tradespace"
    )
    parser.add_argument("csv", help="Path to compiled results CSV")
    parser.add_argument(
        "--output",
        "-o",
        default="plot/images/local_comm_tradespace.png",
        help="Output file",
    )
    parser.add_argument(
        "--ymax", type=float, default=None, help="Y-axis maximum (Mbps)"
    )
    parser.add_argument(
        "--label",
        "-l",
        choices=["config", "constellation"],
        default="constellation",
        help="Label source: 'config' for config_name, 'constellation' for constellation_id",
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
        idx_u2u_p50 = header.index("u2u_mbps_p50")
        idx_u2d_p50 = header.index("u2d_mbps_p50")

        for row in reader:
            u2u_p50 = float(row[idx_u2u_p50])
            u2d_p50 = float(row[idx_u2d_p50])
            avg_p50 = (u2u_p50 + u2d_p50) / 2.0

            rows.append(
                {
                    "config_name": row[idx_config],
                    "constellation_id": row[idx_constellation],
                    "launches": float(row[idx_launches]),
                    "u2u_p50": u2u_p50,
                    "u2d_p50": u2d_p50,
                    "avg_p50": avg_p50,
                }
            )

    df = pd.DataFrame(rows)

    # Extract columns
    x = df["launches"]
    y = df["avg_p50"]
    labels = df["config_name"] if args.label == "config" else df["constellation_id"]

    # Create figure
    fig, ax = plt.subplots(figsize=(10, 7))

    # Plot points
    scatter = ax.scatter(x, y, s=80, color="steelblue", alpha=0.8, zorder=3)

    # Add interactive hover cursor
    cursor = mplcursors.cursor(scatter, hover=True)

    @cursor.connect("add")
    def on_add(sel):
        i = sel.index
        sel.annotation.set_text(
            f"{labels.iloc[i]}\n"
            f"Launches: {x.iloc[i]:.2f}\n"
            f"U2U: {df['u2u_p50'].iloc[i]:.1f} Mbps\n"
            f"U2D: {df['u2d_p50'].iloc[i]:.1f} Mbps\n"
            f"Avg: {y.iloc[i]:.1f} Mbps"
        )
        sel.annotation.get_bbox_patch().set_alpha(0.9)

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
                    y_off = +10  # adjust as needed

        ax.annotate(
            clean_label,
            (x_val, y_val),
            textcoords="offset points",
            xytext=(x_off, y_off),
            fontsize=9,
        )

    ax.scatter(
        [ax.get_xlim()[1] * 0.05],
        [ax.get_ylim()[1] * 0.98],
        marker="*",
        s=300,
        c="gold",
        edgecolors="black",
        linewidths=0.5,
        zorder=5,
    )
    ax.annotate(
        "Utopia Point",
        xy=(ax.get_xlim()[1] * 0.1, ax.get_ylim()[1] * 0.95),
        xytext=(-10, 10),
        textcoords="offset points",
        fontsize=10,
        fontweight="bold",
        ha="center",
    )

    # Formatting
    ax.set_xlabel("Launches", fontsize=12)
    ax.set_ylabel("Avg. Local Throughput P50 (Mbps)", fontsize=12)
    ax.set_title("Local Communications vs Cost Tradespace", fontsize=14)

    ax.set_xlim(0, None)
    if args.ymax:
        ax.set_ylim(0, args.ymax)
    else:
        ax.set_ylim(0, None)

    ax.grid(True, alpha=0.3)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)

    plt.tight_layout()
    plt.savefig(args.output, dpi=150)
    print(f"Saved: {args.output}")
    plt.show()


if __name__ == "__main__":
    main()
