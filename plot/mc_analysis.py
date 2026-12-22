#!/usr/bin/env python3
"""
mc_analysis.py

Analyze Monte Carlo results from constellation trade study.

Usage:
    python mc_analysis.py <mc_results.csv>
"""

import argparse
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.graph_objects as go


PROXIMITY_LINK_ORDER = ["Ka-band", "X-band", "Optical", "Optical + RF"]

PROXIMITY_LINK_COLORS = {
    "Ka-band": "#8b5cf6",  # purple
    "X-band": "#06b6d4",  # cyan
    "Optical": "#ec4899",  # pink
    "Optical + RF": "#16a34a",  # green
}

ARCHETYPE_ORDER = [
    "Sync Only",
    "Sync + Small Walker",
    "Sync + Large Walker",
    "Minimal Sync + Walker",
    "Pure Walker",
    "Large Sync + Walker",
]

ARCHETYPE_COLORS = {
    "Sync Only": "#1f77b4",  # blue
    "Sync + Small Walker": "#2ca02c",  # green
    "Sync + Large Walker": "#ff7f0e",  # orange
    "Minimal Sync + Walker": "#d62728",  # red
    "Pure Walker": "#9467bd",  # purple
    "Large Sync + Walker": "#8c564b",  # brown
}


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
    """
    Classify constellation by proximity link type.
    Returns:
      - "Optical" if all shells have optical proximity
      - "Optical + RF" if lowest shell is optical but other shells have RF
      - "Ka-band" or "X-band" if lowest shell is RF
    """
    shells = re.findall(r"S\d+\([^)]+\)", constellation_id)
    if not shells:
        return "Unknown"

    # Get altitude and prox link for each shell
    shell_data = []
    for shell in shells:
        alt = parse_shell_altitude(shell)
        prox = parse_shell_proximity_link(shell)
        shell_data.append((alt, prox))

    # Sort by altitude to find lowest
    shell_data.sort(key=lambda x: x[0])
    lowest_prox = shell_data[0][1]

    # If lowest is not optical, just return it
    if lowest_prox != "Optical":
        return lowest_prox

    # Lowest is optical - check if any other shell has RF
    other_prox = [prox for alt, prox in shell_data[1:]]
    has_rf = any(p in ("Ka-band", "X-band") for p in other_prox)

    if has_rf:
        return "Optical + RF"
    else:
        return "Optical"


def wrap_constellation_id(cid: str) -> str:
    """Wrap constellation ID by shell for readable hover text."""
    return str(cid).replace(")_S", ")<br>S")


def has_dte_payload(constellation_id: str) -> bool:
    """
    Check if any shell in the constellation has a DTE payload.
    DTE is the 3rd field after walker config: PROX_CROSS_DTE
    Returns True if at least one shell has non-NONE DTE.
    """
    shells = re.findall(r"S\d+\([^)]+\)", constellation_id)
    for shell in shells:
        # Pattern: F0C60_PROX_CROSS_DTE or F0_PROX_CROSS_DTE
        match = re.search(
            r"F\d+(?:C\d+)?_([A-Z]+)_([A-Z]+)_([A-Z0-9_]+)\)", shell.upper()
        )
        if match:
            dte = match.group(3)
            if dte != "NONE":
                return True
    return False


