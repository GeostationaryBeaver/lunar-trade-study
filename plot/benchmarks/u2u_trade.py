"""
plot_tradespace.py

Generate tradespace plots for constellation analysis:
1. Full tradespace with Pareto frontier, colored by archetype
2. Pareto-only points colored by launches (PNG + interactive HTML)

Usage:
    python plot_tradespace.py <csv_file>
    python plot_tradespace.py results/arch.csv
"""

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
import plotly.graph_objects as go


def compute_pareto_frontier(df: pd.DataFrame, x_col: str, y_col: str) -> pd.DataFrame:
    """
    Find Pareto-optimal points where lower is better for both objectives.
    """
    pareto_mask = np.ones(len(df), dtype=bool)

    for i, (x_i, y_i) in enumerate(zip(df[x_col], df[y_col])):
        for j, (x_j, y_j) in enumerate(zip(df[x_col], df[y_col])):
            if i != j:
                # j dominates i if j is better or equal in both and strictly better in at least one
                if x_j <= x_i and y_j <= y_i and (x_j < x_i or y_j < y_i):
                    pareto_mask[i] = False
                    break

    return df[pareto_mask].copy()


def plot_full_tradespace(df: pd.DataFrame, output_path: Path, utopia: tuple):
    """
    Plot full tradespace with all points, Pareto frontier, colored by config/archetype.
    """
    fig, ax = plt.subplots(figsize=(10, 8))

    # Get unique configs and assign colors
    configs = df["config_name"].unique()
    colors = plt.cm.tab10(np.linspace(0, 1, len(configs)))
    config_colors = dict(zip(configs, colors))

    # Plot all points by config
    for config in configs:
        mask = df["config_name"] == config
        ax.scatter(
            df.loc[mask, "launches"],
            df.loc[mask, "pnt_m_p50"],
            c=[config_colors[config]],
            label=config,
            alpha=0.7,
            s=80,
            edgecolors="white",
            linewidths=0.5,
        )

    # Compute and plot Pareto frontier
    pareto_df = compute_pareto_frontier(df, "launches", "pnt_m_p50")
    pareto_sorted = pareto_df.sort_values("launches")

    ax.plot(
        pareto_sorted["launches"],
        pareto_sorted["pnt_m_p50"],
        "k--",
        linewidth=1.5,
        alpha=0.7,
        label="Pareto Frontier",
    )

    ax.set_xlabel("Launches", fontsize=12)
    ax.set_ylabel(r"Horizontal Position Accuracy, $\sigma_{2D}$ (m)", fontsize=12)
    ax.set_title("PNT Performance vs Cost", fontsize=14)
    ax.legend(loc="upper right", fontsize=9)
    ax.grid(True, alpha=0.3)

    # Set axis limits with padding
    x_max = df["launches"].max() * 1.1
    y_max = min(df["pnt_m_p50"].max() * 1.1, 100)
    ax.set_xlim(0, x_max)
    ax.set_ylim(0, y_max)

    # Add utopia point after axis limits are set
    utopia_x = x_max * 0.02
    utopia_y = y_max * 0.02
    ax.scatter(
        [utopia_x],
        [utopia_y],
        marker="*",
        s=300,
        c="gold",
        edgecolors="black",
        linewidths=1,
        zorder=10,
    )
    ax.annotate(
        "Utopia Point",
        xy=(utopia_x, utopia_y),
        xytext=(10, 10),
        textcoords="offset points",
        fontsize=10,
        fontweight="bold",
        ha="left",
    )

    plt.tight_layout()
    plt.savefig(output_path, dpi=150, bbox_inches="tight")
    plt.close()
    print(f"Saved: {output_path}")


