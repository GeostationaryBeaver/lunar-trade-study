Tradespace figures - data and current versions

data/run1_vs_run7_vs_benchmarks_P3n13_gochenaur.csv
  USE THIS ONE. Same as the P3n13 file below plus two Gochenaur et al. (2026) benchmarks:
  lit_gochenaur_5x4 (20 sats) and lit_gochenaur_3x8 (24 sats). 200-sample Monte Carlo,
  same payload and settings as the other lit_ benchmarks. Their 6x8 (48 sats) is intentionally omitted.

data/run1_vs_run7_vs_benchmarks_P3n13.csv
  Source for the two phase figures (RASC-AL Figs. 10 and 11):
  local relay throughput vs % Falcon Heavy, and PNT error vs % Falcon Heavy.
  Rows starting with "P" are the phase markers (P1_n3, P2_n7, P3_n13, P4_n19).
  Rows starting with "lit_" are literature benchmarks. All others are the background tradespace.
  Phase III is updated to the new 13-satellite design (200-sample Monte Carlo).
  Throughput y-value = mean of u2u_mbps_p50 and u2d_mbps_p50. x-value = launches * 100.

data/merged_results2_classified.csv
  Source for "PNT Performance Tradespace by Archetype" (all geometries).
  x = n_sats, y = pnt_m_p95, color = archetype. Points with pnt_m_p95 >= 100000 have no fix and are excluded.
  No phase markers, so this one is unchanged.

figures/  current versions (interactive .html, Plotly)
scripts/  the scripts that generated them
  python compare_final.py data/run1_vs_run7_vs_benchmarks_P3n13_gochenaur.csv
  python pnt_trades.py data/merged_results2_classified.csv