def compute_pareto_frontier(
    df: pd.DataFrame,
    x_col: str,
    y_col: str,
    minimize_y: bool = False,
    tiebreaker_col: str = None,
    tiebreaker_higher_better: bool = True,
    tiebreaker2_col: str = None,
    tiebreaker2_higher_better: bool = True,
) -> pd.DataFrame:
    """
    Find Pareto-optimal points.
    Always minimizes x. Maximizes y by default, or minimizes if minimize_y=True.

    If tiebreaker_col is provided, when points are tied on x and y,
    selects based on tiebreaker (higher or lower depending on tiebreaker_higher_better).

    If tiebreaker2_col is provided, used when both x, y, and tiebreaker are tied.
    """
    pareto_mask = np.ones(len(df), dtype=bool)

    x_vals = df[x_col].values
    y_vals = df[y_col].values
    tie_vals = df[tiebreaker_col].values if tiebreaker_col else None
    tie2_vals = df[tiebreaker2_col].values if tiebreaker2_col else None

    for i in range(len(df)):
        if not pareto_mask[i]:
            continue
        for j in range(len(df)):
            if i == j or not pareto_mask[j]:
                continue

            x_i, y_i = x_vals[i], y_vals[i]
            x_j, y_j = x_vals[j], y_vals[j]

            if minimize_y:
                # j dominates i if j has lower x and lower y
                j_dominates = x_j <= x_i and y_j <= y_i and (x_j < x_i or y_j < y_i)
            else:
                # j dominates i if j has lower x and higher y
                j_dominates = x_j <= x_i and y_j >= y_i and (x_j < x_i or y_j > y_i)

            if j_dominates:
                pareto_mask[i] = False
                break

            # Handle ties with tiebreaker
            if tiebreaker_col and x_j == x_i and y_j == y_i:
                t_i, t_j = tie_vals[i], tie_vals[j]
                if t_i != t_j:
                    if tiebreaker_higher_better:
                        if t_j > t_i:
                            pareto_mask[i] = False
                            break
                    else:
                        if t_j < t_i:
                            pareto_mask[i] = False
                            break
                # If tiebreaker also tied, try secondary tiebreaker
                elif tiebreaker2_col and t_i == t_j:
                    t2_i, t2_j = tie2_vals[i], tie2_vals[j]
                    if tiebreaker2_higher_better:
                        if t2_j > t2_i:
                            pareto_mask[i] = False
                            break
                    else:
                        if t2_j < t2_i:
                            pareto_mask[i] = False
                            break

    return df[pareto_mask].copy()


