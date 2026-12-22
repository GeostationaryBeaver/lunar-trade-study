"""
pnt_trades.py

Generate tradespace plots for constellation analysis:
1. Full tradespace with Pareto frontier, colored by archetype
2. Pareto-only points colored by archetype (PNG + interactive HTML)

Uses p95 (95th percentile) as the figure of merit for PNT error -
this represents worst-case performance which is appropriate for
safety-critical positioning applications.

Usage:
    python pnt_trades.py <csv_file>
    python pnt_trades.py results/merged_results2_classified.csv
"""

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
import plotly.graph_objects as go


# Define consistent archetype colors and order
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
    Plot full tradespace with all points, Pareto frontier, colored by archetype.
    """
    fig, ax = plt.subplots(figsize=(12, 8))

    # Plot points by archetype in consistent order
    for archetype in ARCHETYPE_ORDER:
        mask = df["archetype"] == archetype
        if mask.sum() == 0:
            continue
        ax.scatter(
            df.loc[mask, "n_sats"],
            df.loc[mask, "pnt_m_p95"],
            c=ARCHETYPE_COLORS[archetype],
            label=archetype,
            alpha=0.6,
            s=60,
            edgecolors="white",
            linewidths=0.3,
        )

    # Compute and plot Pareto frontier
    pareto_df = compute_pareto_frontier(df, "n_sats", "pnt_m_p95")
    pareto_sorted = pareto_df.sort_values("n_sats")

    ax.plot(
        pareto_sorted["n_sats"],
        pareto_sorted["pnt_m_p95"],
        "k-",
        linewidth=2,
        alpha=0.8,
        label="Pareto Frontier",
        zorder=5,
    )

    ax.set_xlabel("Number of Spacecraft", fontsize=12)
    ax.set_ylabel(r"Horizontal Position Error (p95), $\sigma_{2D}$ (m)", fontsize=12)
    ax.set_title("PNT Performance Tradespace by Archetype", fontsize=14)
    ax.legend(loc="upper right", fontsize=10)
    ax.grid(True, alpha=0.3)

    # Set axis limits with padding
    x_max = df["n_sats"].max() + 2
    y_max = min(df["pnt_m_p95"].max() * 1.1, 100)
    ax.set_xlim(0, x_max)
    ax.set_ylim(0, y_max)

    # Add utopia point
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
        "Utopia",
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

    # Plot points by archetype in consistent order
    for archetype in ARCHETYPE_ORDER:
        mask = df["archetype"] == archetype
        if mask.sum() == 0:
            continue
        arch_df = df[mask]

        # Format constellation IDs with line breaks between shells
        display_ids = arch_df["constellation_id"].apply(
            lambda x: str(x).replace(")_S", ")<br>S")
        )

        fig.add_trace(
            go.Scatter(
                x=arch_df["n_sats"],
                y=arch_df["pnt_m_p95"],
                mode="markers",
                marker=dict(
                    size=8,
                    color=ARCHETYPE_COLORS[archetype],
                    line=dict(width=0.3, color="white"),
                    opacity=0.6,
                ),
                text=display_ids,
                customdata=np.stack(
                    [
                        arch_df["archetype"],
                        arch_df["n_sats"],
                        arch_df["sync_sats"],
                        arch_df["walker_sats"],
                        arch_df["pnt_m_p50"],
                        arch_df["pnt_m_p95"],
                        arch_df["launches"],
                    ],
                    axis=-1,
                ),
                hovertemplate=(
                    "<b>%{text}</b><br>"
                    "Archetype: %{customdata[0]}<br>"
                    "Total Sats: %{customdata[1]} (Sync: %{customdata[2]}, Walker: %{customdata[3]})<br>"
                    "Launches: %{customdata[6]:.2f}<br>"
                    "σ₂ᴅ p50: %{customdata[4]:.1f} m<br>"
                    "σ₂ᴅ p95: %{customdata[5]:.1f} m"
                    "<extra></extra>"
                ),
                name=archetype,
            )
        )

    # Add Pareto frontier line
    pareto_df = compute_pareto_frontier(df, "n_sats", "pnt_m_p95")
    pareto_sorted = pareto_df.sort_values("n_sats")
    fig.add_trace(
        go.Scatter(
            x=pareto_sorted["n_sats"],
            y=pareto_sorted["pnt_m_p95"],
            mode="lines",
            line=dict(color="black", width=2),
            hoverinfo="skip",
            name="Pareto Frontier",
        )
    )

    # Add utopia point
    x_max = df["n_sats"].max() + 2
    y_max = min(df["pnt_m_p95"].max() * 1.1, 100)
    fig.add_trace(
        go.Scatter(
            x=[x_max * 0.02],
            y=[y_max * 0.02],
            mode="markers+text",
            marker=dict(
                size=20, symbol="star", color="gold", line=dict(width=1, color="black")
            ),
            text=["Utopia"],
            textposition="top right",
            textfont=dict(size=12, color="black"),
            hoverinfo="skip",
            name="Utopia Point",
        )
    )

    fig.update_layout(
        title="PNT Performance Tradespace by Archetype",
        xaxis_title="Number of Spacecraft",
        yaxis_title="Horizontal Position Error (p95), σ₂ᴅ (m)",
        hovermode="closest",
        template="plotly_white",
        width=1000,
        height=700,
        legend=dict(yanchor="top", y=0.99, xanchor="right", x=0.99),
    )

    fig.update_xaxes(range=[0, x_max])
    fig.update_yaxes(range=[0, y_max])

    fig.write_html(output_path)
    print(f"Saved: {output_path}")


def plot_pareto_only_png(pareto_df: pd.DataFrame, output_path: Path, utopia: tuple):
    """
    Plot Pareto-optimal points only, colored by archetype.
    """
    fig, ax = plt.subplots(figsize=(12, 8))

    # Plot points by archetype in consistent order
    for archetype in ARCHETYPE_ORDER:
        mask = pareto_df["archetype"] == archetype
        if mask.sum() == 0:
            continue
        ax.scatter(
            pareto_df.loc[mask, "n_sats"],
            pareto_df.loc[mask, "pnt_m_p95"],
            c=ARCHETYPE_COLORS[archetype],
            label=archetype,
            s=120,
            edgecolors="black",
            linewidths=0.5,
            zorder=3,
        )

    # Connect Pareto points with line
    pareto_sorted = pareto_df.sort_values("n_sats")
    ax.plot(
        pareto_sorted["n_sats"],
        pareto_sorted["pnt_m_p95"],
        "k-",
        linewidth=1.5,
        alpha=0.7,
        zorder=2,
    )

    ax.set_xlabel("Number of Spacecraft", fontsize=12)
    ax.set_ylabel(r"Horizontal Position Error (p95), $\sigma_{2D}$ (m)", fontsize=12)
    ax.set_title("Pareto Frontier: PNT Performance by Archetype", fontsize=14)
    ax.legend(loc="upper right", fontsize=10)
    ax.grid(True, alpha=0.3)

    # Set axis limits
    x_max = pareto_df["n_sats"].max() + 2
    y_max = pareto_df["pnt_m_p95"].max() * 1.15
    ax.set_xlim(0, x_max)
    ax.set_ylim(0, y_max)

    # Add utopia point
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
        "Utopia",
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
    Interactive Plotly plot of Pareto-optimal points colored by archetype.
    """
    fig = go.Figure()

    # Plot points by archetype in consistent order
    for archetype in ARCHETYPE_ORDER:
        mask = pareto_df["archetype"] == archetype
        if mask.sum() == 0:
            continue
        arch_df = pareto_df[mask]

        # Format constellation IDs with line breaks between shells
        display_ids = arch_df["constellation_id"].apply(
            lambda x: str(x).replace(")_S", ")<br>S")
        )

        fig.add_trace(
            go.Scatter(
                x=arch_df["n_sats"],
                y=arch_df["pnt_m_p95"],
                mode="markers",
                marker=dict(
                    size=14,
                    color=ARCHETYPE_COLORS[archetype],
                    line=dict(width=1, color="black"),
                ),
                text=display_ids,
                customdata=np.stack(
                    [
                        arch_df["archetype"],
                        arch_df["n_sats"],
                        arch_df["sync_sats"],
                        arch_df["walker_sats"],
                        arch_df["pnt_m_p50"],
                        arch_df["pnt_m_p95"],
                        arch_df["launches"],
                    ],
                    axis=-1,
                ),
                hovertemplate=(
                    "<b>%{text}</b><br>"
                    "Archetype: %{customdata[0]}<br>"
                    "Total Sats: %{customdata[1]} (Sync: %{customdata[2]}, Walker: %{customdata[3]})<br>"
                    "Launches: %{customdata[6]:.2f}<br>"
                    "σ₂ᴅ p50: %{customdata[4]:.1f} m<br>"
                    "σ₂ᴅ p95: %{customdata[5]:.1f} m"
                    "<extra></extra>"
                ),
                name=archetype,
            )
        )

    # Add Pareto frontier line
    pareto_sorted = pareto_df.sort_values("n_sats")
    fig.add_trace(
        go.Scatter(
            x=pareto_sorted["n_sats"],
            y=pareto_sorted["pnt_m_p95"],
            mode="lines",
            line=dict(color="black", width=1.5),
            hoverinfo="skip",
            name="Pareto Frontier",
        )
    )

    # Add utopia point
    x_max = pareto_df["n_sats"].max() + 2
    y_max = pareto_df["pnt_m_p95"].max() * 1.15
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
            text=["Utopia"],
            textposition="top right",
            textfont=dict(size=12, color="black"),
            hoverinfo="skip",
            name="Utopia Point",
        )
    )

    fig.update_layout(
        title="Pareto Frontier: PNT Performance by Archetype",
        xaxis_title="Number of Spacecraft",
        yaxis_title="Horizontal Position Error (p95), σ₂ᴅ (m)",
        hovermode="closest",
        template="plotly_white",
        width=1000,
        height=700,
        legend=dict(yanchor="top", y=0.99, xanchor="right", x=0.99),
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
        "csv_file",
        type=str,
        help="Path to CSV file with constellation results (must have 'archetype' column)",
    )
    args = parser.parse_args()

    csv_path = Path(args.csv_file)
    if not csv_path.exists():
        print(f"Error: File not found: {csv_path}")
        sys.exit(1)

    # Load data
    df = pd.read_csv(csv_path)

    # Check for required columns
    required_cols = ["archetype", "sync_sats", "walker_sats", "n_sats", "pnt_m_p95"]
    missing = [c for c in required_cols if c not in df.columns]
    if missing:
        print(f"Error: Missing required columns: {missing}")
        print("Run classify_archetypes.py first to add archetype columns.")
        sys.exit(1)

    # Filter out invalid PNT (1000000 = no solution)
    df = df[df["pnt_m_p95"] < 100000].copy()

    if df.empty:
        print("Error: No valid data after filtering")
        sys.exit(1)

    # Base filename from CSV
    base_name = csv_path.stem

    # Setup output directory
    output_dir = Path("plot") / base_name
    output_dir.mkdir(parents=True, exist_ok=True)

    # Fixed utopia point
    utopia = (0.0, 0.0)

    # Compute Pareto frontier
    pareto_df = compute_pareto_frontier(df, "n_sats", "pnt_m_p95")
    print(f"Total points: {len(df)}, Pareto-optimal: {len(pareto_df)}")
    print(f"\nArchetype distribution in full data:")
    print(df["archetype"].value_counts().to_string())
    print(f"\nArchetype distribution on Pareto frontier:")
    print(pareto_df["archetype"].value_counts().to_string())

    # Generate plots
    plot_full_tradespace(df, output_dir / f"{base_name}_tradespace.png", utopia)
    plot_full_tradespace_html(df, output_dir / f"{base_name}_tradespace.html", utopia)
    plot_pareto_only_png(pareto_df, output_dir / f"{base_name}_pareto.png", utopia)
    plot_pareto_only_html(pareto_df, output_dir / f"{base_name}_pareto.html", utopia)

    # Save Pareto-optimal architectures to CSV
    pareto_csv_path = output_dir / f"{base_name}_pareto.csv"
    pareto_df.sort_values("n_sats").to_csv(pareto_csv_path, index=False)
    print(f"Saved: {pareto_csv_path}")

    print("\nDone!")


if __name__ == "__main__":
    main()
