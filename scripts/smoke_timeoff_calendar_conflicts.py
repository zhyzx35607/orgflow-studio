#!/usr/bin/env python3
"""Run the real-browser time-off calendar conflict smoke workflow."""

from __future__ import annotations

import runpy
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SMOKE_SCRIPT = ROOT / "examples" / "team_time_off" / "smoke.py"


def main() -> int:
    smoke = runpy.run_path(str(SMOKE_SCRIPT), run_name="orgflow_time_off_smoke")
    return smoke["main"]()


if __name__ == "__main__":
    raise SystemExit(main())
