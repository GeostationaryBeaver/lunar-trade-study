#!/usr/bin/env python3
"""
dust_comparison.py

Compare constellation performance across dust conditions.
Shows how optical architectures degrade relative to RF.

Usage:
    python dust_comparison.py clear.csv p50.csv p95.csv p99.csv

CSVs should be in order from best to worst conditions.
"""

import argparse
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.graph_objects as go


DUST_LABELS = ["Clear", "P50", "P95", "P99.7"]

DUST_COLORS = {
    "Clear": "#22c55e",  # green
    "P50": "#eab308",  # yellow
    "P95": "#f97316",  # orange
    "P99.7": "#dc2626",  # red
}

PROXIMITY_LINK_ORDER = ["Ka-band", "X-band", "Optical"]

PROXIMITY_LINK_COLORS = {
    "Ka-band": "#8b5cf6",  # purple
    "X-band": "#06b6d4",  # cyan
    "Optical": "#ec4899",  # pink
}

THRESHOLD_MBPS = 10


def parse_shell_altitude(shell_str: str) -> float:
    match = re.search(r"S\d+\((\d+)km", shell_str)
    if match:
        return float(match.group(1))
    return float("inf")


def parse_shell_proximity_link(shell_str: str) -> str:
    match = re.search(r"F\d+(?:C\d+)?_([A-Z]+)_", shell_str.upper())
    if match:
        prox = match.group(1)
        if prox in ("X", "XBAND", "X_BAND"):
            return "X-band"
        elif prox in ("OPTICAL", "OPT"):
            return "Optical"
        elif prox in ("KA", "KABAND", "KA_BAND"):
            return "Ka-band"
    return "Unknown"


def classify_proximity_link_by_lowest_shell(constellation_id: str) -> str:
    shells = re.findall(r"S\d+\([^)]+\)", constellation_id)
    if not shells:
        return "Unknown"
    min_alt = float("inf")
    lowest_shell_prox = "Unknown"
    for shell in shells:
        alt = parse_shell_altitude(shell)
        if alt < min_alt:
            min_alt = alt
            lowest_shell_prox = parse_shell_proximity_link(shell)
    return lowest_shell_prox


def compute_pareto_frontier(df: pd.DataFrame, x_col: str, y_col: str) -> pd.DataFrame:
    pareto_mask = np.ones(len(df), dtype=bool)
    for i, (x_i, y_i) in enumerate(zip(df[x_col], df[y_col])):
        for j, (x_j, y_j) in enumerate(zip(df[x_col], df[y_col])):
            if i != j:
                if x_j <= x_i and y_j >= y_i and (x_j < x_i or y_j > y_i):
                    pareto_mask[i] = False
                    break
    return df[pareto_mask].copy()


def load_and_prepare(csv_path: Path) -> pd.DataFrame:
    df = pd.read_csv(csv_path)
    df = df[df["pnt_m_p95"] < 100000].copy()
    df["avg_mbps_p5"] = (df["u2u_mbps_p5"] + df["u2d_mbps_p5"]) / 2
    df["launches_pct"] = df["launches"] * 100
    df["proximity_link"] = df["constellation_id"].apply(
        classify_proximity_link_by_lowest_shell
    )
    return df


