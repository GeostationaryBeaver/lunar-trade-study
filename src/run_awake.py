# run_awake.py
"""
Wrapper to run main.py while preventing Windows from sleeping.
NOTE: CAN ONLY BE USED ON WINDOWS MACHINES.
TODO: CLAUDE UP A MAC/LINUX EQUIVALENT

Usage:
    python run_awake.py config.yaml [--quiet]

This passes all arguments through to main.py.
"""

import ctypes
import sys
import subprocess

# Windows execution state flags
ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001


def main():
    # Tell Windows to keep the system awake
    ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED)
    print("[run_awake] System sleep disabled while script runs")

    try:
        # Run main.py with all arguments passed through
        result = subprocess.run(
            [sys.executable, "src/main.py"] + sys.argv[1:],
            check=False,
        )
        sys.exit(result.returncode)
    finally:
        # Restore normal sleep behavior
        ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS)
        print("[run_awake] System sleep re-enabled")


if __name__ == "__main__":
    main()
