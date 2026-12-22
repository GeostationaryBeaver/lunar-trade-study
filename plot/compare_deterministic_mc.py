#!/usr/bin/env python3
"""
compare_deterministic_mc.py

Compare deterministic and Monte Carlo results to understand
how dust and failures affect architecture rankings.

Usage:
    python compare_deterministic_mc.py <deterministic.csv> <mc.csv>
"""

import argparse
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots


PROXIMITY_LINK_COLORS = {
    "RF": "#8b5cf6",  # purple
    "Optical": "#ec4899",  # pink
    "Hybrid": "#16a34a",  # green
}

PROXIMITY_LINK_ORDER = ["RF", "Optical", "Hybrid"]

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


def parse_shell_sats(constellation_id: str) -> tuple:
    """Parse constellation_id and return (sync_sats, walker_sats)."""
    shell_pattern = r"S\d+\((\d+)km_[^)]*?_(\d+)x(\d+)F"
    sync_sats = 0
    walker_sats = 0

    for match in re.finditer(shell_pattern, constellation_id):
        altitude_km = int(match.group(1))
        planes = int(match.group(2))
        sats_per_plane = int(match.group(3))
        total_sats = planes * sats_per_plane

        if 17000 <= altitude_km <= 17100:
            sync_sats += total_sats
        else:
            walker_sats += total_sats

    return sync_sats, walker_sats


def classify_archetype(constellation_id: str) -> str:
    """Classify archetype based on sync and walker sat counts."""
    sync_sats, walker_sats = parse_shell_sats(constellation_id)

    if walker_sats == 0:
        return "Sync Only"
    elif sync_sats == 0:
        return "Pure Walker"
    elif sync_sats <= 2:
        return "Minimal Sync + Walker"
    elif sync_sats <= 6:
        if walker_sats <= 6:
            return "Sync + Small Walker"
        else:
            return "Sync + Large Walker"
    else:
        return "Large Sync + Walker"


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


def parse_shell_altitude(shell_str: str) -> float:
    match = re.search(r"S\d+\((\d+)km", shell_str)
    if match:
        return float(match.group(1))
    return float("inf")


