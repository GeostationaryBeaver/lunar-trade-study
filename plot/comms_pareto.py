#!/usr/bin/env python3
"""
comms_pareto.py

Compute Pareto-optimal constellations for communications performance.
Pareto frontier minimizes launch cost while maximizing U2U throughput.

Outputs:
- CSV with Pareto-optimal configurations per TRL
- Interactive HTML plot with Pareto frontiers by TRL

Usage:
    python comms_pareto.py <results.csv>
    python comms_pareto.py downselect_comms3_classified.csv
"""

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.graph_objects as go
from scipy.interpolate import PchipInterpolator


SPACECRAFT_ORDER = [
    "HERITAGE",
    "MEDIUM_TRL",
    "LOW_TRL",
    "MIN_TRL",
]

SPACECRAFT_COLORS = {
    "HERITAGE": "#d62728",
    "MEDIUM_TRL": "#ff7f0e",
    "LOW_TRL": "#2ca02c",
    "MIN_TRL": "#1f77b4",
}

SPACECRAFT_LABELS = {
    "HERITAGE": "Heritage",
    "MEDIUM_TRL": "Medium TRL",
    "LOW_TRL": "Low TRL",
    "MIN_TRL": "Min TRL",
}

THRESHOLD_MBPS = 10


def extract_trl(name: str) -> str:
    for trl in SPACECRAFT_ORDER:
        if trl in str(name):
            return trl
    return "UNKNOWN"


def extract_geometry(name: str) -> str:
    for trl in ["_HERITAGE", "_MEDIUM_TRL", "_LOW_TRL", "_MIN_TRL"]:
        if name.endswith(trl):
            return name[: -len(trl)]
    return name


def compute_pareto_frontier(
    df: pd.DataFrame, cost_col: str, throughput_col: str
) -> pd.DataFrame:
    """
    Find Pareto-optimal points: minimize cost, maximize throughput.
    Point i is dominated if there exists j with lower/equal cost AND higher/equal throughput
    (with at least one strict inequality).

    For ties at same (cost, throughput), use pnt_m_p95 as tiebreaker (lower is better),
    keeping only the best one.
    """
    pareto_mask = np.ones(len(df), dtype=bool)

    costs = df[cost_col].values
    throughputs = df[throughput_col].values

    for i in range(len(df)):
        for j in range(len(df)):
            if i != j:
                if (
                    costs[j] <= costs[i]
                    and throughputs[j] >= throughputs[i]
                    and (costs[j] < costs[i] or throughputs[j] > throughputs[i])
                ):
                    pareto_mask[i] = False
                    break

    pareto_df = df[pareto_mask].copy()

    # Tiebreaker: for points with same (cost, throughput), keep only the one with best pnt_m_p95
    # Round to avoid floating point issues
    pareto_df["_cost_round"] = pareto_df[cost_col].round(4)
    pareto_df["_tp_round"] = pareto_df[throughput_col].round(4)

    # Sort by tiebreaker (pnt_m_p95 ascending) then take first per group
    pareto_df = pareto_df.sort_values("pnt_m_p95")
    pareto_df = pareto_df.drop_duplicates(
        subset=["_cost_round", "_tp_round"], keep="first"
    )
    pareto_df = pareto_df.drop(columns=["_cost_round", "_tp_round"])

    return pareto_df


