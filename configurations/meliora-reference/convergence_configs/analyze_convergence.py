"""
analyze_convergence.py

Analyzes Monte Carlo convergence test results by computing the coefficient
of variation (CV) across different random seeds for the same architecture.

Usage:
    python scripts/analyze_convergence.py

Reads CSV files from results/main_runs/ matching pattern:
    trade_study_results_convergence_*.csv

Outputs:
    - Console summary with CV statistics
    - results/convergence_test/convergence_analysis.csv
"""

import os
import re
from pathlib import Path
from typing import Dict, List, Tuple

import pandas as pd
import numpy as np


def parse_config_name(filename: str) -> Tuple[str, int]:
    """Extract architecture name and seed from filename.
    
    Example: trade_study_results_convergence_P1_n3_seed42_20260123_120000.csv
    Returns: ('P1_n3', 42)
    """
    match = re.search(r'convergence_(P\d+_n\d+)_seed(\d+)', filename)
    if match:
        return match.group(1), int(match.group(2))
    return None, None


def load_convergence_results(results_dir: Path) -> pd.DataFrame:
    """Load all convergence test results into a single DataFrame."""
    rows = []
    
    for csv_file in results_dir.glob('trade_study_results_convergence_*.csv'):
        arch, seed = parse_config_name(csv_file.name)
        if arch is None:
            continue
            
        df = pd.read_csv(csv_file)
        if len(df) == 0:
            continue
            
        # Take first row (should only be one constellation per file)
        row = df.iloc[0].to_dict()
        row['architecture'] = arch
        row['seed'] = seed
        rows.append(row)
    
    if not rows:
        raise FileNotFoundError("No convergence test results found in results/main_runs/")
    
    return pd.DataFrame(rows)


def compute_cv(series: pd.Series) -> float:
    """Compute coefficient of variation (std / mean * 100)."""
    mean = series.mean()
    if mean == 0 or pd.isna(mean):
        return np.nan
    return series.std() / abs(mean) * 100


def analyze_architecture(df: pd.DataFrame, arch: str) -> Dict:
    """Analyze convergence for a single architecture."""
    subset = df[df['architecture'] == arch]
    n_seeds = len(subset)
    
    # Key metrics to analyze
    metrics = {
        'u2u_mbps_p5': 'U2U P5 (Mbps)',
        'u2u_mbps_p50': 'U2U P50 (Mbps)',
        'u2u_mbps_p95': 'U2U P95 (Mbps)',
        'pnt_m_p5': 'PNT P5 (m)',
        'pnt_m_p50': 'PNT P50 (m)',
        'pnt_m_p95': 'PNT P95 (m)',
        'dte_mbps_p50': 'DTE P50 (Mbps)',
    }
    
    result = {
        'architecture': arch,
        'n_seeds': n_seeds,
        'n_sats': subset['n_sats'].iloc[0] if 'n_sats' in subset.columns else None,
    }
    
    for col, label in metrics.items():
        if col in subset.columns:
            values = pd.to_numeric(subset[col], errors='coerce')
            result[f'{col}_mean'] = values.mean()
            result[f'{col}_std'] = values.std()
            result[f'{col}_cv'] = compute_cv(values)
            result[f'{col}_min'] = values.min()
            result[f'{col}_max'] = values.max()
    
    return result


