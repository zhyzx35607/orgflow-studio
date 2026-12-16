"""Run the complete employee and manager time-off browser smoke."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

if __name__ == "__main__":
    from examples.team_time_off.smoke import main

    raise SystemExit(main("python scripts/smoke_timeoff_ci_recovery.py"))
