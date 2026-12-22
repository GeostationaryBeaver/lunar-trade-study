#!/usr/bin/env python3
"""
downselect_for_comms.py

Downselect constellation configurations to near-Pareto-optimal set for comms analysis.

Logic:
1. For each n_sats on the true Pareto frontier, select configs within 0.5m of best p95
2. For n_sats NOT on Pareto (dominated), use threshold from nearest lower Pareto n_sats
3. For any n_sats with no configs meeting threshold, include best-at-n as fallback

This ensures every sat count is represented while focusing on competitive configurations.

Usage:
    python downselect_for_comms.py <input.csv> [output.csv]
"""

import sys
from pathlib import Path
import pandas as pd


def find_pareto_n_sats(best_by_sats: dict) -> list:
    """Identify n_sats values that are on the true Pareto frontier."""
    all_n = sorted(best_by_sats.keys())
    pareto_n = []
    for n in all_n:
        p95 = best_by_sats[n]
        # Check if any smaller n has better p95
        dominated = any(best_by_sats[m] < p95 for m in all_n if m < n)
        if not dominated:
            pareto_n.append(n)
    return pareto_n


def build_threshold_lookup(best_by_sats: dict, pareto_n: list) -> dict:
    """
    Build threshold for each n_sats.
    - Pareto n_sats: use its own best p95
    - Non-Pareto n_sats: use threshold from nearest lower Pareto n_sats
    """
    all_n = sorted(best_by_sats.keys())
    threshold_by_n = {}
    last_pareto_threshold = None
    
    for n in all_n:
        if n in pareto_n:
            threshold_by_n[n] = best_by_sats[n]
            last_pareto_threshold = best_by_sats[n]
        else:
            threshold_by_n[n] = last_pareto_threshold
    
    return threshold_by_n


def downselect(df: pd.DataFrame, threshold_m: float = 0.5) -> pd.DataFrame:
    """
    Downselect to near-Pareto configs.
    
    Args:
        df: DataFrame with pnt_m_p95 and n_sats columns
        threshold_m: How close to Pareto threshold to include (meters)
    
    Returns:
        Downselected DataFrame
    """
    # Filter valid PNT
    df = df[df['pnt_m_p95'] < 100000].copy()
    
    # Find best at each n_sats
    best_by_sats = df.groupby('n_sats')['pnt_m_p95'].min().to_dict()
    all_n = sorted(best_by_sats.keys())
    
    # Identify Pareto n_sats and build thresholds
    pareto_n = find_pareto_n_sats(best_by_sats)
    threshold_by_n = build_threshold_lookup(best_by_sats, pareto_n)
    
    print("Threshold by n_sats:")
    for n in all_n:
        marker = "*" if n in pareto_n else " "
        print(f"  {marker} n={n:2.0f}: best={best_by_sats[n]:.2f}, threshold={threshold_by_n[n]:.2f}")
    
    # Apply threshold
    df['threshold'] = df['n_sats'].map(threshold_by_n)
    df['delta'] = df['pnt_m_p95'] - df['threshold']
    downselected = df[df['delta'] <= threshold_m].copy()
    
    # Add best-at-n fallback for missing n_sats
    n_in_downselected = set(downselected['n_sats'].unique())
    n_missing = [n for n in all_n if n not in n_in_downselected]
    
    if n_missing:
        print(f"\nAdding best-at-n fallback for: {n_missing}")
        for n in n_missing:
            best_at_n = df[df['n_sats'] == n].nsmallest(1, 'pnt_m_p95')
            downselected = pd.concat([downselected, best_at_n], ignore_index=True)
    
    # Clean up helper columns and sort
    downselected = downselected.drop(columns=['threshold', 'delta'])
    downselected = downselected.sort_values(['n_sats', 'pnt_m_p95']).reset_index(drop=True)
    
    return downselected


def main():
    if len(sys.argv) < 2:
        print("Usage: python downselect_for_comms.py <input.csv> [output.csv]")
        sys.exit(1)
    
    input_path = Path(sys.argv[1])
    if len(sys.argv) >= 3:
        output_path = Path(sys.argv[2])
    else:
        output_path = input_path.parent / f"{input_path.stem}_downselected.csv"
    
    print(f"Reading: {input_path}")
    df = pd.read_csv(input_path)
    
    print(f"Total configs: {len(df)}")
    print(f"Valid PNT: {len(df[df['pnt_m_p95'] < 100000])}\n")
    
    downselected = downselect(df, threshold_m=0.5)
    
    print(f"\n\nDownselected: {len(downselected)} configs")
    print(f"Reduction: {100*(1 - len(downselected)/len(df[df['pnt_m_p95'] < 100000])):.1f}%")
    
    print("\n\nBy n_sats:")
    summary = downselected.groupby('n_sats').agg(
        count=('config_name', 'count'),
        best_p95=('pnt_m_p95', 'min'),
        best_p50=('pnt_m_p50', 'min')
    ).reset_index()
    print(summary.to_string())
    
    if 'archetype' in downselected.columns:
        print("\n\nArchetype distribution:")
        print(downselected['archetype'].value_counts().to_string())
    
    print(f"\nSaving: {output_path}")
    downselected.to_csv(output_path, index=False)
    print("Done!")


if __name__ == "__main__":
    main()
