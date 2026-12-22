#!/usr/bin/env python3
"""
comms_trades.py

Generate comms tradespace plots from results CSV.
Outputs: 4 HTML plots + 1 Pareto CSV

Usage:
    python comms_trades.py <results.csv>
"""

import argparse
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.graph_objects as go


# Proximity link technology coloring (by lowest altitude shell)
PROXIMITY_LINK_ORDER = ["Ka-band", "X-band", "Optical"]

PROXIMITY_LINK_COLORS = {
    "Ka-band": "#2ca02c",  # green
    "X-band": "#d62728",  # red
    "Optical": "#1f77b4",  # blue
}

SPACECRAFT_ORDER = [
    "HERITAGE",
    "MEDIUM_TRL",
    "LOW_TRL",
    "MIN_TRL",
]

THRESHOLD_MBPS = 10


def parse_shell_altitude(shell_str: str) -> float:
    """
    Extract altitude in km from a shell string.
    Example: "S1(17031km_e0.0_0deg_R190_1x2F0C60_OPTICAL_OPTICAL_OPTICAL_100)"
    Returns: 17031.0
    """
    match = re.search(r"S\d+\((\d+)km", shell_str)
    if match:
        return float(match.group(1))
    return float("inf")


def parse_shell_proximity_link(shell_str: str) -> str:
    """
    Extract proximity link type from a shell string.
    Format: ...F0C60_PROX_CROSS_DTE...) where PROX is the first field after walker config.
    Example: "S1(17031km_e0.0_0deg_R190_1x2F0C60_OPTICAL_OPTICAL_OPTICAL_100)"
    Returns: "Optical"
    """
    # Pattern: after FnCn_ or Fn_, capture the proximity link field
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
    """
    Classify constellation by the proximity link of its lowest altitude shell.

    Example constellation_id:
    S1(17031km_...)_S2(17031km_...)_S3(15000km_...)

    Returns the proximity link type of the shell with minimum altitude.
    """
    # Split into individual shells
    shells = re.findall(r"S\d+\([^)]+\)", constellation_id)

    if not shells:
        return "Unknown"

    # Find shell with lowest altitude
    min_alt = float("inf")
    lowest_shell_prox = "Unknown"

    for shell in shells:
        alt = parse_shell_altitude(shell)
        if alt < min_alt:
            min_alt = alt
            lowest_shell_prox = parse_shell_proximity_link(shell)

    return lowest_shell_prox


def compute_pareto_frontier(df: pd.DataFrame, x_col: str, y_col: str) -> pd.DataFrame:
    """
    Find Pareto-optimal points (minimize x, maximize y).
    """
    pareto_mask = np.ones(len(df), dtype=bool)

    for i, (x_i, y_i) in enumerate(zip(df[x_col], df[y_col])):
        for j, (x_j, y_j) in enumerate(zip(df[x_col], df[y_col])):
            if i != j:
                # j dominates i if j has lower x and higher y (or equal with one strictly better)
                if x_j <= x_i and y_j >= y_i and (x_j < x_i or y_j > y_i):
                    pareto_mask[i] = False
                    break

    return df[pareto_mask].copy()