def plot_full_tradespace_html(df: pd.DataFrame, output_path: Path, utopia: tuple):
    """
    Interactive Plotly plot of full tradespace colored by archetype.
    """
    fig = go.Figure()

    # Get unique configs and assign colors
    configs = df["config_name"].unique()
    colors = [
        "#1f77b4",
        "#ff7f0e",
        "#2ca02c",
        "#d62728",
        "#9467bd",
        "#8c564b",
        "#e377c2",
        "#7f7f7f",
        "#bcbd22",
        "#17becf",
    ]

    for i, config in enumerate(configs):
        mask = df["config_name"] == config
        config_df = df[mask]
        fig.add_trace(
            go.Scatter(
                x=config_df["launches"],
                y=config_df["pnt_m_p50"],
                mode="markers",
                marker=dict(
                    size=10,
                    color=colors[i % len(colors)],
                    line=dict(width=0.5, color="white"),
                    opacity=0.7,
                ),
                text=config_df["constellation_id"],
                customdata=np.stack(
                    [
                        config_df["config_name"],
                        config_df["n_sats"],
                        config_df["u2u_mbps_p50"],
                        config_df["pnt_m_p50"],
                    ],
                    axis=-1,
                ),
                hovertemplate=(
                    "<b>%{text}</b><br>"
                    "Archetype: %{customdata[0]}<br>"
                    "Satellites: %{customdata[1]}<br>"
                    "Launches: %{x:.2f}<br>"
                    "σ₂ᴅ: %{customdata[3]:.1f} m<br>"
                    "U2U Throughput: %{customdata[2]:.1f} Mbps"
                    "<extra></extra>"
                ),
                name=config,
            )
        )

    # Add Pareto frontier line
    pareto_df = compute_pareto_frontier(df, "launches", "pnt_m_p50")
    pareto_sorted = pareto_df.sort_values("launches")
    fig.add_trace(
        go.Scatter(
            x=pareto_sorted["launches"],
            y=pareto_sorted["pnt_m_p50"],
            mode="lines",
            line=dict(color="black", width=1.5, dash="dash"),
            hoverinfo="skip",
            name="Pareto Frontier",
        )
    )

    # Add utopia point
    fig.add_trace(
        go.Scatter(
            x=[df["launches"].max() * 0.02],
            y=[min(df["pnt_m_p50"].max() * 1.1, 100) * 0.02],
            mode="markers+text",
            marker=dict(
                size=20, symbol="star", color="gold", line=dict(width=1, color="black")
            ),
            text=["Utopia Point"],
            textposition="top right",
            textfont=dict(size=12, color="black"),
            hoverinfo="skip",
            name="Utopia Point",
        )
    )

    fig.update_layout(
        title="PNT Performance vs Cost",
        xaxis_title="Launches",
        yaxis_title="Horizontal Position Accuracy, σ₂ᴅ (m)",
        hovermode="closest",
        template="plotly_white",
        width=900,
        height=700,
        legend=dict(yanchor="top", y=0.99, xanchor="right", x=0.99),
    )

    fig.update_xaxes(range=[0, df["launches"].max() * 1.1])
    fig.update_yaxes(range=[0, min(df["pnt_m_p50"].max() * 1.1, 100)])

    fig.write_html(output_path)
    print(f"Saved: {output_path}")


def plot_pareto_only_png(pareto_df: pd.DataFrame, output_path: Path, utopia: tuple):
    """
    Plot Pareto-optimal points only, colored by launches.
    """
    fig, ax = plt.subplots(figsize=(10, 8))

    scatter = ax.scatter(
        pareto_df["launches"],
        pareto_df["pnt_m_p50"],
        c=pareto_df["launches"],
        cmap="viridis",
        s=100,
        edgecolors="white",
        linewidths=0.5,
    )

    # Add colorbar
    cbar = plt.colorbar(scatter, ax=ax)
    cbar.set_label("Launches", fontsize=11)

    # Connect Pareto points with line
    pareto_sorted = pareto_df.sort_values("launches")
    ax.plot(
        pareto_sorted["launches"],
        pareto_sorted["pnt_m_p50"],
        "k--",
        linewidth=1,
        alpha=0.5,
    )

    ax.set_xlabel("Launches", fontsize=12)
    ax.set_ylabel(r"Horizontal Position Accuracy, $\sigma_{2D}$ (m)", fontsize=12)
    ax.set_title("Pareto Frontier: PNT Performance vs Cost", fontsize=14)
    ax.grid(True, alpha=0.3)

    # Set axis limits
    x_max = pareto_df["launches"].max() * 1.1
    y_max = pareto_df["pnt_m_p50"].max() * 1.2
    ax.set_xlim(0, x_max)
    ax.set_ylim(0, y_max)

    # Plot utopia point after limits are set
    utopia_x = x_max * 0.02
    utopia_y = y_max * 0.02
    ax.scatter(
        [utopia_x],
        [utopia_y],
        marker="*",
        s=300,
        c="gold",
        edgecolors="black",
        linewidths=1,
        zorder=10,
    )
    ax.annotate(
        "Utopia Point",
        xy=(utopia_x, utopia_y),
        xytext=(10, 10),
        textcoords="offset points",
        fontsize=10,
        fontweight="bold",
        ha="left",
    )

    plt.tight_layout()
    plt.savefig(output_path, dpi=150, bbox_inches="tight")
    plt.close()
    print(f"Saved: {output_path}")