def plot_pareto_html(df: pd.DataFrame, pareto_by_trl: dict, output_path: Path):
    """Generate interactive HTML plot with Pareto frontiers by TRL."""
    fig = go.Figure()

    for trl in ["HERITAGE", "MEDIUM_TRL", "LOW_TRL", "MIN_TRL"]:
        # Plot ALL points for this TRL (faded), including below threshold
        all_trl = df[df["trl"] == trl]
        if len(all_trl) == 0:
            continue

        # Show in legend only if no Pareto points (like Heritage)
        show_in_legend = trl not in pareto_by_trl

        fig.add_trace(
            go.Scatter(
                x=all_trl["launches_pct"],
                y=all_trl["u2u_mbps_p5"],
                mode="markers",
                marker=dict(
                    size=8,
                    color=SPACECRAFT_COLORS[trl],
                    opacity=0.25,
                ),
                name=SPACECRAFT_LABELS[trl],
                showlegend=show_in_legend,
                hoverinfo="skip",
            )
        )

        # Plot Pareto points (solid)
        if trl in pareto_by_trl:
            pareto = pareto_by_trl[trl]

            display_ids = pareto["constellation_id"].apply(
                lambda x: str(x).replace(")_S", ")<br>S")
            )

            fig.add_trace(
                go.Scatter(
                    x=pareto["launches_pct"],
                    y=pareto["u2u_mbps_p5"],
                    mode="markers",
                    marker=dict(
                        size=12,
                        color=SPACECRAFT_COLORS[trl],
                        line=dict(width=1, color="white"),
                    ),
                    text=display_ids,
                    customdata=np.stack(
                        [
                            pareto["trl"],
                            pareto["n_sats"],
                            pareto["launches_pct"],
                            pareto["u2u_mbps_p5"],
                            pareto["u2d_mbps_p5"],
                            pareto["pnt_m_p95"],
                            pareto["geometry_id"],
                        ],
                        axis=-1,
                    ),
                    hovertemplate=(
                        "<b>%{customdata[6]}</b><br>"
                        "TRL: %{customdata[0]}<br>"
                        "Sats: %{customdata[1]}<br>"
                        "FH Capacity: %{customdata[2]:.1f}%<br>"
                        "U2U p5: %{customdata[3]:.1f} Mbps<br>"
                        "U2D p5: %{customdata[4]:.1f} Mbps<br>"
                        "PNT p95: %{customdata[5]:.1f} m"
                        "<extra></extra>"
                    ),
                    name=SPACECRAFT_LABELS[trl],
                )
            )

            # Smooth Pareto frontier line
            pareto_sorted = pareto.sort_values("launches_pct")
            unique_data = {}
            for _, row in pareto_sorted.iterrows():
                x = row["launches_pct"]
                y = row["u2u_mbps_p5"]
                if x not in unique_data or y > unique_data[x]:
                    unique_data[x] = y

            unique_x = np.array(sorted(unique_data.keys()))
            unique_y = np.array([unique_data[x] for x in unique_x])

            if len(unique_x) > 2:
                x_smooth = np.linspace(unique_x.min(), unique_x.max(), 200)
                interp = PchipInterpolator(unique_x, unique_y)
                y_smooth = interp(x_smooth)
                fig.add_trace(
                    go.Scatter(
                        x=x_smooth,
                        y=y_smooth,
                        mode="lines",
                        line=dict(color=SPACECRAFT_COLORS[trl], width=2, dash="dash"),
                        showlegend=False,
                        hoverinfo="skip",
                    )
                )

    # Add threshold line
    fig.add_hline(
        y=THRESHOLD_MBPS,
        line=dict(color="red", dash="dot", width=1.5),
        annotation_text=f"{THRESHOLD_MBPS} Mbps threshold",
        annotation_position="bottom right",
    )

    # Add utopia point
    fig.add_trace(
        go.Scatter(
            x=[5],
            y=[480],
            mode="markers+text",
            marker=dict(
                size=20, symbol="star", color="gold", line=dict(width=1, color="black")
            ),
            text=["Utopia"],
            textposition="middle right",
            textfont=dict(size=12, color="black"),
            hoverinfo="skip",
            showlegend=False,
        )
    )

    fig.update_layout(
        title="U2U Throughput vs Launch Cost by TRL Level",
        xaxis_title="% of Falcon Heavy Capacity",
        yaxis_title="U2U Throughput p5 (Mbps)",
        hovermode="closest",
        template="plotly_white",
        width=1000,
        height=700,
        legend=dict(yanchor="top", y=0.99, xanchor="right", x=0.99),
    )

    fig.update_xaxes(range=[0, 270])
    fig.update_yaxes(range=[0, 500])

    fig.write_html(output_path)
    print(f"Saved: {output_path}")