def plot_tradespace_html(
    df: pd.DataFrame,
    y_col: str,
    y_label: str,
    title: str,
    output_path: Path,
    pareto_df: pd.DataFrame = None,
):
    """Generate interactive HTML tradespace plot."""
    fig = go.Figure()

    pareto_ids = set(pareto_df["constellation_id"]) if pareto_df is not None else set()

    # Plot non-pareto points (faded)
    if pareto_df is not None:
        for prox_link in PROXIMITY_LINK_ORDER:
            mask = (df["proximity_link"] == prox_link) & (
                ~df["constellation_id"].isin(pareto_ids)
            )
            if mask.sum() == 0:
                continue
            link_df = df[mask]

            display_ids = link_df["constellation_id"].apply(
                lambda x: str(x).replace(")_S", ")<br>S")
            )

            fig.add_trace(
                go.Scatter(
                    x=link_df["launches_pct"],
                    y=link_df[y_col],
                    mode="markers",
                    marker=dict(
                        size=8,
                        color=PROXIMITY_LINK_COLORS[prox_link],
                        opacity=0.25,
                    ),
                    text=display_ids,
                    customdata=np.stack(
                        [
                            link_df["proximity_link"],
                            link_df["spacecraft"],
                            link_df["n_sats"],
                            link_df["launches_pct"],
                            link_df["u2u_mbps_p5"],
                            link_df["u2d_mbps_p5"],
                            link_df["avg_mbps_p5"],
                            link_df["pnt_m_p95"],
                        ],
                        axis=-1,
                    ),
                    hovertemplate=(
                        "<b>%{text}</b><br>"
                        "Prox Link: %{customdata[0]}<br>"
                        "Spacecraft: %{customdata[1]}<br>"
                        "Sats: %{customdata[2]}<br>"
                        "FH Capacity: %{customdata[3]:.1f}%<br>"
                        "U2U p5: %{customdata[4]:.1f} Mbps<br>"
                        "U2D p5: %{customdata[5]:.1f} Mbps<br>"
                        "Avg p5: %{customdata[6]:.1f} Mbps<br>"
                        "PNT p95: %{customdata[7]:.1f} m"
                        "<extra></extra>"
                    ),
                    name=prox_link,
                    legendgroup=prox_link,
                    showlegend=False,
                )
            )

    # Plot pareto or all points (solid)
    plot_df = pareto_df if pareto_df is not None else df
    for prox_link in PROXIMITY_LINK_ORDER:
        mask = plot_df["proximity_link"] == prox_link
        if mask.sum() == 0:
            continue
        link_df = plot_df[mask]

        display_ids = link_df["constellation_id"].apply(
            lambda x: str(x).replace(")_S", ")<br>S")
        )

        fig.add_trace(
            go.Scatter(
                x=link_df["launches_pct"],
                y=link_df[y_col],
                mode="markers",
                marker=dict(
                    size=12 if pareto_df is not None else 10,
                    color=PROXIMITY_LINK_COLORS[prox_link],
                    line=dict(width=1, color="white"),
                ),
                text=display_ids,
                customdata=np.stack(
                    [
                        link_df["proximity_link"],
                        link_df["spacecraft"],
                        link_df["n_sats"],
                        link_df["launches_pct"],
                        link_df["u2u_mbps_p5"],
                        link_df["u2d_mbps_p5"],
                        link_df["avg_mbps_p5"],
                        link_df["pnt_m_p95"],
                    ],
                    axis=-1,
                ),
                hovertemplate=(
                    "<b>%{text}</b><br>"
                    "Prox Link: %{customdata[0]}<br>"
                    "Spacecraft: %{customdata[1]}<br>"
                    "Sats: %{customdata[2]}<br>"
                    "FH Capacity: %{customdata[3]:.1f}%<br>"
                    "U2U p5: %{customdata[4]:.1f} Mbps<br>"
                    "U2D p5: %{customdata[5]:.1f} Mbps<br>"
                    "Avg p5: %{customdata[6]:.1f} Mbps<br>"
                    "PNT p95: %{customdata[7]:.1f} m"
                    "<extra></extra>"
                ),
                name=prox_link,
                legendgroup=prox_link,
                showlegend=True,
            )
        )

    # Add Pareto frontier line
    if pareto_df is not None:
        pareto_sorted = pareto_df.sort_values("launches_pct")
        fig.add_trace(
            go.Scatter(
                x=pareto_sorted["launches_pct"],
                y=pareto_sorted[y_col],
                mode="lines",
                line=dict(color="black", width=2, dash="dash"),
                hoverinfo="skip",
                showlegend=False,
            )
        )

    fig.add_hline(
        y=THRESHOLD_MBPS,
        line=dict(color="red", dash="dot", width=1.5),
        annotation_text=f"{THRESHOLD_MBPS} Mbps",
        annotation_position="bottom right",
    )

    fig.update_layout(
        title=title,
        xaxis_title="% of Falcon Heavy Capacity",
        yaxis_title=y_label,
        hovermode="closest",
        template="plotly_white",
        width=1000,
        height=700,
        legend=dict(
            orientation="h",
            yanchor="bottom",
            y=1.02,
            xanchor="center",
            x=0.5,
        ),
    )

    fig.update_xaxes(range=[0, df["launches_pct"].max() * 1.1])
    fig.update_yaxes(range=[0, df[y_col].max() * 1.1])

    fig.write_html(output_path)
    print(f"Saved: {output_path}")


