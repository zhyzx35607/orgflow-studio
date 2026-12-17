"""Run the assignee workload browser smoke."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

if __name__ == "__main__":
    from orgflow_studio.assignee_workload.smoke import main

    raise SystemExit(main())
