"""Run the complete employee and manager time-off browser smoke."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

if __name__ == "__main__":
    from smoke_time_off_ci_recovery import main

    raise SystemExit(main("python scripts/smoke_timeoff_ci_recovery.py"))