def plot_pareto_only_html(pareto_df: pd.DataFrame, output_path: Path, utopia: tuple):
    """
    Interactive Plotly plot of Pareto-optimal points with hover info.
    """
    fig = go.Figure()

    # Add Pareto points
    fig.add_trace(
        go.Scatter(
            x=pareto_df["launches"],
            y=pareto_df["pnt_m_p50"],
            mode="markers",
            marker=dict(
                size=12,
                color=pareto_df["launches"],
                colorscale="Viridis",
                colorbar=dict(title="Launches"),
                line=dict(width=1, color="white"),
            ),
            text=pareto_df["constellation_id"],
            customdata=np.stack(
                [
                    pareto_df["config_name"],
                    pareto_df["n_sats"],
                    pareto_df["u2u_mbps_p50"],
                    pareto_df["pnt_m_p50"],
                ],
                axis=-1,
            ),
            hovertemplate=(
                "<b>%{text}</b><br>"
                "Archetype: %{customdata[0]}<br>"
                "Satellites: %{customdata[1]}<br>"
                "Launches: %{x:.2f}<br>"
                "σ₂ᴅ: %{customdata[3]:.1f} m<br>"
                "U2U Throughput: %{customdata[2]:.1f} Mbps"
                "<extra></extra>"
            ),
            name="Pareto Points",
        )
    )

    # Add Pareto frontier line
    pareto_sorted = pareto_df.sort_values("launches")
    fig.add_trace(
        go.Scatter(
            x=pareto_sorted["launches"],
            y=pareto_sorted["pnt_m_p50"],
            mode="lines",
            line=dict(color="black", width=1, dash="dash"),
            hoverinfo="skip",
            name="Pareto Frontier",
        )
    )

    # Add utopia point
    x_max = pareto_df["launches"].max() * 1.1
    y_max = pareto_df["pnt_m_p50"].max() * 1.2
    utopia_x = x_max * 0.02
    utopia_y = y_max * 0.02
    fig.add_trace(
        go.Scatter(
            x=[utopia_x],
            y=[utopia_y],
            mode="markers+text",
            marker=dict(
                size=20, symbol="star", color="gold", line=dict(width=1, color="black")
            ),
            text=["Utopia Point"],
            textposition="top right",
            textfont=dict(size=12, color="black"),
            hoverinfo="skip",
            name="Utopia Point",
        )
    )

    fig.update_layout(
        title="Pareto Frontier: PNT Performance vs Cost",
        xaxis_title="Launches",
        yaxis_title="Horizontal Position Accuracy, σ₂ᴅ (m)",
        hovermode="closest",
        template="plotly_white",
        width=900,
        height=700,
    )

    fig.update_xaxes(range=[0, x_max])
    fig.update_yaxes(range=[0, y_max])

    fig.write_html(output_path)
    print(f"Saved: {output_path}")


def main():
    parser = argparse.ArgumentParser(
        description="Generate tradespace plots from constellation CSV."
    )
    parser.add_argument(
        "csv_file", type=str, help="Path to CSV file with constellation results"
    )
    args = parser.parse_args()

    csv_path = Path(args.csv_file)
    if not csv_path.exists():
        print(f"Error: File not found: {csv_path}")
        sys.exit(1)

    # Load data
    df = pd.read_csv(csv_path)

    # Filter out invalid PNT (1000000 = no solution)
    df = df[df["pnt_m_p50"] < 100000].copy()

    if df.empty:
        print("Error: No valid data after filtering")
        sys.exit(1)

    # Base filename from CSV
    base_name = csv_path.stem

    # Setup output directory using CSV name
    output_dir = Path("plot") / base_name
    output_dir.mkdir(parents=True, exist_ok=True)

    # Fixed utopia point
    utopia = (0.0, 0.0)

    # Compute Pareto frontier
    pareto_df = compute_pareto_frontier(df, "launches", "pnt_m_p50")
    print(f"Total points: {len(df)}, Pareto-optimal: {len(pareto_df)}")

    # Generate plots
    plot_full_tradespace(df, output_dir / f"{base_name}_tradespace.png", utopia)
    plot_full_tradespace_html(df, output_dir / f"{base_name}_tradespace.html", utopia)
    plot_pareto_only_png(pareto_df, output_dir / f"{base_name}_pareto.png", utopia)
    plot_pareto_only_html(pareto_df, output_dir / f"{base_name}_pareto.html", utopia)

    # Save Pareto-optimal architectures to CSV
    pareto_csv_path = output_dir / f"{base_name}_pareto.csv"
    pareto_df.sort_values("launches").to_csv(pareto_csv_path, index=False)
    print(f"Saved: {pareto_csv_path}")

    print("\nDone!")


if __name__ == "__main__":
    main()