def plot_comms_with_errorbars(df: pd.DataFrame, output_path: Path):
    """
    Plot 1: Average of P50 U2U and U2D (Mbps) vs % FH capacity.
    All points show P50. Pareto points get P5-P95 error bars.
    Colored by lowest altitude proximity link.
    """
    fig = go.Figure()

    # Compute average p50 and p5/p95 for error bars
    df = df.copy()
    df["avg_mbps_p50"] = (df["u2u_mbps_p50"] + df["u2d_mbps_p50"]) / 2
    df["avg_mbps_p5"] = (df["u2u_mbps_p5"] + df["u2d_mbps_p5"]) / 2
    df["avg_mbps_p95"] = (df["u2u_mbps_p95"] + df["u2d_mbps_p95"]) / 2
    df["launches_pct"] = df["launches"] * 100
    df["proximity_link"] = df["constellation_id"].apply(
        classify_proximity_link_by_lowest_shell
    )
    df["display_id"] = df["constellation_id"].apply(wrap_constellation_id)

    # Find Pareto frontier (minimize launches, maximize throughput, tiebreak by higher p5)
    pareto_df = compute_pareto_frontier(
        df,
        "launches_pct",
        "avg_mbps_p50",
        minimize_y=False,
        tiebreaker_col="avg_mbps_p5",
        tiebreaker_higher_better=True,
    )
    pareto_ids = set(pareto_df["constellation_id"])

    # Non-Pareto points by proximity link (faded, no error bars)
    non_pareto = df[~df["constellation_id"].isin(pareto_ids)]
    for prox_link in PROXIMITY_LINK_ORDER:
        mask = non_pareto["proximity_link"] == prox_link
        if mask.sum() == 0:
            continue
        subset = non_pareto[mask]
        fig.add_trace(
            go.Scatter(
                x=subset["launches_pct"],
                y=subset["avg_mbps_p50"],
                mode="markers",
                marker=dict(
                    size=8, color=PROXIMITY_LINK_COLORS[prox_link], opacity=0.3
                ),
                error_y=dict(
                    type="data",
                    symmetric=False,
                    array=subset["avg_mbps_p95"] - subset["avg_mbps_p50"],
                    arrayminus=subset["avg_mbps_p50"] - subset["avg_mbps_p5"],
                    color=PROXIMITY_LINK_COLORS[prox_link],
                    thickness=1,
                    width=2,
                ),
                name=prox_link,
                legendgroup=prox_link,
                hovertemplate=(
                    "<b>%{customdata[0]}</b><br>"
                    "%{customdata[4]}<br>"
                    "FH Capacity: %{x:.1f}%<br>"
                    "Avg P5: %{customdata[2]:.1f} Mbps<br>"
                    "Avg P50: %{y:.1f} Mbps<br>"
                    "Avg P95: %{customdata[3]:.1f} Mbps<br>"
                    "Sats: %{customdata[1]}"
                    "<extra></extra>"
                ),
                customdata=np.stack(
                    [
                        subset["config_name"],
                        subset["n_sats"],
                        subset["avg_mbps_p5"],
                        subset["avg_mbps_p95"],
                        subset["display_id"],
                    ],
                    axis=-1,
                ),
            )
        )

    # Pareto points by proximity link with error bars
    pareto_sorted = pareto_df.sort_values("launches_pct")
    for prox_link in PROXIMITY_LINK_ORDER:
        mask = pareto_sorted["proximity_link"] == prox_link
        if mask.sum() == 0:
            continue
        subset = pareto_sorted[mask]

        # Check if this prox_link already in legend from non-pareto
        show_legend = prox_link not in non_pareto["proximity_link"].values

        fig.add_trace(
            go.Scatter(
                x=subset["launches_pct"],
                y=subset["avg_mbps_p50"],
                mode="markers",
                marker=dict(
                    size=12,
                    color=PROXIMITY_LINK_COLORS[prox_link],
                    line=dict(width=1, color="white"),
                ),
                error_y=dict(
                    type="data",
                    symmetric=False,
                    array=subset["avg_mbps_p95"] - subset["avg_mbps_p50"],
                    arrayminus=subset["avg_mbps_p50"] - subset["avg_mbps_p5"],
                    color=PROXIMITY_LINK_COLORS[prox_link],
                    thickness=1.5,
                    width=4,
                ),
                name=prox_link,
                legendgroup=prox_link,
                showlegend=show_legend,
                hovertemplate=(
                    "<b>%{customdata[0]}</b><br>"
                    "%{customdata[4]}<br>"
                    "FH Capacity: %{x:.1f}%<br>"
                    "Avg P5: %{customdata[2]:.1f} Mbps<br>"
                    "Avg P50: %{y:.1f} Mbps<br>"
                    "Avg P95: %{customdata[3]:.1f} Mbps<br>"
                    "Sats: %{customdata[1]}"
                    "<extra></extra>"
                ),
                customdata=np.stack(
                    [
                        subset["config_name"],
                        subset["n_sats"],
                        subset["avg_mbps_p5"],
                        subset["avg_mbps_p95"],
                        subset["display_id"],
                    ],
                    axis=-1,
                ),
            )
        )

    # Connect Pareto points
    pareto_sorted_all = pareto_df.sort_values("launches_pct")
    fig.add_trace(
        go.Scatter(
            x=pareto_sorted_all["launches_pct"],
            y=pareto_sorted_all["avg_mbps_p50"],
            mode="lines",
            line=dict(color="#888888", width=1, dash="dot"),
            showlegend=False,
            hoverinfo="skip",
        )
    )

    # 10 Mbps threshold
    fig.add_hline(
        y=10,
        line=dict(color="red", dash="dot", width=1.5),
        annotation_text="10 Mbps",
        annotation_position="bottom right",
    )

    fig.update_layout(
        title="Monte Carlo: Local Throughput P50 (Mean of U2U and U2D)",
        xaxis_title="% of Falcon Heavy Capacity",
        yaxis_title="Average Throughput P50 (Mbps)",
        hovermode="closest",
        template="plotly_white",
        width=1000,
        height=700,
        legend=dict(yanchor="top", y=0.99, xanchor="left", x=0.8),
    )

    fig.write_html(output_path)
    print(f"Saved: {output_path}")

    return pareto_df