def plot_frontier_overlay(dfs: dict, output_path: Path):
    """
    Plot Pareto frontiers for each dust condition on same axes.
    Shows how frontier collapses as dust increases.
    Lines colored by dust condition, points colored by proximity link.
    """
    fig = go.Figure()

    line_styles = {
        "Clear": "solid",
        "P50": "dash",
        "P95": "dot",
        "P99.7": "dashdot",
    }

    for label in DUST_LABELS:
        df = dfs[label]
        pareto = compute_pareto_frontier(df, "launches", "avg_mbps_p5")
        pareto_sorted = pareto.sort_values("launches_pct")

        # Get colors for each point based on proximity link
        point_colors = [
            PROXIMITY_LINK_COLORS.get(pl, "#888888")
            for pl in pareto_sorted["proximity_link"]
        ]

        # Line trace (no markers)
        fig.add_trace(
            go.Scatter(
                x=pareto_sorted["launches_pct"],
                y=pareto_sorted["avg_mbps_p5"],
                mode="lines",
                line=dict(
                    color=DUST_COLORS[label],
                    width=2,
                    dash=line_styles[label],
                ),
                name=label,
                legendgroup=f"dust_{label}",
                hoverinfo="skip",
            )
        )

        # Marker trace (colored by proximity link)
        fig.add_trace(
            go.Scatter(
                x=pareto_sorted["launches_pct"],
                y=pareto_sorted["avg_mbps_p5"],
                mode="markers",
                marker=dict(
                    size=10,
                    color=point_colors,
                    line=dict(width=1, color="white"),
                ),
                customdata=pareto_sorted["proximity_link"],
                hovertemplate=(
                    f"<b>{label}</b><br>"
                    "Prox Link: %{customdata}<br>"
                    "FH Capacity: %{x:.1f}%<br>"
                    "Avg Throughput: %{y:.1f} Mbps"
                    "<extra></extra>"
                ),
                showlegend=False,
                legendgroup=f"dust_{label}",
            )
        )

    # Add proximity link legend entries
    for prox_link in PROXIMITY_LINK_ORDER:
        fig.add_trace(
            go.Scatter(
                x=[None],
                y=[None],
                mode="markers",
                marker=dict(size=10, color=PROXIMITY_LINK_COLORS[prox_link]),
                name=prox_link,
                legendgroup=f"prox_{prox_link}",
            )
        )

    fig.add_hline(
        y=THRESHOLD_MBPS,
        line=dict(color="red", dash="dot", width=1.5),
        annotation_text=f"{THRESHOLD_MBPS} Mbps",
        annotation_position="bottom right",
    )

    fig.update_layout(
        title="Pareto Frontier Collapse Under Dust Loading",
        xaxis_title="% of Falcon Heavy Capacity",
        yaxis_title="Average Throughput p5 (Mbps)",
        hovermode="closest",
        template="plotly_white",
        width=1000,
        height=700,
        legend=dict(
            yanchor="top",
            y=0.99,
            xanchor="right",
            x=0.99,
        ),
    )

    # Set axis ranges based on clear condition (best case)
    clear_df = dfs["Clear"]
    fig.update_xaxes(range=[0, clear_df["launches_pct"].max() * 1.1])
    fig.update_yaxes(range=[0, clear_df["avg_mbps_p5"].max() * 1.1])

    fig.write_html(output_path)
    print(f"Saved: {output_path}")


def plot_trajectories(dfs: dict, output_path: Path):
    """
    Plot trajectories showing how architectures degrade across dust conditions.
    Lines connect same constellation_id across conditions.
    Color by dust condition.
    Arrows show direction of degradation on each segment.
    RF architectures show minimal movement; optical shows dramatic drops.
    """
    fig = go.Figure()

    # Get architectures on Pareto frontier in clear conditions
    clear_pareto = compute_pareto_frontier(dfs["Clear"], "launches", "avg_mbps_p5")
    pareto_ids = set(clear_pareto["constellation_id"])

    annotations = []

    # Plot trajectories for all Pareto architectures
    clear_pareto_df = dfs["Clear"][dfs["Clear"]["constellation_id"].isin(pareto_ids)]

    for _, row in clear_pareto_df.iterrows():
        cid = row["constellation_id"]
        prox_link = row["proximity_link"]

        # Collect all points for this architecture
        points = []
        for label in DUST_LABELS:
            match = dfs[label][dfs[label]["constellation_id"] == cid]
            if len(match) == 1:
                points.append(
                    {
                        "label": label,
                        "x": match["launches_pct"].iloc[0],
                        "y": match["avg_mbps_p5"].iloc[0],
                    }
                )

        if len(points) != len(DUST_LABELS):
            continue

        # Draw each segment with its own color and arrow
        for i in range(len(points) - 1):
            start = points[i]
            end = points[i + 1]
            segment_label = f"{start['label']} -> {end['label']}"

            # Line segment
            fig.add_trace(
                go.Scatter(
                    x=[start["x"], end["x"]],
                    y=[start["y"], end["y"]],
                    mode="lines+markers",
                    line=dict(
                        color=DUST_COLORS[end["label"]],
                        width=2,
                    ),
                    marker=dict(
                        size=8,
                        color=DUST_COLORS[start["label"]]
                        if i == 0
                        else DUST_COLORS[end["label"]],
                    ),
                    hovertemplate=(
                        f"<b>{prox_link}: {segment_label}</b><br>"
                        f"Throughput: {start['y']:.1f} -> {end['y']:.1f} Mbps"
                        "<extra></extra>"
                    ),
                    legendgroup=end["label"],
                    showlegend=False,
                )
            )

            # Arrow for this segment
            annotations.append(
                dict(
                    x=end["x"],
                    y=end["y"],
                    ax=start["x"],
                    ay=start["y"],
                    xref="x",
                    yref="y",
                    axref="x",
                    ayref="y",
                    showarrow=True,
                    arrowhead=2,
                    arrowsize=1.2,
                    arrowwidth=1.5,
                    arrowcolor=DUST_COLORS[end["label"]],
                )
            )

    # Add legend entries for dust conditions
    for label in DUST_LABELS:
        fig.add_trace(
            go.Scatter(
                x=[None],
                y=[None],
                mode="lines+markers",
                line=dict(color=DUST_COLORS[label], width=2),
                marker=dict(size=8, color=DUST_COLORS[label]),
                name=label,
                legendgroup=label,
            )
        )

    fig.add_hline(
        y=THRESHOLD_MBPS,
        line=dict(color="red", dash="dot", width=1.5),
        annotation_text=f"{THRESHOLD_MBPS} Mbps",
        annotation_position="bottom right",
    )

    fig.update_layout(
        title="Architecture Degradation Under Dust Loading",
        xaxis_title="% of Falcon Heavy Capacity",
        yaxis_title="Average Throughput p5 (Mbps)",
        hovermode="closest",
        template="plotly_white",
        width=1000,
        height=700,
        legend=dict(
            yanchor="top",
            y=0.99,
            xanchor="right",
            x=0.99,
        ),
        annotations=annotations,
    )

    clear_df = dfs["Clear"]
    fig.update_xaxes(range=[0, clear_df["launches_pct"].max() * 1.1])
    fig.update_yaxes(range=[0, clear_df["avg_mbps_p5"].max() * 1.1])

    fig.write_html(output_path)
    print(f"Saved: {output_path}")