def main():
    parser = argparse.ArgumentParser(
        description="Compute comms Pareto frontier (minimize cost, maximize throughput)."
    )
    parser.add_argument(
        "csv_file",
        type=str,
        help="Path to CSV file with constellation results",
    )
    parser.add_argument(
        "--threshold",
        type=float,
        default=THRESHOLD_MBPS,
        help=f"Minimum U2U throughput threshold in Mbps (default: {THRESHOLD_MBPS})",
    )
    args = parser.parse_args()

    csv_path = Path(args.csv_file)
    if not csv_path.exists():
        print(f"Error: File not found: {csv_path}")
        sys.exit(1)

    print(f"Reading: {csv_path}")
    df = pd.read_csv(csv_path)
    print(f"Total rows: {len(df)}")

    # Check required columns
    required = [
        "config_name",
        "constellation_id",
        "n_sats",
        "launches",
        "u2u_mbps_p5",
        "u2d_mbps_p5",
        "pnt_m_p95",
    ]
    missing = [c for c in required if c not in df.columns]
    if missing:
        print(f"Error: Missing columns: {missing}")
        sys.exit(1)

    # Add derived columns
    df["trl"] = df["config_name"].apply(extract_trl)
    df["geometry_id"] = df["config_name"].apply(extract_geometry)
    df["launches_pct"] = df["launches"] * 100

    # Filter invalid PNT
    df = df[df["pnt_m_p95"] < 100000].copy()

    # Compute Pareto frontier per TRL
    print(f"\nComputing Pareto frontiers (U2U >= {args.threshold} Mbps):")
    print("=" * 60)

    pareto_by_trl = {}
    all_pareto = []

    for trl in ["MEDIUM_TRL", "LOW_TRL", "MIN_TRL"]:
        subset = df[(df["trl"] == trl) & (df["u2u_mbps_p5"] >= args.threshold)]
        if len(subset) == 0:
            print(f"{trl}: 0 configs pass threshold")
            continue

        pareto = compute_pareto_frontier(subset, "launches", "u2u_mbps_p5")
        pareto_by_trl[trl] = pareto
        all_pareto.append(pareto)

        n_geoms = pareto["geometry_id"].nunique()
        print(f"{trl}: {len(pareto)} Pareto points, {n_geoms} unique geometries")

    if not all_pareto:
        print("Error: No Pareto-optimal configurations found")
        sys.exit(1)

    # Combine all Pareto points
    combined_pareto = pd.concat(all_pareto, ignore_index=True)
    combined_pareto = combined_pareto.sort_values(["trl", "launches_pct"])

    # Output paths - plot/<basename>/ at root level
    base_name = csv_path.stem
    output_dir = Path("plot") / base_name
    output_dir.mkdir(parents=True, exist_ok=True)

    csv_output = output_dir / f"{base_name}_comms_pareto.csv"
    html_output = output_dir / f"{base_name}_comms_pareto.html"

    # Save CSV
    combined_pareto.to_csv(csv_output, index=False)
    print(f"\nSaved: {csv_output}")

    # Generate HTML plot
    plot_pareto_html(df, pareto_by_trl, html_output)

    # Summary stats
    print(f"\n{'=' * 60}")
    print("Summary")
    print(f"{'=' * 60}")
    total_geoms = combined_pareto["geometry_id"].nunique()
    print(f"Total unique Pareto-optimal geometries: {total_geoms}")
    print(f"Geometries by TRL:")
    for trl in ["MEDIUM_TRL", "LOW_TRL", "MIN_TRL"]:
        if trl in pareto_by_trl:
            geoms = pareto_by_trl[trl]["geometry_id"].unique()
            print(f"  {trl}: {len(geoms)}")

    print("\nDone!")


if __name__ == "__main__":
    main()