def classify_proximity_link_by_lowest_shell(constellation_id: str) -> str:
    """
    Classify constellation by proximity link type.
    Returns:
      - "Optical" if all shells have optical proximity
      - "Hybrid" if lowest altitude shell is optical but other shells have RF
      - "RF" if lowest altitude shell has RF (Ka-band or X-band) proximity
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

    # If lowest is RF, it's an RF architecture
    if lowest_prox in ("Ka-band", "X-band"):
        return "RF"

    # Lowest is optical - check if any other shell has RF
    other_prox = [prox for alt, prox in shell_data[1:]]
    has_rf = any(p in ("Ka-band", "X-band") for p in other_prox)

    if has_rf:
        return "Hybrid"
    else:
        return "Optical"


def compute_pareto_frontier(
    df: pd.DataFrame, x_col: str, y_col: str, minimize_y: bool = False
) -> pd.DataFrame:
    """Find Pareto-optimal points."""
    pareto_mask = np.ones(len(df), dtype=bool)

    for i, (x_i, y_i) in enumerate(zip(df[x_col], df[y_col])):
        for j, (x_j, y_j) in enumerate(zip(df[x_col], df[y_col])):
            if i != j:
                if minimize_y:
                    if x_j <= x_i and y_j <= y_i and (x_j < x_i or y_j < y_i):
                        pareto_mask[i] = False
                        break
                else:
                    if x_j <= x_i and y_j >= y_i and (x_j < x_i or y_j > y_i):
                        pareto_mask[i] = False
                        break

    return df[pareto_mask].copy()


def load_and_prepare(csv_path: Path, is_mc: bool = False) -> pd.DataFrame:
    """Load CSV and add computed columns."""
    df = pd.read_csv(csv_path)

    # Filter invalid PNT
    df = df[df["pnt_m_p95"] < 100000].copy()

    # Add computed columns
    df["launches_pct"] = df["launches"] * 100
    df["proximity_link"] = df["constellation_id"].apply(
        classify_proximity_link_by_lowest_shell
    )
    # Use archetype from CSV if available, otherwise compute it
    if "archetype" not in df.columns:
        df["archetype"] = df["constellation_id"].apply(classify_archetype)

    # Use p5 for comms, p50 for pnt
    df["avg_mbps"] = (df["u2u_mbps_p5"] + df["u2d_mbps_p5"]) / 2
    df["pnt_m"] = df["pnt_m_p50"]

    return df


def compare_pareto_sets(
    det_df: pd.DataFrame, mc_df: pd.DataFrame, metric: str, minimize: bool = False
):
    """Compare Pareto frontiers between deterministic and MC."""
    det_pareto = compute_pareto_frontier(
        det_df, "launches_pct", metric, minimize_y=minimize
    )
    mc_pareto = compute_pareto_frontier(
        mc_df, "launches_pct", metric, minimize_y=minimize
    )

    det_ids = set(det_pareto["constellation_id"])
    mc_ids = set(mc_pareto["constellation_id"])

    both = det_ids & mc_ids
    det_only = det_ids - mc_ids
    mc_only = mc_ids - det_ids

    return {
        "det_pareto": det_pareto,
        "mc_pareto": mc_pareto,
        "both": both,
        "det_only": det_only,
        "mc_only": mc_only,
    }


def plot_pareto_comparison(
    det_df: pd.DataFrame,
    mc_df: pd.DataFrame,
    metric: str,
    metric_label: str,
    minimize: bool,
    output_path: Path,
):
    """Plot both Pareto frontiers overlaid."""
    fig = go.Figure()

    det_pareto = compute_pareto_frontier(
        det_df, "launches_pct", metric, minimize_y=minimize
    )
    mc_pareto = compute_pareto_frontier(
        mc_df, "launches_pct", metric, minimize_y=minimize
    )

    # Deterministic Pareto
    det_sorted = det_pareto.sort_values("launches_pct")
    fig.add_trace(
        go.Scatter(
            x=det_sorted["launches_pct"],
            y=det_sorted[metric],
            mode="lines+markers",
            marker=dict(size=10, symbol="circle"),
            line=dict(width=2, dash="solid"),
            name="Deterministic Pareto",
            hovertemplate=(
                "<b>Deterministic</b><br>"
                "%{customdata[0]}<br>"
                "FH: %{x:.1f}%<br>"
                f"{metric_label}: %{{y:.1f}}"
                "<extra></extra>"
            ),
            customdata=np.stack([det_sorted["config_name"]], axis=-1),
        )
    )

    # MC Pareto
    mc_sorted = mc_pareto.sort_values("launches_pct")
    fig.add_trace(
        go.Scatter(
            x=mc_sorted["launches_pct"],
            y=mc_sorted[metric],
            mode="lines+markers",
            marker=dict(size=10, symbol="diamond"),
            line=dict(width=2, dash="dash"),
            name="MC Pareto (P50)",
            hovertemplate=(
                "<b>Monte Carlo</b><br>"
                "%{customdata[0]}<br>"
                "FH: %{x:.1f}%<br>"
                f"{metric_label}: %{{y:.1f}}"
                "<extra></extra>"
            ),
            customdata=np.stack([mc_sorted["config_name"]], axis=-1),
        )
    )

    fig.update_layout(
        title=f"Pareto Frontier Comparison: {metric_label}",
        xaxis_title="% of Falcon Heavy Capacity",
        yaxis_title=metric_label,
        template="plotly_white",
        width=1000,
        height=700,
        legend=dict(yanchor="top", y=0.99, xanchor="right", x=0.99),
    )

    fig.write_html(output_path)
    print(f"Saved: {output_path}")


def plot_movement_by_category(
    det_df: pd.DataFrame, mc_df: pd.DataFrame, output_dir: Path
):
    """Plot how much each architecture moved. Comms by proximity link, PNT by archetype."""
    # Merge on constellation_id
    merged = det_df.merge(
        mc_df[["constellation_id", "avg_mbps", "pnt_m"]],
        on="constellation_id",
        suffixes=("_det", "_mc"),
    )

    merged["comms_delta"] = merged["avg_mbps_mc"] - merged["avg_mbps_det"]
    merged["comms_delta_pct"] = 100 * merged["comms_delta"] / merged["avg_mbps_det"]
    merged["pnt_delta"] = merged["pnt_m_mc"] - merged["pnt_m_det"]
    merged["pnt_delta_pct"] = 100 * merged["pnt_delta"] / merged["pnt_m_det"]

    # Print highest and lowest % change by proximity link
    print("\n" + "=" * 60)
    print("Comms Change by Proximity Link (P5)")
    print("=" * 60)
    for prox_link in PROXIMITY_LINK_ORDER:
        subset = merged[merged["proximity_link"] == prox_link]
        if len(subset) == 0:
            continue

        print(f"\n{prox_link} (n={len(subset)}):")

        # Highest (least negative / most positive)
        idx_max = subset["comms_delta_pct"].idxmax()
        row_max = subset.loc[idx_max]
        print(
            f"  Highest: {row_max['config_name']} ({row_max['comms_delta_pct']:+.1f}%)"
        )

        # Lowest (most negative)
        idx_min = subset["comms_delta_pct"].idxmin()
        row_min = subset.loc[idx_min]
        print(
            f"  Lowest:  {row_min['config_name']} ({row_min['comms_delta_pct']:+.1f}%)"
        )

        # Median
        print(f"  Median:  {subset['comms_delta_pct'].median():+.1f}%")

    # Plot 1: Comms by proximity link
    fig_comms = go.Figure()
    for prox_link in PROXIMITY_LINK_ORDER:
        mask = merged["proximity_link"] == prox_link
        if mask.sum() == 0:
            continue
        subset = merged[mask]

        fig_comms.add_trace(
            go.Box(
                y=subset["comms_delta_pct"],
                name=prox_link,
                marker_color=PROXIMITY_LINK_COLORS[prox_link],
            )
        )

    fig_comms.update_layout(
        title="Local Throughput Change (%) by Proximity Link",
        yaxis_title="% Change",
        template="plotly_white",
        width=800,
        height=600,
        showlegend=False,
    )

    fig_comms.write_html(output_dir / "movement_comms.html")
    print(f"\nSaved: {output_dir / 'movement_comms.html'}")

    # Plot 2: PNT by archetype
    fig_pnt = go.Figure()
    for archetype in ARCHETYPE_ORDER:
        mask = merged["archetype"] == archetype
        if mask.sum() == 0:
            continue
        subset = merged[mask]

        fig_pnt.add_trace(
            go.Box(
                y=subset["pnt_delta_pct"],
                name=archetype,
                marker_color=ARCHETYPE_COLORS[archetype],
            )
        )

    fig_pnt.update_layout(
        title="Position Error Change (%) by Geometry",
        yaxis_title="% Change",
        template="plotly_white",
        width=800,
        height=600,
        showlegend=False,
    )

    fig_pnt.write_html(output_dir / "movement_pnt.html")
    print(f"Saved: {output_dir / 'movement_pnt.html'}")

    return merged


def print_summary(det_df: pd.DataFrame, mc_df: pd.DataFrame, merged: pd.DataFrame):
    """Print summary statistics."""
    print("\n" + "=" * 60)
    print("Deterministic vs Monte Carlo Comparison")
    print("=" * 60)

    print(f"\nDataset sizes:")
    print(f"  Deterministic: {len(det_df)} architectures")
    print(f"  Monte Carlo: {len(mc_df)} architectures")
    print(f"  Matched: {len(merged)} architectures")

    # Comms Pareto comparison
    comms_comp = compare_pareto_sets(det_df, mc_df, "avg_mbps", minimize=False)
    print(f"\nComms Pareto (maximize throughput):")
    print(f"  Deterministic Pareto: {len(comms_comp['det_pareto'])}")
    print(f"  MC Pareto: {len(comms_comp['mc_pareto'])}")
    print(f"  In both: {len(comms_comp['both'])}")
    print(f"  Deterministic only: {len(comms_comp['det_only'])}")
    print(f"  MC only: {len(comms_comp['mc_only'])}")

    if comms_comp["both"]:
        print(
            f"    In both: {sorted([det_df[det_df['constellation_id'] == cid]['config_name'].iloc[0] for cid in comms_comp['both']])}"
        )
    if comms_comp["det_only"]:
        print(
            f"    Lost from Pareto: {sorted([det_df[det_df['constellation_id'] == cid]['config_name'].iloc[0] for cid in comms_comp['det_only']])}"
        )
    if comms_comp["mc_only"]:
        print(
            f"    Added to Pareto: {sorted([mc_df[mc_df['constellation_id'] == cid]['config_name'].iloc[0] for cid in comms_comp['mc_only']])}"
        )

    # PNT Pareto comparison
    pnt_comp = compare_pareto_sets(det_df, mc_df, "pnt_m", minimize=True)
    print(f"\nPNT Pareto (minimize error):")
    print(f"  Deterministic Pareto: {len(pnt_comp['det_pareto'])}")
    print(f"  MC Pareto: {len(pnt_comp['mc_pareto'])}")
    print(f"  In both: {len(pnt_comp['both'])}")
    print(f"  Deterministic only: {len(pnt_comp['det_only'])}")
    print(f"  MC only: {len(pnt_comp['mc_only'])}")

    if pnt_comp["both"]:
        print(
            f"    In both: {sorted([det_df[det_df['constellation_id'] == cid]['config_name'].iloc[0] for cid in pnt_comp['both']])}"
        )
    if pnt_comp["det_only"]:
        print(
            f"    Lost from Pareto: {sorted([det_df[det_df['constellation_id'] == cid]['config_name'].iloc[0] for cid in pnt_comp['det_only']])}"
        )
    if pnt_comp["mc_only"]:
        print(
            f"    Added to Pareto: {sorted([mc_df[mc_df['constellation_id'] == cid]['config_name'].iloc[0] for cid in pnt_comp['mc_only']])}"
        )

    # Movement by proximity link (comms only)
    print(f"\nComms change by proximity link type:")
    for prox_link in PROXIMITY_LINK_ORDER:
        subset = merged[merged["proximity_link"] == prox_link]
        if len(subset) == 0:
            continue
        print(f"\n  {prox_link} (n={len(subset)}):")
        print(
            f"    Comms change: median={subset['comms_delta_pct'].median():.1f}%, "
            f"range=[{subset['comms_delta_pct'].min():.1f}%, {subset['comms_delta_pct'].max():.1f}%]"
        )

    # Movement by archetype (pnt only)
    print(f"\nPNT change by archetype:")
    for archetype in ARCHETYPE_ORDER:
        subset = merged[merged["archetype"] == archetype]
        if len(subset) == 0:
            continue
        print(f"\n  {archetype} (n={len(subset)}):")
        print(
            f"    PNT change:   median={subset['pnt_delta_pct'].median():.1f}%, "
            f"range=[{subset['pnt_delta_pct'].min():.1f}%, {subset['pnt_delta_pct'].max():.1f}%]"
        )


def main():
    parser = argparse.ArgumentParser(
        description="Compare deterministic and Monte Carlo constellation results."
    )
    parser.add_argument(
        "deterministic_csv", type=str, help="Path to deterministic results CSV"
    )
    parser.add_argument("mc_csv", type=str, help="Path to Monte Carlo results CSV")
    args = parser.parse_args()

    det_path = Path(args.deterministic_csv)
    mc_path = Path(args.mc_csv)

    if not det_path.exists():
        print(f"Error: File not found: {det_path}")
        sys.exit(1)
    if not mc_path.exists():
        print(f"Error: File not found: {mc_path}")
        sys.exit(1)

    print(f"Loading deterministic: {det_path}")
    det_df = load_and_prepare(det_path, is_mc=False)
    print(f"  {len(det_df)} rows")

    print(f"Loading MC: {mc_path}")
    mc_df = load_and_prepare(mc_path, is_mc=True)
    print(f"  {len(mc_df)} rows")

    # Output directory
    output_dir = Path("plot/det_mc_comparison")
    output_dir.mkdir(parents=True, exist_ok=True)

    # Generate plots
    plot_pareto_comparison(
        det_df,
        mc_df,
        "avg_mbps",
        "Avg Throughput (Mbps)",
        minimize=False,
        output_path=output_dir / "pareto_comms.html",
    )

    plot_pareto_comparison(
        det_df,
        mc_df,
        "pnt_m",
        "PNT Sigma 2D (m)",
        minimize=True,
        output_path=output_dir / "pareto_pnt.html",
    )

    merged = plot_movement_by_category(det_df, mc_df, output_dir)

    # Print summary
    print_summary(det_df, mc_df, merged)

    print("\nDone!")


if __name__ == "__main__":
    main()
