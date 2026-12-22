# merge_results.py
import pandas as pd
import sys
from pathlib import Path

files = sys.argv[1:]
dfs = [pd.read_csv(f) for f in files]
combined = pd.concat(dfs).drop_duplicates(subset="constellation_id")
combined.to_csv("results/main_runs/run1_mc.csv", index=False)
print(f"Merged {len(files)} files -> {len(combined)} unique architectures")
