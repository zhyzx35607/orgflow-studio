"""Run the complete employee and manager time-off browser smoke."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main(command: str = "python3 scripts/smoke_time_off_ci_recovery.py") -> int:
    from examples.team_time_off.smoke import main as run_smoke

    return run_smoke(command)


if __name__ == "__main__":
    raise SystemExit(main())
