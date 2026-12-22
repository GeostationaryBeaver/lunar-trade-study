#!/usr/bin/env python3
"""
migrate_isl_cache.py

Migrate ISL cache files to geometry-only naming format.

Old formats:
  isl_primitives__config_stem__S1(..._SAT_ID)_S2(..._SAT_ID).npz
  isl_primitives__S1(..._SAT_ID)_S2(..._SAT_ID).npz

New format:
  isl_primitives__S1(...)_S2(...).npz  (spacecraft IDs stripped)

This allows cache reuse when same orbital geometry is run with different payloads.

Usage:
    python migrate_isl_cache.py [cache_dir]

    Default cache_dir: results/isl_runs
"""

import re
import sys
from pathlib import Path
from collections import defaultdict


def _geometry_only_id(constel_id: str) -> str:
    """
    Strip spacecraft_id from each shell in constellation_id.

    Example:
    Input:  S1(17031km_e0.0_0deg_R190_1x2F0C60_AREO_SAT)_S2(15000km_e0.0_55deg_R190_1x5F0_WALKER_SAT)
    Output: S1(17031km_e0.0_0deg_R190_1x2F0C60)_S2(15000km_e0.0_55deg_R190_1x5F0)
    """
    return re.sub(r"_[A-Z][A-Z0-9_]*\)", ")", constel_id)


def parse_old_filename(filename: str) -> tuple:
    """
    Parse old cache filename and extract constellation_id.

    Returns (config_stem or None, constellation_id, is_already_geometry_only)
    """
    stem = filename.replace(".npz", "").replace(".meta.json", "")

    if not stem.startswith("isl_primitives__"):
        return None, None, False

    rest = stem[len("isl_primitives__") :]

    # Check if there's a config stem prefix (old old format)
    # Pattern: config_stem__S1(...)
    match = re.match(r"^([^_]+(?:_[^_]+)*)__(S1\(.+)$", rest)
    if match:
        config_stem = match.group(1)
        constel_id = match.group(2)
    else:
        # No config stem, just constellation_id
        config_stem = None
        constel_id = rest

    # Check if already geometry-only (no spacecraft IDs in shells)
    # If it has _SOMETHING) pattern, it has spacecraft IDs
    has_spacecraft_ids = bool(re.search(r"_[A-Z][A-Z0-9_]*\)", constel_id))

    return config_stem, constel_id, not has_spacecraft_ids


def migrate_cache(cache_dir: Path, dry_run: bool = False):
    """Rename cache files to new geometry-only format."""

    if not cache_dir.exists():
        print(f"Cache directory not found: {cache_dir}")
        return

    npz_files = list(cache_dir.glob("isl_primitives__*.npz"))
    print(f"Found {len(npz_files)} cache files in {cache_dir}")

    # Group files by their target geometry-only name
    target_to_sources = defaultdict(list)
    skipped = 0

    for old_path in npz_files:
        config_stem, constel_id, is_geo_only = parse_old_filename(old_path.name)

        if constel_id is None:
            print(f"Could not parse: {old_path.name}")
            skipped += 1
            continue

        if is_geo_only and config_stem is None:
            # Already in new format
            skipped += 1
            continue

        # Generate geometry-only ID
        geo_id = _geometry_only_id(constel_id)
        new_name = f"isl_primitives__{geo_id}.npz"
        new_path = cache_dir / new_name

        target_to_sources[new_path].append((old_path, config_stem, constel_id))

    print(f"Files to migrate: {sum(len(v) for v in target_to_sources.values())}")
    print(f"Unique geometries: {len(target_to_sources)}")
    print(f"Skipped (already migrated): {skipped}")

    renamed = 0
    deleted = 0

    for new_path, sources in target_to_sources.items():
        # Sort by modification time, keep newest
        sources.sort(key=lambda x: x[0].stat().st_mtime, reverse=True)

        if len(sources) > 1:
            print(f"\nMultiple sources for {new_path.name}:")
            for i, (src, cfg, cid) in enumerate(sources):
                marker = "KEEP" if i == 0 else "DELETE"
                print(f"  [{marker}] {src.name}")

        # Rename the newest one
        old_path, _, _ = sources[0]

        if new_path.exists() and new_path != old_path:
            if dry_run:
                print(f"Would skip (target exists): {old_path.name}")
            continue

        if dry_run:
            print(f"Would rename: {old_path.name} -> {new_path.name}")
        else:
            old_path.rename(new_path)

            # Also rename .meta.json sidecar if exists
            old_meta = Path(str(old_path) + ".meta.json")
            new_meta = Path(str(new_path) + ".meta.json")
            if old_meta.exists():
                if new_meta.exists():
                    old_meta.unlink()
                else:
                    old_meta.rename(new_meta)

            print(f"Renamed: {old_path.name} -> {new_path.name}")

        renamed += 1

        # Delete duplicates
        for old_path, _, _ in sources[1:]:
            if dry_run:
                print(f"Would delete duplicate: {old_path.name}")
            else:
                old_path.unlink()
                old_meta = Path(str(old_path) + ".meta.json")
                if old_meta.exists():
                    old_meta.unlink()
                print(f"Deleted duplicate: {old_path.name}")
            deleted += 1

    print(
        f"\nSummary: {renamed} renamed, {deleted} duplicates removed, {skipped} skipped"
    )


def main():
    cache_dir = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("results/isl_runs")

    # First do a dry run
    print("=== DRY RUN ===")
    migrate_cache(cache_dir, dry_run=True)

    print("\n" + "=" * 50)
    response = input("Proceed with migration? [y/N]: ").strip().lower()

    if response == "y":
        print("\n=== MIGRATING ===")
        migrate_cache(cache_dir, dry_run=False)
    else:
        print("Aborted.")


if __name__ == "__main__":
    main()
