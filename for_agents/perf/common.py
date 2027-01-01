"""Shared setup: import src/ and work in a throwaway directory, so nothing is written into the repo."""
import atexit, logging, os, shutil, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
CONFIG = {15: ROOT / "configurations/simple_lunar_config.yaml", 40: HERE / "config40.yaml"}

sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT / "src"))
logging.disable(logging.WARNING)

import ephemeris  # noqa: E402

ephemeris.SPICE_DIR = ROOT / "spice"  # relative in src/, and we are about to leave the root


def enter_scratch_dir() -> Path:
    """chdir to a temp dir: main.py writes results/main_runs, the network code results/isl_runs."""
    tmp = Path(tempfile.mkdtemp(prefix="lts-perf-"))
    os.chdir(tmp)
    atexit.register(shutil.rmtree, tmp, ignore_errors=True)
    return tmp
