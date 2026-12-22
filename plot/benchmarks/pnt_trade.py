#!/usr/bin/env python3
"""
Plot PNT vs Cost tradespace from literature comparison CSV.

X-axis: Launches (cost proxy)
Y-axis: PNT sigma_2D (m) with P50 as dot, error bars to P5/P95
"""

import argparse
import csv
from pathlib import Path
import pandas as pd
import numpy as np
import matplotlib.pyplot as plt
import mplcursors


def find_pareto_frontier(x, y, minimize_y=True):
    """
    Find indices of Pareto-optimal points.

    Args:
        x: cost metric (minimize)
        y: performance metric (minimize if minimize_y=True, else maximize)

    Returns:
        List of indices on the Pareto frontier
    """
    points = np.column_stack([x, y])
    n = len(points)
    pareto_mask = np.ones(n, dtype=bool)

    for i in range(n):
        for j in range(n):
            if i == j:
                continue
            # j dominates i if j is <= in all objectives and < in at least one
            if minimize_y:
                # Minimize both x and y
                j_dominates = (
                    points[j, 0] <= points[i, 0]
                    and points[j, 1] <= points[i, 1]
                    and (points[j, 0] < points[i, 0] or points[j, 1] < points[i, 1])
                )
            else:
                # Minimize x, maximize y
                j_dominates = (
                    points[j, 0] <= points[i, 0]
                    and points[j, 1] >= points[i, 1]
                    and (points[j, 0] < points[i, 0] or points[j, 1] > points[i, 1])
                )
            if j_dominates:
                pareto_mask[i] = False
                break

    return np.where(pareto_mask)[0]


