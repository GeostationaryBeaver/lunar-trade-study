import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
os.chdir(ROOT)  # spice/ is a relative path in the source

import pytest  # noqa: E402

from ephemeris import ensure_spice_initialized  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def spice_kernels():
    """Load SPICE before any test changes directory."""
    ensure_spice_initialized()
