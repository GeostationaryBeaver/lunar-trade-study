#!/usr/bin/env python3
"""
compare_final.py

Compare final P1-P4 architectures against the MC tradespace.
Generates Pareto frontier plots with P1-P4 highlighted.

Usage:
    python compare_final.py <run1_vs_run5.csv>
"""

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.graph_objects as go


def compute_pareto_frontier(
    df: pd.DataFrame, x_col: str, y_col: str, minimize_y: bool = False
) -> pd.DataFrame:
    """
    Find Pareto-optimal points (minimize x, maximize or minimize y).
    """
    pareto_mask = np.ones(len(df), dtype=bool)

    for i, (x_i, y_i) in enumerate(zip(df[x_col], df[y_col])):
        for j, (x_j, y_j) in enumerate(zip(df[x_col], df[y_col])):
            if i != j:
                if minimize_y:
                    # j dominates i if j has lower x and lower y
                    if x_j <= x_i and y_j <= y_i and (x_j < x_i or y_j < y_i):
                        pareto_mask[i] = False
                        break
                else:
                    # j dominates i if j has lower x and higher y
                    if x_j <= x_i and y_j >= y_i and (x_j < x_i or y_j > y_i):
                        pareto_mask[i] = False
                        break

    return df[pareto_mask].copy()


def plot_throughput_tradespace(
    df: pd.DataFrame, p_configs: pd.DataFrame, output_path: Path
):
    """Plot throughput vs cost with P1-P4 highlighted."""
    fig = go.Figure()

    # Compute average throughput
    df = df.copy()
    df["avg_mbps_p50"] = (df["u2u_mbps_p50"] + df["u2d_mbps_p50"]) / 2
    df["launches_pct"] = df["launches"] * 100

    p_configs = p_configs.copy()
    p_configs["avg_mbps_p50"] = (
        p_configs["u2u_mbps_p50"] + p_configs["u2d_mbps_p50"]
    ) / 2
    p_configs["launches_pct"] = p_configs["launches"] * 100

    # Separate MC configs, P configs, and benchmarks
    mc_df = df[
        ~df["config_name"].str.startswith("P")
        & ~df["config_name"].str.startswith("lit_")
    ]
    bench_df = df[df["config_name"].str.startswith("lit_")].copy()
    bench_df["avg_mbps_p50"] = (bench_df["u2u_mbps_p50"] + bench_df["u2d_mbps_p50"]) / 2
    bench_df["launches_pct"] = bench_df["launches"] * 100

    # Compute Pareto frontier on MC configs only
    pareto_df = compute_pareto_frontier(
        mc_df, "launches_pct", "avg_mbps_p50", minimize_y=False
    )
    pareto_ids = set(pareto_df["config_name"])

    # Plot non-Pareto MC points (faded)
    non_pareto = mc_df[~mc_df["config_name"].isin(pareto_ids)]
    fig.add_trace(
        go.Scatter(
            x=non_pareto["launches_pct"],
            y=non_pareto["avg_mbps_p50"],
            mode="markers",
            marker=dict(size=8, color="#888888", opacity=0.3),
            name="Design Space",
            hovertemplate="<b>%{text}</b><br>FH: %{x:.1f}%<br>Throughput: %{y:.1f} Mbps<extra></extra>",
            text=non_pareto["config_name"],
        )
    )

    # Plot Pareto MC points (solid gray)
    fig.add_trace(
        go.Scatter(
            x=pareto_df["launches_pct"],
            y=pareto_df["avg_mbps_p50"],
            mode="markers",
            marker=dict(size=10, color="#888888", line=dict(width=1, color="white")),
            name="Pareto Frontier",
            hovertemplate="<b>%{text}</b><br>FH: %{x:.1f}%<br>Throughput: %{y:.1f} Mbps<extra></extra>",
            text=pareto_df["config_name"],
        )
    )

    # Connect Pareto points with line
    pareto_sorted = pareto_df.sort_values("launches_pct")
    fig.add_trace(
        go.Scatter(
            x=pareto_sorted["launches_pct"],
            y=pareto_sorted["avg_mbps_p50"],
            mode="lines",
            line=dict(color="#888888", width=1.5, dash="dot"),
            showlegend=False,
            hoverinfo="skip",
        )
    )

    # Plot P1-P4 as highlighted points
    colors = ["#e41a1c", "#377eb8", "#4daf4a", "#984ea3"]  # Red, Blue, Green, Purple
    for i, (_, row) in enumerate(p_configs.iterrows()):
        phase = row["config_name"].split("_")[0]
        avg_p50 = row["avg_mbps_p50"]

        fig.add_trace(
            go.Scatter(
                x=[row["launches_pct"]],
                y=[avg_p50],
                mode="markers+text",
                marker=dict(
                    size=16,
                    color=colors[i],
                    symbol="star",
                    line=dict(width=2, color="white"),
                ),
                text=[phase],
                textposition="top center",
                textfont=dict(size=12, color=colors[i]),
                name=phase,
                hovertemplate=f"<b>{phase}</b><br>FH: %{{x:.1f}}%<br>Throughput: %{{y:.1f}} Mbps<extra></extra>",
            )
        )

    # Plot benchmarks as blue diamonds
    if len(bench_df) > 0:
        for _, row in bench_df.iterrows():
            label = row["config_name"].replace("lit_", "")
            fig.add_trace(
                go.Scatter(
                    x=[row["launches_pct"]],
                    y=[row["avg_mbps_p50"]],
                    mode="markers+text",
                    marker=dict(
                        size=12,
                        color="#1f77b4",
                        symbol="diamond",
                        line=dict(width=1, color="white"),
                    ),
                    text=[label],
                    textposition="bottom center",
                    textfont=dict(size=9, color="#1f77b4"),
                    name=label,
                    showlegend=False,
                    hovertemplate=f"<b>{label}</b><br>FH: %{{x:.1f}}%<br>Throughput: %{{y:.1f}} Mbps<extra></extra>",
                )
            )

    fig.update_layout(
        title="Local Throughput vs Launch Cost: Final Architectures",
        xaxis_title="% Falcon Heavy Capacity",
        yaxis_title="Average Local Throughput P50 (Mbps)",
        template="plotly_white",
        width=900,
        height=650,
        legend=dict(yanchor="bottom", y=0.01, xanchor="right", x=0.99),
    )

    # Extend y-axis to give room for labels below zero-throughput points
    fig.update_yaxes(range=[-20, None])

    fig.write_html(output_path)
    print(f"Saved: {output_path}")