def plot_pnt_with_errorbars(df: pd.DataFrame, output_path: Path):
    """
    Plot 2: PNT sigma2D P50 vs % FH capacity.
    All points show P50. Pareto points get P5-P95 error bars.
    Colored by archetype.
    Note: For PNT, lower is better. Y-axis capped at 50m.
    """
    fig = go.Figure()

    df = df.copy()
    df["launches_pct"] = df["launches"] * 100
    df["display_id"] = df["constellation_id"].apply(wrap_constellation_id)
    df["avg_mbps_p50"] = (df["u2u_mbps_p50"] + df["u2d_mbps_p50"]) / 2

    # Check if archetype column exists
    has_archetype = "archetype" in df.columns

    Y_MAX = 50  # Cap y-axis at 50m

    # Find Pareto frontier (minimize launches, minimize sigma2d, tiebreak by lower p95, then higher comms)
    pareto_df = compute_pareto_frontier(
        df,
        "launches_pct",
        "pnt_m_p50",
        minimize_y=True,
        tiebreaker_col="pnt_m_p95",
        tiebreaker_higher_better=False,
        tiebreaker2_col="avg_mbps_p50",
        tiebreaker2_higher_better=True,
    )
    pareto_ids = set(pareto_df["constellation_id"])

    # Non-Pareto points by archetype (faded, no error bars)
    non_pareto = df[~df["constellation_id"].isin(pareto_ids)]

    if has_archetype:
        for archetype in ARCHETYPE_ORDER:
            mask = non_pareto["archetype"] == archetype
            if mask.sum() == 0:
                continue
            subset = non_pareto[mask]

            # Clamp error bars to Y_MAX
            error_upper = np.minimum(
                subset["pnt_m_p95"] - subset["pnt_m_p50"], Y_MAX - subset["pnt_m_p50"]
            )
            error_upper = np.maximum(error_upper, 0)

            # Make color more transparent for non-pareto
            base_color = ARCHETYPE_COLORS[archetype]
            # Convert hex to rgba with low opacity
            r = int(base_color[1:3], 16)
            g = int(base_color[3:5], 16)
            b = int(base_color[5:7], 16)
            faded_color = f"rgba({r},{g},{b},0.15)"

            fig.add_trace(
                go.Scatter(
                    x=subset["launches_pct"],
                    y=subset["pnt_m_p50"],
                    mode="markers",
                    marker=dict(size=8, color=ARCHETYPE_COLORS[archetype], opacity=0.3),
                    error_y=dict(
                        type="data",
                        symmetric=False,
                        array=error_upper,
                        arrayminus=subset["pnt_m_p50"] - subset["pnt_m_p5"],
                        color=faded_color,
                        thickness=1,
                        width=2,
                    ),
                    name=archetype,
                    legendgroup=archetype,
                    hovertemplate=(
                        "<b>%{customdata[0]}</b><br>"
                        "%{customdata[4]}<br>"
                        "Archetype: %{customdata[5]}<br>"
                        "FH Capacity: %{x:.1f}%<br>"
                        "P5: %{customdata[2]:.1f} m<br>"
                        "P50: %{y:.1f} m<br>"
                        "P95: %{customdata[3]:.1f} m<br>"
                        "Sats: %{customdata[1]}"
                        "<extra></extra>"
                    ),
                    customdata=np.stack(
                        [
                            subset["config_name"],
                            subset["n_sats"],
                            subset["pnt_m_p5"],
                            subset["pnt_m_p95"],
                            subset["display_id"],
                            subset["archetype"],
                        ],
                        axis=-1,
                    ),
                )
            )
    else:
        # Clamp error bars to Y_MAX
        error_upper = np.minimum(
            non_pareto["pnt_m_p95"] - non_pareto["pnt_m_p50"],
            Y_MAX - non_pareto["pnt_m_p50"],
        )
        error_upper = np.maximum(error_upper, 0)

        fig.add_trace(
            go.Scatter(
                x=non_pareto["launches_pct"],
                y=non_pareto["pnt_m_p50"],
                mode="markers",
                marker=dict(size=8, color="#888888", opacity=0.4),
                error_y=dict(
                    type="data",
                    symmetric=False,
                    array=error_upper,
                    arrayminus=non_pareto["pnt_m_p50"] - non_pareto["pnt_m_p5"],
                    color="rgba(136,136,136,0.15)",
                    thickness=1,
                    width=2,
                ),
                name="Non-Pareto",
                hovertemplate=(
                    "<b>%{customdata[0]}</b><br>"
                    "%{customdata[4]}<br>"
                    "FH Capacity: %{x:.1f}%<br>"
                    "P5: %{customdata[2]:.1f} m<br>"
                    "P50: %{y:.1f} m<br>"
                    "P95: %{customdata[3]:.1f} m<br>"
                    "Sats: %{customdata[1]}"
                    "<extra></extra>"
                ),
                customdata=np.stack(
                    [
                        non_pareto["config_name"],
                        non_pareto["n_sats"],
                        non_pareto["pnt_m_p5"],
                        non_pareto["pnt_m_p95"],
                        non_pareto["display_id"],
                    ],
                    axis=-1,
                ),
            )
        )

    # Pareto points by archetype with error bars
    pareto_sorted = pareto_df.sort_values("launches_pct")

    if has_archetype:
        for archetype in ARCHETYPE_ORDER:
            mask = pareto_sorted["archetype"] == archetype
            if mask.sum() == 0:
                continue
            subset = pareto_sorted[mask]

            # Clamp error bars to Y_MAX for display
            error_upper = np.minimum(
                subset["pnt_m_p95"] - subset["pnt_m_p50"], Y_MAX - subset["pnt_m_p50"]
            )
            error_upper = np.maximum(error_upper, 0)

            # Check if already in legend from non-pareto
            show_legend = (
                archetype not in non_pareto["archetype"].values
                if has_archetype
                else True
            )

            fig.add_trace(
                go.Scatter(
                    x=subset["launches_pct"],
                    y=subset["pnt_m_p50"],
                    mode="markers",
                    marker=dict(
                        size=12,
                        color=ARCHETYPE_COLORS[archetype],
                        line=dict(width=1, color="white"),
                    ),
                    error_y=dict(
                        type="data",
                        symmetric=False,
                        array=error_upper,
                        arrayminus=subset["pnt_m_p50"] - subset["pnt_m_p5"],
                        color=ARCHETYPE_COLORS[archetype],
                        thickness=1.5,
                        width=4,
                    ),
                    name=archetype,
                    legendgroup=archetype,
                    showlegend=show_legend,
                    hovertemplate=(
                        "<b>%{customdata[0]}</b><br>"
                        "%{customdata[4]}<br>"
                        "Archetype: %{customdata[5]}<br>"
                        "FH Capacity: %{x:.1f}%<br>"
                        "P5: %{customdata[2]:.1f} m<br>"
                        "P50: %{y:.1f} m<br>"
                        "P95: %{customdata[3]:.1f} m<br>"
                        "Sats: %{customdata[1]}"
                        "<extra></extra>"
                    ),
                    customdata=np.stack(
                        [
                            subset["config_name"],
                            subset["n_sats"],
                            subset["pnt_m_p5"],
                            subset["pnt_m_p95"],
                            subset["display_id"],
                            subset["archetype"],
                        ],
                        axis=-1,
                    ),
                )
            )
    else:
        # Clamp error bars to Y_MAX for display
        error_upper = np.minimum(
            pareto_sorted["pnt_m_p95"] - pareto_sorted["pnt_m_p50"],
            Y_MAX - pareto_sorted["pnt_m_p50"],
        )
        error_upper = np.maximum(error_upper, 0)

        fig.add_trace(
            go.Scatter(
                x=pareto_sorted["launches_pct"],
                y=pareto_sorted["pnt_m_p50"],
                mode="markers",
                marker=dict(
                    size=12, color="#16a34a", line=dict(width=1, color="white")
                ),
                error_y=dict(
                    type="data",
                    symmetric=False,
                    array=error_upper,
                    arrayminus=pareto_sorted["pnt_m_p50"] - pareto_sorted["pnt_m_p5"],
                    color="#16a34a",
                    thickness=1.5,
                    width=4,
                ),
                name="Pareto (P5-P50-P95)",
                hovertemplate=(
                    "<b>%{customdata[0]}</b><br>"
                    "%{customdata[4]}<br>"
                    "FH Capacity: %{x:.1f}%<br>"
                    "P5: %{customdata[2]:.1f} m<br>"
                    "P50: %{y:.1f} m<br>"
                    "P95: %{customdata[3]:.1f} m<br>"
                    "Sats: %{customdata[1]}"
                    "<extra></extra>"
                ),
                customdata=np.stack(
                    [
                        pareto_sorted["config_name"],
                        pareto_sorted["n_sats"],
                        pareto_sorted["pnt_m_p5"],
                        pareto_sorted["pnt_m_p95"],
                        pareto_sorted["display_id"],
                    ],
                    axis=-1,
                ),
            )
        )

    # Add annotations for P95 values that exceed Y_MAX
    annotations = []
    exceed_rows = [
        (i, row)
        for i, (_, row) in enumerate(pareto_sorted.iterrows())
        if row["pnt_m_p95"] > Y_MAX
    ]
    for step_idx, (_, row) in enumerate(exceed_rows):
        # Step down each annotation by 15 pixels (less negative = lower)
        ay_offset = -25 + (step_idx * 15)
        # Use archetype color if available
        arrow_color = (
            ARCHETYPE_COLORS.get(row.get("archetype", ""), "#16a34a")
            if has_archetype
            else "#16a34a"
        )
        annotations.append(
            dict(
                x=row["launches_pct"],
                y=Y_MAX,
                text=f"P95: {row['pnt_m_p95']:.0f}m",
                showarrow=True,
                arrowhead=2,
                arrowsize=1,
                arrowwidth=1,
                arrowcolor=arrow_color,
                ax=0,
                ay=ay_offset,
                font=dict(size=10, color=arrow_color),
            )
        )

    # Connect Pareto points
    fig.add_trace(
        go.Scatter(
            x=pareto_sorted["launches_pct"],
            y=pareto_sorted["pnt_m_p50"],
            mode="lines",
            line=dict(color="#16a34a", width=1, dash="dot"),
            showlegend=False,
            hoverinfo="skip",
        )
    )

    fig.update_layout(
        title="Monte Carlo: PNT Position Accuracy P50 (Sigma 2D)",
        xaxis_title="% of Falcon Heavy Capacity",
        yaxis_title="Sigma 2D P50 (m) - Lower is Better",
        yaxis=dict(range=[0, Y_MAX]),
        hovermode="closest",
        template="plotly_white",
        width=1000,
        height=700,
        legend=dict(yanchor="top", y=0.99, xanchor="right", x=0.99),
        annotations=annotations,
    )

    fig.write_html(output_path)
    print(f"Saved: {output_path}")

    return pareto_df


