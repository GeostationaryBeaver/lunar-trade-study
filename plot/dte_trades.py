#!/usr/bin/env python3
"""
dte_trades.py

Generate DTE tradespace plots from results CSV.
Plots DTE % > threshold vs % Falcon Heavy capacity.
Color coded by orbit type, with gradient for number of DTE-equipped satellites.

Usage:
    python dte_trades.py <results.csv>
"""

import argparse
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.graph_objects as go


# Orbit type markers
ORBIT_TYPE_MARKERS = {
    "Areostationary": "circle",
    "Areosynchronous": "diamond",
    "Walker": "square",
    "Mixed": "cross",
}

ORBIT_TYPE_ORDER = ["Areostationary", "Areosynchronous", "Walker", "Mixed"]


def parse_shell_altitude(shell_str: str) -> float:
    """Extract altitude in km from a shell string."""
    match = re.search(r"S\d+\((\d+)km", shell_str)
    if match:
        return float(match.group(1))
    return float("inf")


def parse_shell_inclination(shell_str: str) -> float:
    """Extract inclination in degrees from a shell string."""
    match = re.search(r"_(\d+(?:\.\d+)?)deg_", shell_str)
    if match:
        return float(match.group(1))
    return 0.0


def parse_shell_dte(shell_str: str) -> str:
    """
    Extract DTE type from a shell string.
    Format: ...F0C60_PROX_ISL_DTE) where DTE is the third field.
    Returns: "OPTICAL_100", "KA", "NONE", etc.
    """
    match = re.search(
        r"F\d+(?:C\d+)?_([A-Z]+)_([A-Z]+)_([A-Z0-9_]+)\)", shell_str.upper()
    )
    if match:
        return match.group(3)
    return "NONE"


def parse_shell_sat_count(shell_str: str) -> int:
    """Extract number of satellites from walker config (PxS)."""
    match = re.search(r"_(\d+)x(\d+)F", shell_str)
    if match:
        planes = int(match.group(1))
        sats_per_plane = int(match.group(2))
        return planes * sats_per_plane
    return 0


def classify_orbit_type(constellation_id: str) -> str:
    """
    Classify constellation by orbit type.
    - Areostationary: All shells at ~17031 km with 0 deg inclination
    - Areosynchronous: All shells at ~17031 km with non-zero inclination
    - Walker: All shells at lower altitudes (not areosynchronous)
    - Mixed: Combination of areosync and walker shells
    """
    shells = re.findall(r"S\d+\([^)]+\)", constellation_id)
    if not shells:
        return "Unknown"

    has_areosync = False
    has_walker = False
    has_areostat = False

    for shell in shells:
        alt = parse_shell_altitude(shell)
        inc = parse_shell_inclination(shell)

        # Areosynchronous altitude is ~17031 km
        if 17000 <= alt <= 17100:
            if inc < 1.0:
                has_areostat = True
            else:
                has_areosync = True
        else:
            has_walker = True

    if has_walker and (has_areosync or has_areostat):
        return "Mixed"
    elif has_areostat and not has_areosync:
        return "Areostationary"
    elif has_areosync or has_areostat:
        return "Areosynchronous"
    else:
        return "Walker"


def count_dte_satellites(constellation_id: str) -> int:
    """Count the number of satellites with DTE links (not NONE)."""
    shells = re.findall(r"S\d+\([^)]+\)", constellation_id)
    total_dte_sats = 0

    for shell in shells:
        dte_type = parse_shell_dte(shell)
        if dte_type != "NONE":
            sat_count = parse_shell_sat_count(shell)
            total_dte_sats += sat_count

    return total_dte_sats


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