def plot_pnt_tradespace(df: pd.DataFrame, p_configs: pd.DataFrame, output_path: Path):
    """Plot PNT error vs cost with P1-P4 highlighted."""
    fig = go.Figure()

    df = df.copy()
    df["launches_pct"] = df["launches"] * 100

    p_configs = p_configs.copy()
    p_configs["launches_pct"] = p_configs["launches"] * 100

    # Filter out no-solution cases for Pareto computation
    df_valid = df[df["pnt_m_p50"] < 100000].copy()
    mc_df = df_valid[
        ~df_valid["config_name"].str.startswith("P")
        & ~df_valid["config_name"].str.startswith("lit_")
    ]
    bench_df = df_valid[df_valid["config_name"].str.startswith("lit_")].copy()
    bench_df["launches_pct"] = bench_df["launches"] * 100

    # Compute Pareto frontier (minimize both cost and error)
    pareto_df = compute_pareto_frontier(
        mc_df, "launches_pct", "pnt_m_p50", minimize_y=True
    )
    pareto_ids = set(pareto_df["config_name"])

    # Plot non-Pareto MC points (faded)
    non_pareto = mc_df[~mc_df["config_name"].isin(pareto_ids)]
    fig.add_trace(
        go.Scatter(
            x=non_pareto["launches_pct"],
            y=non_pareto["pnt_m_p50"],
            mode="markers",
            marker=dict(size=8, color="#888888", opacity=0.3),
            name="Design Space",
            hovertemplate="<b>%{text}</b><br>FH: %{x:.1f}%<br>PNT: %{y:.1f} m<extra></extra>",
            text=non_pareto["config_name"],
        )
    )

    # Plot Pareto MC points (solid gray)
    fig.add_trace(
        go.Scatter(
            x=pareto_df["launches_pct"],
            y=pareto_df["pnt_m_p50"],
            mode="markers",
            marker=dict(size=10, color="#888888", line=dict(width=1, color="white")),
            name="Pareto Frontier",
            hovertemplate="<b>%{text}</b><br>FH: %{x:.1f}%<br>PNT: %{y:.1f} m<extra></extra>",
            text=pareto_df["config_name"],
        )
    )

    # Connect Pareto points with line
    pareto_sorted = pareto_df.sort_values("launches_pct")
    fig.add_trace(
        go.Scatter(
            x=pareto_sorted["launches_pct"],
            y=pareto_sorted["pnt_m_p50"],
            mode="lines",
            line=dict(color="#888888", width=1.5, dash="dot"),
            showlegend=False,
            hoverinfo="skip",
        )
    )

    # Plot P1-P4 as highlighted points
    colors = ["#e41a1c", "#377eb8", "#4daf4a", "#984ea3"]
    for i, (_, row) in enumerate(p_configs.iterrows()):
        phase = row["config_name"].split("_")[0]
        pnt_val = row["pnt_m_p50"]

        # Handle no-solution case
        if pnt_val >= 100000:
            # Plot at top of chart with annotation
            fig.add_trace(
                go.Scatter(
                    x=[row["launches_pct"]],
                    y=[100],  # Plot at y=100 as placeholder
                    mode="markers+text",
                    marker=dict(
                        size=16,
                        color=colors[i],
                        symbol="star",
                        line=dict(width=2, color="white"),
                    ),
                    text=[f"{phase} (no fix)"],
                    textposition="top center",
                    textfont=dict(size=12, color=colors[i]),
                    name=phase,
                    hovertemplate=f"<b>{phase}</b><br>FH: %{{x:.1f}}%<br>PNT: No solution<extra></extra>",
                )
            )
        else:
            fig.add_trace(
                go.Scatter(
                    x=[row["launches_pct"]],
                    y=[pnt_val],
                    mode="markers+text",
                    marker=dict(
                        size=16,
                        color=colors[i],
                        symbol="star",
                        line=dict(width=2, color="white"),
                    ),
                    text=[phase],
                    textposition="top center",
                    textfont=dict(size=12, color=colors[i]),
                    name=phase,
                    hovertemplate=f"<b>{phase}</b><br>FH: %{{x:.1f}}%<br>PNT: %{{y:.1f}} m<extra></extra>",
                )
            )

    # Plot benchmarks as blue diamonds
    if len(bench_df) > 0:
        for _, row in bench_df.iterrows():
            label = row["config_name"].replace("lit_", "")
            fig.add_trace(
                go.Scatter(
                    x=[row["launches_pct"]],
                    y=[row["pnt_m_p50"]],
                    mode="markers+text",
                    marker=dict(
                        size=12,
                        color="#1f77b4",
                        symbol="diamond",
                        line=dict(width=1, color="white"),
                    ),
                    text=[label],
                    textposition="top center",
                    textfont=dict(size=9, color="#1f77b4"),
                    name=label,
                    showlegend=False,
                    hovertemplate=f"<b>{label}</b><br>FH: %{{x:.1f}}%<br>PNT: %{{y:.1f}} m<extra></extra>",
                )
            )

    fig.update_layout(
        title="Position Error vs Launch Cost: Final Architectures",
        xaxis_title="% Falcon Heavy Capacity",
        yaxis_title="Horizontal Position Error P50 (m)",
        template="plotly_white",
        width=900,
        height=650,
        legend=dict(yanchor="top", y=0.99, xanchor="right", x=0.99),
    )

    # Set y-axis to reasonable range
    fig.update_yaxes(range=[0, 30])

    fig.write_html(output_path)
    print(f"Saved: {output_path}")


