#!/usr/bin/env python3
"""
Plot Communications Performance vs Cost tradespace from literature comparison CSV.

X-axis: Launches (cost proxy)
Y-axis: Average % time meeting threshold across u2u, u2d, and dte metrics
"""

import argparse
import csv
import pandas as pd
import matplotlib.pyplot as plt


def main():
    parser = argparse.ArgumentParser(description="Plot Comm Performance vs Cost tradespace")
    parser.add_argument("csv", help="Path to compiled results CSV")
    parser.add_argument("--output", "-o", default="comm_tradespace.png", help="Output file")
    args = parser.parse_args()

    # Load data - handle variable columns by reading as CSV and extracting needed columns
    rows = []
    with open(args.csv, 'r') as f:
        reader = csv.reader(f)
        header = next(reader)

        # Find column indices
        idx_config = header.index("config_name")
        idx_launches = header.index("launches")
        idx_u2u_pct = header.index("u2u_pct_threshold")
        idx_u2d_pct = header.index("u2d_pct_threshold")
        idx_dte_pct = header.index("dte_pct_threshold")

        for row in reader:
            u2u_pct = float(row[idx_u2u_pct])
            u2d_pct = float(row[idx_u2d_pct])
            dte_pct = float(row[idx_dte_pct])
            avg_pct = (u2u_pct + u2d_pct + dte_pct) / 3.0

            rows.append({
                "config_name": row[idx_config],
                "launches": float(row[idx_launches]),
                "u2u_pct": u2u_pct,
                "u2d_pct": u2d_pct,
                "dte_pct": dte_pct,
                "avg_pct": avg_pct,
            })

    df = pd.DataFrame(rows)

    # Extract columns
    x = df["launches"]
    y = df["avg_pct"]
    labels = df["config_name"]

    # Create figure
    fig, ax = plt.subplots(figsize=(10, 7))

    # Plot points
    ax.scatter(x, y, s=80, color="steelblue", alpha=0.8, zorder=3)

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
                    y_off = -15

        ax.annotate(
            clean_label,
            (x_val, y_val),
            textcoords="offset points",
            xytext=(x_off, y_off),
            fontsize=9,
        )

    # Formatting
    ax.set_xlabel("Launches", fontsize=12)
    ax.set_ylabel("Avg. % Time Meeting Threshold (U2U, U2D, DTE)", fontsize=12)
    ax.set_title("Communications Performance vs Cost Tradespace", fontsize=14)

    ax.set_xlim(0, None)
    ax.set_ylim(0, 105)

    ax.grid(True, alpha=0.3)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)

    plt.tight_layout()
    plt.savefig(args.output, dpi=150)
    print(f"Saved: {args.output}")
    plt.show()


if __name__ == "__main__":
    main()
