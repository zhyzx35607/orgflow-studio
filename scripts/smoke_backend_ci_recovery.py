"""在真实 FastAPI、前端和 Chromium 中验证会议详情与会后摘要。"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    artifact_dir = Path(os.environ.get("TMPDIR", tempfile.gettempdir())) / (
        f"orgflow-backend-ci-recovery-{stamp}"
    )
    env = os.environ.copy()
    env.setdefault("ORGFLOW_SMOKE_ARTIFACTS_DIR", str(artifact_dir))
    return subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "smoke_meeting_share_summary.py")],
        cwd=ROOT,
        env=env,
        check=False,
    ).returncode


if __name__ == "__main__":
    raise SystemExit(main())