def main():
    parser = argparse.ArgumentParser(
        description="Compare constellation performance across dust conditions.",
    )
    parser.add_argument(
        "csv_files",
        nargs=4,
        help="CSV files in order: clear, p50, p95, p99.7",
    )
    args = parser.parse_args()

    # Load all CSVs
    dfs = {}
    for label, csv_path in zip(DUST_LABELS, args.csv_files):
        path = Path(csv_path)
        if not path.exists():
            print(f"Error: File not found: {path}")
            sys.exit(1)
        print(f"Loading {label}: {path}")
        dfs[label] = load_and_prepare(path)
        print(f"  {len(dfs[label])} rows")

    # Verify constellation_ids match
    base_ids = set(dfs["Clear"]["constellation_id"])
    for label in DUST_LABELS[1:]:
        other_ids = set(dfs[label]["constellation_id"])
        if base_ids != other_ids:
            print(f"Warning: constellation_ids differ between Clear and {label}")
            print(f"  Clear only: {len(base_ids - other_ids)}")
            print(f"  {label} only: {len(other_ids - base_ids)}")

    output_dir = Path("plot/dust_comparison")
    output_dir.mkdir(parents=True, exist_ok=True)

    # Generate plots
    plot_frontier_overlay(dfs, output_dir / "frontier_overlay.html")
    plot_trajectories(dfs, output_dir / "trajectories.html")

    # Extract downselection groups
    p95_df = dfs["P95"]

    # Group 1: P95 Pareto frontier
    p95_pareto = compute_pareto_frontier(p95_df, "launches", "avg_mbps_p5")
    p95_pareto_path = output_dir / "p95_pareto.csv"
    p95_pareto.sort_values("launches_pct").to_csv(p95_pareto_path, index=False)
    print(f"Saved: {p95_pareto_path} ({len(p95_pareto)} architectures)")

    # Group 2: Optical lowest shell that meets 10 Mbps at P95
    resilient_optical = p95_df[
        (p95_df["proximity_link"] == "Optical")
        & (p95_df["avg_mbps_p5"] >= THRESHOLD_MBPS)
    ].copy()
    resilient_optical_path = output_dir / "resilient_optical.csv"
    resilient_optical.sort_values("launches_pct").to_csv(
        resilient_optical_path, index=False
    )
    print(f"Saved: {resilient_optical_path} ({len(resilient_optical)} architectures)")

    print("\nDone!")


if __name__ == "__main__":
    main()