def plot_dte_tradespace(
    df: pd.DataFrame,
    pareto_df: pd.DataFrame,
    output_path: Path,
):
    """Generate interactive HTML DTE tradespace plot."""
    fig = go.Figure()

    pareto_ids = set(pareto_df["constellation_id"])

    # Cap DTE sats at 6 for color scale (6+ all same color)
    df = df.copy()
    df["n_dte_sats_capped"] = df["n_dte_sats"].clip(upper=6)
    pareto_df = pareto_df.copy()
    pareto_df["n_dte_sats_capped"] = pareto_df["n_dte_sats"].clip(upper=6)

    # Plot non-pareto points (faded)
    non_pareto = df[~df["constellation_id"].isin(pareto_ids)]
    if len(non_pareto) > 0:
        display_ids = non_pareto["constellation_id"].apply(
            lambda x: str(x).replace(")_S", ")<br>S")
        )

        fig.add_trace(
            go.Scatter(
                x=non_pareto["launches_pct"],
                y=non_pareto["dte_pct_threshold"],
                mode="markers",
                marker=dict(
                    size=8,
                    color=non_pareto["n_dte_sats_capped"],
                    colorscale="Viridis",
                    cmin=1,
                    cmax=6,
                    opacity=0.25,
                ),
                text=display_ids,
                customdata=np.stack(
                    [
                        non_pareto["orbit_type"],
                        non_pareto["n_dte_sats"],
                        non_pareto["n_sats"],
                        non_pareto["dte_pct_threshold"],
                        non_pareto["dte_mbps_p50"],
                    ],
                    axis=-1,
                ),
                hovertemplate=(
                    "<b>%{text}</b><br>"
                    "Orbit Type: %{customdata[0]}<br>"
                    "DTE Sats: %{customdata[1]}<br>"
                    "Total Sats: %{customdata[2]}<br>"
                    "FH Capacity: %{x:.1f}%<br>"
                    "DTE > Threshold: %{customdata[3]:.1f}%<br>"
                    "DTE p50: %{customdata[4]:.1f} Mbps"
                    "<extra></extra>"
                ),
                showlegend=False,
            )
        )

    # Plot Pareto points (solid)
    display_ids = pareto_df["constellation_id"].apply(
        lambda x: str(x).replace(")_S", ")<br>S")
    )

    fig.add_trace(
        go.Scatter(
            x=pareto_df["launches_pct"],
            y=pareto_df["dte_pct_threshold"],
            mode="markers",
            marker=dict(
                size=12,
                color=pareto_df["n_dte_sats_capped"],
                colorscale="Viridis",
                cmin=1,
                cmax=6,
                line=dict(width=1, color="white"),
                colorbar=dict(
                    title="DTE Sats",
                    x=1.02,
                    tickvals=[1, 2, 3, 4, 5, 6],
                    ticktext=["1", "2", "3", "4", "5", "6+"],
                ),
            ),
            text=display_ids,
            customdata=np.stack(
                [
                    pareto_df["orbit_type"],
                    pareto_df["n_dte_sats"],
                    pareto_df["n_sats"],
                    pareto_df["dte_pct_threshold"],
                    pareto_df["dte_mbps_p50"],
                ],
                axis=-1,
            ),
            hovertemplate=(
                "<b>%{text}</b><br>"
                "Orbit Type: %{customdata[0]}<br>"
                "DTE Sats: %{customdata[1]}<br>"
                "Total Sats: %{customdata[2]}<br>"
                "FH Capacity: %{x:.1f}%<br>"
                "DTE > Threshold: %{customdata[3]:.1f}%<br>"
                "DTE p50: %{customdata[4]:.1f} Mbps"
                "<extra></extra>"
            ),
            name="Pareto",
            showlegend=False,
        )
    )

    # Connect Pareto points
    pareto_sorted = pareto_df.sort_values("launches_pct")
    fig.add_trace(
        go.Scatter(
            x=pareto_sorted["launches_pct"],
            y=pareto_sorted["dte_pct_threshold"],
            mode="lines",
            line=dict(color="black", width=1.5, dash="dot"),
            hoverinfo="skip",
            showlegend=False,
        )
    )

    fig.update_layout(
        title="DTE Performance vs Launch Cost",
        xaxis_title="% of Falcon Heavy Capacity",
        yaxis_title="% of Samples Meeting DTE Threshold",
        hovermode="closest",
        template="plotly_white",
        width=1000,
        height=700,
    )

    fig.write_html(output_path)
    print(f"Saved: {output_path}")


def print_stats(df: pd.DataFrame, pareto_df: pd.DataFrame):
    """Print summary statistics."""
    print(f"\n{'=' * 60}")
    print("DTE Performance Summary")
    print(f"{'=' * 60}")
    print(f"Total configs: {len(df)}")
    print(f"Pareto-optimal: {len(pareto_df)}")

    print("\nBy orbit type:")
    for orbit_type in ORBIT_TYPE_ORDER:
        subset = df[df["orbit_type"] == orbit_type]
        if len(subset) == 0:
            continue
        pareto_subset = pareto_df[pareto_df["orbit_type"] == orbit_type]
        print(f"\n  {orbit_type} (n={len(subset)}, pareto={len(pareto_subset)}):")
        print(
            f"    DTE threshold %: min={subset['dte_pct_threshold'].min():.1f}, "
            f"median={subset['dte_pct_threshold'].median():.1f}, "
            f"max={subset['dte_pct_threshold'].max():.1f}"
        )
        print(
            f"    DTE sats: min={subset['n_dte_sats'].min()}, "
            f"median={subset['n_dte_sats'].median():.0f}, "
            f"max={subset['n_dte_sats'].max()}"
        )


def main():
    parser = argparse.ArgumentParser(
        description="Generate DTE tradespace plots from constellation CSV.",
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
        "dte_pct_threshold",
        "constellation_id",
        "config_name",
    ]
    missing = [c for c in required if c not in df.columns]
    if missing:
        print(f"Error: Missing columns: {missing}")
        sys.exit(1)

    # Add computed columns
    df["launches_pct"] = df["launches"] * 100
    df["orbit_type"] = df["constellation_id"].apply(classify_orbit_type)
    df["n_dte_sats"] = df["constellation_id"].apply(count_dte_satellites)

    # Create output directory
    base_name = csv_path.stem
    output_dir = Path("plot") / base_name
    output_dir.mkdir(parents=True, exist_ok=True)

    # Compute Pareto frontier (minimize launches, maximize DTE %)
    pareto_df = compute_pareto_frontier(df, "launches", "dte_pct_threshold")

    print_stats(df, pareto_df)

    print("\nOrbit type distribution in full data:")
    print(df["orbit_type"].value_counts().to_string())
    print("\nOrbit type distribution on Pareto frontier:")
    print(pareto_df["orbit_type"].value_counts().to_string())

    # Generate plot
    plot_dte_tradespace(
        df,
        pareto_df,
        output_path=output_dir / f"{base_name}_dte.html",
    )

    # Save Pareto CSV
    pareto_csv_path = output_dir / f"{base_name}_dte_pareto.csv"
    pareto_df.sort_values("launches_pct").to_csv(pareto_csv_path, index=False)
    print(f"Saved: {pareto_csv_path}")

    print("\nDone!")


if __name__ == "__main__":
    main()
