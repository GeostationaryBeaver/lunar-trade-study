#!/usr/bin/env python3
"""
benchmark_plot.py

Generate benchmark comparison plots from literature constellations.
- Local Communications P50 vs % Falcon Heavy Capacity
- PNT Performance vs % Falcon Heavy Capacity

Usage:
    python benchmark_plot.py <benchmarks.csv>
"""

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import matplotlib.pyplot as plt


def compute_pareto_frontier(costs, performances):
    """
    Compute Pareto frontier for minimizing cost and maximizing performance.
    Returns indices of Pareto-optimal points, sorted by cost.
    """
    n = len(costs)
    is_pareto = np.ones(n, dtype=bool)

    for i in range(n):
        for j in range(n):
            if i == j:
                continue
            # j dominates i if j has lower/equal cost AND higher/equal performance
            # with at least one strict inequality
            if costs[j] <= costs[i] and performances[j] >= performances[i]:
                if costs[j] < costs[i] or performances[j] > performances[i]:
                    is_pareto[i] = False
                    break

    pareto_indices = np.where(is_pareto)[0]
    # Sort by cost for plotting the frontier line
    sorted_order = np.argsort(costs[pareto_indices])
    return pareto_indices[sorted_order]


def plot_local_comms(df: pd.DataFrame, output_dir: Path):
    """Plot local communications vs cost."""
    fig, ax = plt.subplots(figsize=(10, 7))

    # Plot data points
    ax.scatter(
        df["launches_pct"],
        df["avg_local_p50"],
        s=100,
        c="#6495ED",
        edgecolors="white",
        linewidths=0.5,
        zorder=3,
    )

    # Add labels for each point
    for _, row in df.iterrows():
        ax.annotate(
            row["short_name"],
            (row["launches_pct"], row["avg_local_p50"]),
            xytext=(8, 0),
            textcoords="offset points",
            fontsize=10,
            va="center",
        )

    # Compute and plot Pareto frontier
    costs = df["launches_pct"].values
    performances = df["avg_local_p50"].values
    pareto_idx = compute_pareto_frontier(costs, performances)

    if len(pareto_idx) > 0:
        pareto_costs = costs[pareto_idx]
        pareto_perfs = performances[pareto_idx]

        # Plot Pareto frontier line
        ax.plot(
            pareto_costs,
            pareto_perfs,
            color="#DC143C",
            linewidth=2,
            linestyle="--",
            zorder=2,
            label="Pareto Frontier",
        )

        # Highlight Pareto-optimal points
        ax.scatter(
            pareto_costs,
            pareto_perfs,
            s=120,
            facecolors="none",
            edgecolors="#DC143C",
            linewidths=2,
            zorder=4,
        )

    # Add utopia point
    ax.scatter(
        [5],
        [360],
        s=200,
        c="#DAA520",
        marker="*",
        edgecolors="black",
        linewidths=0.5,
        zorder=4,
    )
    ax.annotate(
        "Utopia Point",
        (5, 360),
        xytext=(8, 0),
        textcoords="offset points",
        fontsize=11,
        fontweight="bold",
        va="center",
        color="black",
    )

    # Formatting
    ax.set_xlabel("% FH Capacity", fontsize=12)
    ax.set_ylabel("Avg. Local Throughput P50 (Mbps)", fontsize=12)
    ax.set_title("Local Communications vs Cost Tradespace", fontsize=14)

    ax.set_xlim(0, 115)
    ax.set_ylim(-10, 380)

    ax.grid(True, alpha=0.3)
    ax.set_axisbelow(True)
    ax.legend(loc="lower right", fontsize=10)

    output_path = output_dir / "benchmark_local_comms.png"
    plt.tight_layout()
    plt.savefig(output_path, dpi=150)
    print(f"Saved: {output_path}")
    plt.close()


def plot_pnt(df: pd.DataFrame, output_dir: Path):
    """Plot PNT performance vs cost."""
    # Filter out constellations with no PNT solution (1000000 m)
    df_pnt = df[df["pnt_m_p50"] < 100000].copy()

    fig, ax = plt.subplots(figsize=(10, 7))

    # Plot data points
    ax.scatter(
        df_pnt["launches_pct"],
        df_pnt["pnt_m_p50"],
        s=100,
        c="#6495ED",
        edgecolors="white",
        linewidths=0.5,
        zorder=3,
    )

    # Add labels for each point
    for _, row in df_pnt.iterrows():
        ax.annotate(
            row["short_name"],
            (row["launches_pct"], row["pnt_m_p50"]),
            xytext=(8, -5),
            textcoords="offset points",
            fontsize=10,
            va="top",
        )

    # Add utopia point (low cost, low error)
    ax.scatter(
        [5],
        [2],
        s=200,
        c="#DAA520",
        marker="*",
        edgecolors="black",
        linewidths=0.5,
        zorder=4,
    )
    ax.annotate(
        "Utopia Point",
        (5, 2),
        xytext=(8, 0),
        textcoords="offset points",
        fontsize=11,
        fontweight="bold",
        va="center",
        color="black",
    )

    # Formatting
    ax.set_xlabel("% FH Capacity", fontsize=12)
    ax.set_ylabel(r"Horizontal Position Error P50, $\sigma_{2D}$ (m)", fontsize=12)
    ax.set_title("PNT Performance vs Cost", fontsize=14)

    ax.set_xlim(0, 115)
    ax.set_ylim(0, 100)

    ax.grid(True, alpha=0.3)
    ax.set_axisbelow(True)

    output_path = output_dir / "benchmark_pnt.png"
    plt.tight_layout()
    plt.savefig(output_path, dpi=150)
    print(f"Saved: {output_path}")
    plt.close()


def main():
    parser = argparse.ArgumentParser(
        description="Generate benchmark comparison plots.",
    )
    parser.add_argument("csv_file", type=str, help="Path to benchmarks CSV file")
    args = parser.parse_args()

    csv_path = Path(args.csv_file)
    if not csv_path.exists():
        print(f"Error: File not found: {csv_path}")
        sys.exit(1)

    print(f"Reading: {csv_path}")
    df = pd.read_csv(csv_path)
    print(f"Rows: {len(df)}")

    # Compute average local throughput P50
    df["avg_local_p50"] = (df["u2u_mbps_p50"] + df["u2d_mbps_p50"]) / 2

    # Convert launches to percentage
    df["launches_pct"] = df["launches"] * 100

    # Extract short name from config_name (remove "lit_" prefix)
    df["short_name"] = (
        df["config_name"].str.replace("lit_", "", regex=False).str.title()
    )

    # Fix specific names
    name_map = {
        "Long_Css8": "Long Css8",
        "Gladden": "Gladden",
        "Pontani": "Pontani",
        "Kelly": "Kelly",
        "Zurria": "Zurria",
        "Ely": "Ely",
        "Iiyama": "Iiyama",
        "Marchese": "Marchese",
    }
    df["short_name"] = df["short_name"].replace(name_map)

    # Create output directory
    output_dir = Path("plot")
    output_dir.mkdir(parents=True, exist_ok=True)

    # Generate plots
    plot_local_comms(df, output_dir)
    plot_pnt(df, output_dir)

    print("\nDone!")


if __name__ == "__main__":
    main()