def main():
    parser = argparse.ArgumentParser(description="Analyze MC trade study results.")
    parser.add_argument("csv_file", type=str, help="Path to MC results CSV")
    args = parser.parse_args()

    csv_path = Path(args.csv_file)
    if not csv_path.exists():
        print(f"Error: File not found: {csv_path}")
        sys.exit(1)

    print(f"Reading: {csv_path}")
    df = pd.read_csv(csv_path)
    print(f"Rows: {len(df)}")

    # Filter to only architectures with DTE payload
    df["has_dte"] = df["constellation_id"].apply(has_dte_payload)
    n_no_dte = (~df["has_dte"]).sum()
    df = df[df["has_dte"]].copy()
    print(f"Filtered out {n_no_dte} architectures with no DTE payload")
    print(f"Remaining: {len(df)}")

    # Create output directory
    output_dir = Path("plot") / csv_path.stem
    output_dir.mkdir(parents=True, exist_ok=True)

    # Generate plots
    comms_pareto = plot_comms_with_errorbars(df, output_dir / "mc_comms.html")
    print(f"  Comms Pareto points: {len(comms_pareto)}")

    pnt_pareto = plot_pnt_with_errorbars(df, output_dir / "mc_pnt.html")
    print(f"  PNT Pareto points: {len(pnt_pareto)}")

    # Find overlap between Pareto frontiers
    comms_ids = set(comms_pareto["constellation_id"])
    pnt_ids = set(pnt_pareto["constellation_id"])
    overlap_ids = comms_ids & pnt_ids

    print(f"\n{'=' * 60}")
    print("Pareto Frontier Overlap Analysis")
    print(f"{'=' * 60}")
    print(f"Comms-only Pareto: {len(comms_ids - pnt_ids)}")
    print(f"PNT-only Pareto: {len(pnt_ids - comms_ids)}")
    print(f"Both Pareto (overlap): {len(overlap_ids)}")

    if overlap_ids:
        print(f"\nOverlapping architectures:")
        overlap_df = df[df["constellation_id"].isin(overlap_ids)].copy()
        overlap_df["avg_mbps_p50"] = (
            overlap_df["u2u_mbps_p50"] + overlap_df["u2d_mbps_p50"]
        ) / 2
        overlap_df["launches_pct"] = overlap_df["launches"] * 100
        overlap_df = overlap_df.sort_values("launches_pct")

        for _, row in overlap_df.iterrows():
            print(
                f"  {row['config_name']}: {row['n_sats']} sats, "
                f"{row['launches_pct']:.1f}% FH, "
                f"{row['avg_mbps_p50']:.1f} Mbps, "
                f"{row['pnt_m_p50']:.1f} m"
            )

        # Save overlap to CSV
        overlap_csv = output_dir / "pareto_overlap.csv"
        overlap_df.to_csv(overlap_csv, index=False)
        print(f"\nSaved: {overlap_csv}")

    print("\nDone!")


if __name__ == "__main__":
    main()