def main():
    print("=" * 70)
    print("MONTE CARLO CONVERGENCE ANALYSIS")
    print("=" * 70)
    
    results_dir = Path('results/main_runs')
    if not results_dir.exists():
        print(f"Error: Results directory not found: {results_dir}")
        return
    
    # Load all results
    try:
        df = load_convergence_results(results_dir)
    except FileNotFoundError as e:
        print(f"Error: {e}")
        return
    
    print(f"\nLoaded {len(df)} runs across {df['architecture'].nunique()} architectures")
    print(f"Seeds used: {sorted(df['seed'].unique())}")
    
    # Analyze each architecture
    architectures = sorted(df['architecture'].unique())
    analysis_rows = []
    
    for arch in architectures:
        result = analyze_architecture(df, arch)
        analysis_rows.append(result)
    
    analysis_df = pd.DataFrame(analysis_rows)
    
    # Print summary
    print("\n" + "=" * 70)
    print("CONVERGENCE SUMMARY BY ARCHITECTURE")
    print("=" * 70)
    
    key_metrics = ['u2u_mbps_p50', 'pnt_m_p50', 'pnt_m_p95']
    
    for arch in architectures:
        row = analysis_df[analysis_df['architecture'] == arch].iloc[0]
        print(f"\n{arch} ({int(row['n_sats'])} satellites, {int(row['n_seeds'])} seeds)")
        print("-" * 50)
        
        for metric in key_metrics:
            mean_col = f'{metric}_mean'
            std_col = f'{metric}_std'
            cv_col = f'{metric}_cv'
            
            if mean_col in row and not pd.isna(row[mean_col]):
                mean_val = row[mean_col]
                std_val = row[std_col]
                cv_val = row[cv_col]
                
                print(f"  {metric:20s}: {mean_val:8.2f} +/- {std_val:6.2f} (CV = {cv_val:5.2f}%)")
    
    # Overall assessment
    print("\n" + "=" * 70)
    print("CONVERGENCE ASSESSMENT")
    print("=" * 70)
    
    # Check CV thresholds
    cv_columns = [c for c in analysis_df.columns if c.endswith('_cv')]
    max_cv = analysis_df[cv_columns].max().max()
    mean_cv = analysis_df[cv_columns].mean().mean()
    
    print(f"\nMax CV across all metrics: {max_cv:.2f}%")
    print(f"Mean CV across all metrics: {mean_cv:.2f}%")
    
    if max_cv < 5:
        assessment = "EXCELLENT - 200 samples provides stable estimates"
    elif max_cv < 10:
        assessment = "GOOD - 200 samples adequate for screening study"
    elif max_cv < 20:
        assessment = "ACCEPTABLE - acknowledge as limitation, results suitable for identifying regions"
    else:
        assessment = "POOR - consider increasing sample count or noting high uncertainty"
    
    print(f"\nAssessment: {assessment}")
    
    # Save detailed results
    output_dir = Path('results/convergence_test')
    output_dir.mkdir(parents=True, exist_ok=True)
    
    # Save analysis summary
    analysis_df.to_csv(output_dir / 'convergence_analysis.csv', index=False)
    print(f"\nDetailed analysis saved to: {output_dir / 'convergence_analysis.csv'}")
    
    # Save raw data for reference
    df.to_csv(output_dir / 'convergence_raw_data.csv', index=False)
    print(f"Raw data saved to: {output_dir / 'convergence_raw_data.csv'}")
    
    # Generate LaTeX-ready table
    print("\n" + "=" * 70)
    print("LATEX TABLE (for thesis)")
    print("=" * 70)
    print(r"""
\begin{table}[htbp]
\centering
\caption{Monte Carlo Convergence Test Results (5 seeds per architecture)}
\label{tab:mc_convergence}
\begin{tabular}{llrrr}
\toprule
Architecture & Metric & Mean & Std & CV (\%) \\
\midrule""")
    
    for arch in architectures:
        row = analysis_df[analysis_df['architecture'] == arch].iloc[0]
        n_sats = int(row['n_sats'])
        
        for i, metric in enumerate(['u2u_mbps_p50', 'pnt_m_p50', 'pnt_m_p95']):
            mean_val = row[f'{metric}_mean']
            std_val = row[f'{metric}_std']
            cv_val = row[f'{metric}_cv']
            
            if 'u2u' in metric:
                metric_label = 'U2U P50 (Mbps)'
            elif 'p50' in metric:
                metric_label = 'PNT P50 (m)'
            else:
                metric_label = 'PNT P95 (m)'
            
            if i == 0:
                print(f"{arch} ({n_sats} sats) & {metric_label} & {mean_val:.1f} & {std_val:.1f} & {cv_val:.1f} \\\\")
            else:
                print(f" & {metric_label} & {mean_val:.1f} & {std_val:.1f} & {cv_val:.1f} \\\\")
        
        if arch != architectures[-1]:
            print(r"\midrule")
    
    print(r"""\bottomrule
\end{tabular}
\end{table}
""")


if __name__ == '__main__':
    main()