def main():
    parser = argparse.ArgumentParser(description="Plot PNT vs Cost tradespace")
    parser.add_argument("csv", help="Path to compiled results CSV")
    parser.add_argument(
        "--output", "-o", default="plot/images/pnt_tradespace.png", help="Output file"
    )
    parser.add_argument(
        "--label",
        "-l",
        choices=["config", "constellation"],
        default="constellation",
        help="Label source: 'config' for config_name, 'constellation' for constellation_id",
    )
    parser.add_argument(
        "--html", action="store_true", help="Also export interactive Plotly HTML"
    )
    args = parser.parse_args()

    # Ensure output directory exists
    Path(args.output).parent.mkdir(parents=True, exist_ok=True)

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

    df = pd.DataFrame(rows)

    # Extract columns
    x = df["launches"]
    y = df["pnt_m_p50"]
    y_low = df["pnt_m_p5"]
    y_high = df["pnt_m_p95"]
    labels = df["config_name"] if args.label == "config" else df["constellation_id"]

    # Compute asymmetric error bars (distance from p50 to p5/p95)
    yerr_lower = y - y_low
    yerr_upper = y_high - y

    # Create figure
    fig, ax = plt.subplots(figsize=(10, 7))

    # Plot points with error bars
    # container = ax.errorbar(
    #     x, y,
    #     yerr=[yerr_lower, yerr_upper],
    #     fmt="o",
    #     markersize=8,
    #     capsize=5,
    #     capthick=1.5,
    #     elinewidth=1.5,
    #     color="steelblue",
    #     ecolor="steelblue",
    #     alpha=0.8,
    # )

    # Plot points without error bars
    scatter = ax.scatter(x, y, s=80, color="steelblue", alpha=0.8, zorder=3)

    # Add interactive hover cursor
    cursor = mplcursors.cursor(scatter, hover=True)

    @cursor.connect("add")
    def on_add(sel):
        i = sel.index
        sel.annotation.set_text(
            f"{labels.iloc[i]}\n"
            f"Launches: {x.iloc[i]:.2f}\n"
            f"P5/P50/P95: {y_low.iloc[i]:.1f}/{y.iloc[i]:.1f}/{y_high.iloc[i]:.1f} m"
        )
        sel.annotation.get_bbox_patch().set_alpha(0.9)

    # Add labels with offset to avoid overlaps
    # label_offsets = {}  # Track y positions to offset overlapping labels
    # for i, label in enumerate(labels):
    #     # Clean up label (remove "lit_" prefix)
    #     clean_label = label.replace("lit_", "").replace("_", " ").title()
    #
    #     # Check for nearby points and offset vertically
    #     x_val = x.iloc[i]
    #     y_val = y.iloc[i]
    #
    #     # Default offset
    #     x_off, y_off = 8, 4
    #
    #     # Check if another point is close (within 0.05 launches)
    #     for j in range(len(x)):
    #         if i != j and abs(x.iloc[j] - x_val) < 0.05:
    #             # Offset this label down if it's the second one at similar x
    #             if i > j:
    #                 y_off = -15
    #
    #     ax.annotate(
    #         clean_label,
    #         (x_val, y_val),
    #         textcoords="offset points",
    #         xytext=(x_off, y_off),
    #         fontsize=9,
    #     )

    # Formatting
    ax.set_xlabel("Launches", fontsize=12)
    ax.set_ylabel("Horizontal Position Accuracy, σ$_{2D}$ (m)", fontsize=12)
    ax.set_title("PNT Performance vs Cost Tradespace", fontsize=14)

    ax.set_ylim(0, 75)
    ax.set_xlim(0, None)

    ax.grid(True, alpha=0.3)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)

    plt.tight_layout()
    plt.savefig(args.output, dpi=150)
    print(f"Saved: {args.output}")

    # Export interactive Plotly HTML
    if args.html:
        import plotly.express as px

        hover_data = {
            "launches": ":.2f",
            "pnt_m_p5": ":.1f",
            "pnt_m_p50": ":.1f",
            "pnt_m_p95": ":.1f",
        }

        fig = px.scatter(
            df,
            x="launches",
            y="pnt_m_p50",
            hover_name=labels,
            hover_data=hover_data,
            labels={
                "launches": "Launches",
                "pnt_m_p50": "σ₂D P50 (m)",
                "pnt_m_p5": "σ₂D P5 (m)",
                "pnt_m_p95": "σ₂D P95 (m)",
            },
            title="PNT Performance vs Cost Tradespace",
        )
        fig.update_traces(marker=dict(size=10, color="steelblue", opacity=0.8))
        fig.update_layout(
            xaxis_title="Launches",
            yaxis_title="Horizontal Position Accuracy, σ₂D (m)",
            yaxis_range=[0, 75],
        )

        html_path = Path(args.output).with_suffix(".html")
        fig.write_html(html_path)
        print(f"Saved: {html_path}")

    # Find and plot Pareto frontier
    pareto_idx = find_pareto_frontier(x.values, y.values, minimize_y=True)

    if len(pareto_idx) > 0:
        # Create Pareto frontier plot
        fig2, ax2 = plt.subplots(figsize=(10, 7))

        # Plot all points in gray
        ax2.scatter(
            x, y, s=60, color="lightgray", alpha=0.5, zorder=2, label="Dominated"
        )

        # Plot Pareto points in color
        pareto_x = x.iloc[pareto_idx]
        pareto_y = y.iloc[pareto_idx]
        pareto_labels = labels.iloc[pareto_idx]

        ax2.scatter(
            pareto_x,
            pareto_y,
            s=100,
            color="steelblue",
            alpha=0.9,
            zorder=3,
            label="Pareto Optimal",
        )

        # Connect Pareto points with line (sorted by x)
        sort_idx = np.argsort(pareto_x.values)
        ax2.plot(
            pareto_x.iloc[sort_idx],
            pareto_y.iloc[sort_idx],
            color="steelblue",
            linestyle="--",
            alpha=0.5,
            zorder=2,
        )

        # Add labels to Pareto points - all down and to the left
        # Sort Pareto points by x for consistent labeling
        sorted_pareto = sorted(
            enumerate(pareto_idx), key=lambda x: df["launches"].iloc[x[1]]
        )

        for i, (_, idx) in enumerate(sorted_pareto):
            label = labels.iloc[idx]
            clean_label = (
                label.replace("S1(", "").replace(")", "").replace("_WALKER_SAT", "")
            )

            ax2.annotate(
                clean_label,
                (x.iloc[idx], y.iloc[idx]),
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

        ax2.set_xlabel("Launches", fontsize=12)
        ax2.set_ylabel("Horizontal Position Accuracy, σ$_{2D}$ (m)", fontsize=12)
        ax2.set_title("PNT Performance vs Cost - Pareto Frontier", fontsize=14)

        ax2.set_ylim(0, 75)
        ax2.set_xlim(0, None)

        ax2.grid(True, alpha=0.3)
        ax2.spines["top"].set_visible(False)
        ax2.spines["right"].set_visible(False)
        ax2.legend(loc="upper right")

        plt.tight_layout()
        pareto_path = Path(args.output).with_stem(Path(args.output).stem + "_pareto")
        plt.savefig(pareto_path, dpi=150)
        print(f"Saved: {pareto_path}")
        print(f"Pareto optimal architectures ({len(pareto_idx)}):")
        for idx in pareto_idx:
            print(
                f"  {labels.iloc[idx]}: launches={x.iloc[idx]:.2f}, σ2D={y.iloc[idx]:.1f}m"
            )

    plt.show()


if __name__ == "__main__":
    main()