def plot_pnt_vs_comms_tradespace(
    df: pd.DataFrame, p_configs: pd.DataFrame, output_path: Path
):
    """Plot PNT error vs throughput with P1-P4 highlighted."""
    fig = go.Figure()

    # Compute average throughput
    df = df.copy()
    df["avg_mbps_p50"] = (df["u2u_mbps_p50"] + df["u2d_mbps_p50"]) / 2

    p_configs = p_configs.copy()
    p_configs["avg_mbps_p50"] = (
        p_configs["u2u_mbps_p50"] + p_configs["u2d_mbps_p50"]
    ) / 2

    # Filter out no-solution cases
    df_valid = df[df["pnt_m_p50"] < 100000].copy()
    mc_df = df_valid[~df_valid["config_name"].str.startswith("P")]

    # Compute Pareto frontier (maximize throughput, minimize PNT)
    pareto_mask = np.ones(len(mc_df), dtype=bool)
    pnt_vals = mc_df["pnt_m_p50"].values
    tput_vals = mc_df["avg_mbps_p50"].values

    for i in range(len(mc_df)):
        for j in range(len(mc_df)):
            if i != j:
                # j dominates i if j has higher throughput and lower PNT
                if (
                    tput_vals[j] >= tput_vals[i]
                    and pnt_vals[j] <= pnt_vals[i]
                    and (tput_vals[j] > tput_vals[i] or pnt_vals[j] < pnt_vals[i])
                ):
                    pareto_mask[i] = False
                    break

    pareto_df = mc_df[pareto_mask].copy()
    pareto_ids = set(pareto_df["config_name"])

    # Plot non-Pareto MC points (faded)
    non_pareto = mc_df[~mc_df["config_name"].isin(pareto_ids)]
    fig.add_trace(
        go.Scatter(
            x=non_pareto["avg_mbps_p50"],
            y=non_pareto["pnt_m_p50"],
            mode="markers",
            marker=dict(size=8, color="#888888", opacity=0.3),
            name="Design Space",
            hovertemplate="<b>%{text}</b><br>Throughput: %{x:.1f} Mbps<br>PNT: %{y:.1f} m<extra></extra>",
            text=non_pareto["config_name"],
        )
    )

    # Plot Pareto MC points (solid gray)
    fig.add_trace(
        go.Scatter(
            x=pareto_df["avg_mbps_p50"],
            y=pareto_df["pnt_m_p50"],
            mode="markers",
            marker=dict(size=10, color="#888888", line=dict(width=1, color="white")),
            name="Pareto Frontier",
            hovertemplate="<b>%{text}</b><br>Throughput: %{x:.1f} Mbps<br>PNT: %{y:.1f} m<extra></extra>",
            text=pareto_df["config_name"],
        )
    )

    # Connect Pareto points with line (sort by throughput)
    pareto_sorted = pareto_df.sort_values("avg_mbps_p50")
    fig.add_trace(
        go.Scatter(
            x=pareto_sorted["avg_mbps_p50"],
            y=pareto_sorted["pnt_m_p50"],
            mode="lines",
            line=dict(color="#888888", width=1.5, dash="dot"),
            showlegend=False,
            hoverinfo="skip",
        )
    )

    # Add utopia point
    fig.add_trace(
        go.Scatter(
            x=[250],
            y=[5],
            mode="markers+text",
            marker=dict(
                size=14,
                color="#FFD700",
                symbol="star",
                line=dict(width=1, color="black"),
            ),
            text=["Utopia"],
            textposition="bottom center",
            textfont=dict(size=11, color="black"),
            name="Utopia Point",
            hovertemplate="<b>Utopia Point</b><br>Throughput: 250 Mbps<br>PNT: 5 m<extra></extra>",
        )
    )

    # Plot P1-P4 as highlighted points
    colors = ["#e41a1c", "#377eb8", "#4daf4a", "#984ea3"]
    for i, (_, row) in enumerate(p_configs.iterrows()):
        phase = row["config_name"].split("_")[0]
        pnt_val = row["pnt_m_p50"]

        # Skip no-solution cases (P50 >= 100000)
        if pnt_val >= 100000:
            continue

        fig.add_trace(
            go.Scatter(
                x=[row["avg_mbps_p50"]],
                y=[pnt_val],
                mode="markers+text",
                marker=dict(
                    size=16,
                    color=colors[i],
                    symbol="star",
                    line=dict(width=2, color="white"),
                ),
                text=[phase],
                textposition="top center",
                textfont=dict(size=12, color=colors[i]),
                name=phase,
                hovertemplate=f"<b>{phase}</b><br>Throughput: %{{x:.1f}} Mbps<br>PNT: %{{y:.1f}} m<extra></extra>",
            )
        )

    fig.update_layout(
        title="Position Error vs Local Throughput: Final Architectures",
        xaxis_title="Average Local Throughput P50 (Mbps)",
        yaxis_title="Horizontal Position Error P50 (m)",
        template="plotly_white",
        width=900,
        height=650,
        legend=dict(yanchor="top", y=0.99, xanchor="right", x=0.99),
    )

    # Set y-axis to reasonable range
    fig.update_yaxes(range=[0, 30])

    fig.write_html(output_path)
    print(f"Saved: {output_path}")