def plot_pareto_only_html(
    pareto_df: pd.DataFrame,
    y_col: str,
    y_label: str,
    title: str,
    output_path: Path,
):
    """Interactive plot of Pareto-optimal points only."""
    fig = go.Figure()

    for prox_link in PROXIMITY_LINK_ORDER:
        mask = pareto_df["proximity_link"] == prox_link
        if mask.sum() == 0:
            continue
        link_df = pareto_df[mask]

        display_ids = link_df["constellation_id"].apply(
            lambda x: str(x).replace(")_S", ")<br>S")
        )

        fig.add_trace(
            go.Scatter(
                x=link_df["launches_pct"],
                y=link_df[y_col],
                mode="markers",
                marker=dict(
                    size=14,
                    color=PROXIMITY_LINK_COLORS[prox_link],
                    line=dict(width=1, color="black"),
                ),
                text=display_ids,
                customdata=np.stack(
                    [
                        link_df["proximity_link"],
                        link_df["spacecraft"],
                        link_df["n_sats"],
                        link_df["launches_pct"],
                        link_df["u2u_mbps_p5"],
                        link_df["u2d_mbps_p5"],
                        link_df["avg_mbps_p5"],
                        link_df["pnt_m_p95"],
                    ],
                    axis=-1,
                ),
                hovertemplate=(
                    "<b>%{text}</b><br>"
                    "Prox Link: %{customdata[0]}<br>"
                    "Spacecraft: %{customdata[1]}<br>"
                    "Sats: %{customdata[2]}<br>"
                    "FH Capacity: %{customdata[3]:.1f}%<br>"
                    "U2U p5: %{customdata[4]:.1f} Mbps<br>"
                    "U2D p5: %{customdata[5]:.1f} Mbps<br>"
                    "Avg p5: %{customdata[6]:.1f} Mbps<br>"
                    "PNT p95: %{customdata[7]:.1f} m"
                    "<extra></extra>"
                ),
                name=prox_link,
            )
        )

    # Connect Pareto points
    pareto_sorted = pareto_df.sort_values("launches_pct")
    fig.add_trace(
        go.Scatter(
            x=pareto_sorted["launches_pct"],
            y=pareto_sorted[y_col],
            mode="lines",
            line=dict(color="black", width=1.5),
            hoverinfo="skip",
            showlegend=False,
        )
    )

    fig.add_hline(
        y=THRESHOLD_MBPS,
        line=dict(color="red", dash="dot", width=1.5),
        annotation_text=f"{THRESHOLD_MBPS} Mbps",
        annotation_position="bottom right",
    )

    fig.update_layout(
        title=title,
        xaxis_title="% of Falcon Heavy Capacity",
        yaxis_title=y_label,
        hovermode="closest",
        template="plotly_white",
        width=1000,
        height=700,
        legend=dict(yanchor="bottom", y=0.01, xanchor="right", x=0.99),
    )

    fig.update_xaxes(range=[0, pareto_df["launches_pct"].max() * 1.1])
    fig.update_yaxes(range=[0, pareto_df[y_col].max() * 1.15])

    fig.write_html(output_path)
    print(f"Saved: {output_path}")


def print_stats(df: pd.DataFrame):
    """Print summary statistics."""
    print(f"\n{'=' * 60}")
    print("Comms Performance Summary")
    print(f"{'=' * 60}")
    print(f"Total configs: {len(df)}")
    print(f"Satellite range: {df['n_sats'].min()} - {df['n_sats'].max()}")
    print(f"Launches range: {df['launches'].min():.2f} - {df['launches'].max():.2f}")

    print("\nBy proximity link (lowest altitude shell):")
    for prox_link in PROXIMITY_LINK_ORDER:
        subset = df[df["proximity_link"] == prox_link]
        if len(subset) == 0:
            continue
        print(f"\n  {prox_link} (n={len(subset)}):")
        print(
            f"    u2u_p5:  min={subset['u2u_mbps_p5'].min():.1f}, "
            f"median={subset['u2u_mbps_p5'].median():.1f}, "
            f"max={subset['u2u_mbps_p5'].max():.1f}"
        )
        print(
            f"    u2d_p5:  min={subset['u2d_mbps_p5'].min():.1f}, "
            f"median={subset['u2d_mbps_p5'].median():.1f}, "
            f"max={subset['u2d_mbps_p5'].max():.1f}"
        )
        print(
            f"    avg_p5:  min={subset['avg_mbps_p5'].min():.1f}, "
            f"median={subset['avg_mbps_p5'].median():.1f}, "
            f"max={subset['avg_mbps_p5'].max():.1f}"
        )

    below_threshold = df[df["avg_mbps_p5"] < THRESHOLD_MBPS]
    print(f"\nConfigs below {THRESHOLD_MBPS} Mbps threshold: {len(below_threshold)}")