def print_summary(df: pd.DataFrame, p_configs: pd.DataFrame):
    """Print summary comparison."""
    print("\n" + "=" * 70)
    print("Final Architecture Comparison")
    print("=" * 70)

    df = df.copy()
    df["avg_mbps_p50"] = (df["u2u_mbps_p50"] + df["u2d_mbps_p50"]) / 2
    df["launches_pct"] = df["launches"] * 100

    mc_df = df[~df["config_name"].str.startswith("P")]

    # Pareto frontiers
    pareto_tput = compute_pareto_frontier(
        mc_df, "launches_pct", "avg_mbps_p50", minimize_y=False
    )
    mc_valid = mc_df[mc_df["pnt_m_p50"] < 100000]
    pareto_pnt = compute_pareto_frontier(
        mc_valid, "launches_pct", "pnt_m_p50", minimize_y=True
    )

    print(f"\nMC Design Space: {len(mc_df)} configurations")
    print(f"Throughput Pareto: {len(pareto_tput)} configurations")
    print(f"PNT Pareto: {len(pareto_pnt)} configurations")

    print("\n" + "-" * 70)
    print("P1-P4 Performance:")
    print("-" * 70)

    for _, row in p_configs.iterrows():
        name = row["config_name"]
        phase = name.split("_")[0]
        avg_tput = (row["u2u_mbps_p50"] + row["u2d_mbps_p50"]) / 2
        pnt = row["pnt_m_p50"]
        fh = row["launches"] * 100

        # Check if on Pareto
        on_tput_pareto = any(
            (abs(pareto_tput["launches_pct"] - fh) < 0.1)
            & (abs(pareto_tput["avg_mbps_p50"] - avg_tput) < 0.1)
        )
        on_pnt_pareto = (
            any(
                (abs(pareto_pnt["launches_pct"] - fh) < 0.1)
                & (abs(pareto_pnt["pnt_m_p50"] - pnt) < 0.1)
            )
            if pnt < 100000
            else False
        )

        pnt_str = f"{pnt:.1f} m" if pnt < 100000 else "No fix"

        print(f"\n{phase}:")
        print(f"  FH Capacity: {fh:.0f}%")
        print(
            f"  Throughput P50: {avg_tput:.1f} Mbps {'(on Pareto)' if on_tput_pareto else ''}"
        )
        print(f"  PNT P50: {pnt_str} {'(on Pareto)' if on_pnt_pareto else ''}")
        print(f"  DTE Threshold: {row['dte_pct_threshold']:.1f}%")


def main():
    parser = argparse.ArgumentParser(
        description="Compare final P1-P4 architectures against MC tradespace."
    )
    parser.add_argument("csv_file", type=str, help="Path to combined CSV")
    args = parser.parse_args()

    csv_path = Path(args.csv_file)
    if not csv_path.exists():
        print(f"Error: File not found: {csv_path}")
        sys.exit(1)

    print(f"Reading: {csv_path}")
    df = pd.read_csv(csv_path)
    print(f"Total rows: {len(df)}")

    # Separate P configs
    p_configs = df[df["config_name"].str.startswith("P")].copy()
    print(f"P1-P4 configs found: {len(p_configs)}")

    if len(p_configs) == 0:
        print("Error: No P1-P4 configurations found")
        sys.exit(1)

    # Create output directory
    output_dir = Path("plot")
    output_dir.mkdir(parents=True, exist_ok=True)

    # Generate plots
    plot_throughput_tradespace(df, p_configs, output_dir / "final_throughput.html")
    plot_pnt_tradespace(df, p_configs, output_dir / "final_pnt.html")

    # Print summary
    print_summary(df, p_configs)

    print("\nDone!")


if __name__ == "__main__":
    main()