def main():
    parser = argparse.ArgumentParser(
        description="Generate comms tradespace plots from constellation CSV.",
    )
    parser.add_argument(
        "csv_file", type=str, help="Path to CSV file with constellation results"
    )
    args = parser.parse_args()

    csv_path = Path(args.csv_file)
    if not csv_path.exists():
        print(f"Error: File not found: {csv_path}")
        sys.exit(1)

    print(f"Reading: {csv_path}")
    df = pd.read_csv(csv_path)
    print(f"Rows: {len(df)}")

    required = [
        "n_sats",
        "launches",
        "u2u_mbps_p5",
        "u2d_mbps_p5",
        "pnt_m_p95",
        "constellation_id",
        "config_name",
    ]
    missing = [c for c in required if c not in df.columns]
    if missing:
        print(f"Error: Missing columns: {missing}")
        sys.exit(1)

    # Filter invalid
    df = df[df["pnt_m_p95"] < 100000].copy()

    # Extract spacecraft from config_name
    def extract_spacecraft(name):
        for sc in SPACECRAFT_ORDER:
            if sc in str(name):
                return sc
        return "UNKNOWN"

    df["spacecraft"] = df["config_name"].apply(extract_spacecraft)

    # Classify by proximity link of lowest altitude shell
    df["proximity_link"] = df["constellation_id"].apply(
        classify_proximity_link_by_lowest_shell
    )

    # Compute average
    df["avg_mbps_p5"] = (df["u2u_mbps_p5"] + df["u2d_mbps_p5"]) / 2

    # Create launches_pct
    df["launches_pct"] = df["launches"] * 100

    base_name = csv_path.stem
    output_dir = Path("plot") / base_name
    output_dir.mkdir(parents=True, exist_ok=True)

    print_stats(df)

    # Compute Pareto frontier (minimize launches, maximize avg throughput)
    pareto_df = compute_pareto_frontier(df, "launches", "avg_mbps_p5")
    print(f"\nPareto-optimal points (avg): {len(pareto_df)}")

    print("\nProximity link distribution in full data:")
    print(df["proximity_link"].value_counts().to_string())
    print("\nProximity link distribution on Pareto frontier:")
    print(pareto_df["proximity_link"].value_counts().to_string())

    # 1. Average throughput tradespace
    plot_tradespace_html(
        df,
        y_col="avg_mbps_p5",
        y_label="Average Throughput p5 (Mbps)",
        title="Average Throughput (U2U + U2D) / 2",
        output_path=output_dir / f"{base_name}_avg.html",
        pareto_df=pareto_df,
    )

    # 2. Average Pareto only
    plot_pareto_only_html(
        pareto_df,
        y_col="avg_mbps_p5",
        y_label="Average Throughput p5 (Mbps)",
        title="Pareto Frontier: Average Throughput (U2U + U2D) / 2",
        output_path=output_dir / f"{base_name}_avg_pareto.html",
    )

    # 3. U2U tradespace
    pareto_u2u = compute_pareto_frontier(df, "launches", "u2u_mbps_p5")
    plot_tradespace_html(
        df,
        y_col="u2u_mbps_p5",
        y_label="U2U Throughput p5 (Mbps)",
        title="User-to-User (U2U) Throughput",
        output_path=output_dir / f"{base_name}_u2u.html",
        pareto_df=pareto_u2u,
    )

    # 4. DTE tradespace
    pareto_dte = compute_pareto_frontier(df, "launches", "u2d_mbps_p5")
    plot_tradespace_html(
        df,
        y_col="u2d_mbps_p5",
        y_label="U2D Throughput p5 (Mbps)",
        title="User-to-DTE (U2D) Throughput",
        output_path=output_dir / f"{base_name}_dte.html",
        pareto_df=pareto_dte,
    )

    # 5. Save Pareto CSV (using avg pareto)
    pareto_csv_path = output_dir / f"{base_name}_pareto.csv"
    pareto_df.sort_values("launches_pct").to_csv(pareto_csv_path, index=False)
    print(f"Saved: {pareto_csv_path}")

    print("\nDone!")


if __name__ == "__main__":
    main()
