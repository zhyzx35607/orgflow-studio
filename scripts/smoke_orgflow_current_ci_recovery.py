"""Run the complete employee leave, manager approval, and team-calendar smoke."""

from __future__ import annotations

import argparse
import json
import logging
import os
import shlex
import sys
import tempfile
from contextlib import redirect_stderr, redirect_stdout
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
logger = logging.getLogger(__name__)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="启动真实 FastAPI/Vite，验证员工带备注请假、经理审批和团队日历；复用已有 Chromium。",
    )
    parser.add_argument("--output-dir", type=Path, help="TMPDIR 内的空独立目录；默认自动创建并保留证据")
    parser.add_argument("--browser-executable", type=Path, help="复用指定 Chromium；默认查找现有 Playwright 缓存")
    args = parser.parse_args()
    tmp_root = Path(os.environ.get("TMPDIR", "/tmp")).expanduser().resolve()
    tmp_root.mkdir(parents=True, exist_ok=True)
    if args.output_dir:
        run_dir = args.output_dir.expanduser().resolve()
        if run_dir == tmp_root or not run_dir.is_relative_to(tmp_root) or run_dir.is_relative_to(ROOT):
            parser.error("--output-dir 必须是 TMPDIR 下、仓库外的独立目录。")
        if run_dir.exists() and (not run_dir.is_dir() or any(run_dir.iterdir())):
            parser.error(f"输出目录必须为空，当前路径为 {run_dir}")
        run_dir.mkdir(parents=True, exist_ok=True)
    else:
        if tmp_root.is_relative_to(ROOT):
            parser.error("TMPDIR 必须位于仓库外，避免在工作区写入运行产物。")
        run_dir = Path(tempfile.mkdtemp(prefix="orgflow-current-ci-recovery-", dir=tmp_root))
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(ROOT))
    os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(Path.home() / ".cache/ms-playwright"))
    os.environ["TIME_OFF_SMOKE_ARTIFACT_DIR"] = str(run_dir)
    report: dict[str, Any] = {
        "status": "running",
        "startedAt": datetime.now(UTC).isoformat(),
        "outputDir": str(run_dir),
        "workflow": "team-time-off",
        "readOnly": False,
    }
    print(f"请假 smoke 证据目录 {run_dir}", flush=True)
    result = 1
    with (
        (run_dir / "smoke.log").open("w", encoding="utf-8", buffering=1) as log_handle,
        redirect_stdout(log_handle), redirect_stderr(log_handle),
    ):
        try:
            from playwright.sync_api import sync_playwright
            from examples.team_time_off.smoke import (
                browser_cache_path,
                browser_executable_path,
                main as run_smoke,
            )

            browser_executable = args.browser_executable
            if browser_executable is None and os.environ.get("PLAYWRIGHT_EXECUTABLE_PATH"):
                browser_executable = Path(os.environ["PLAYWRIGHT_EXECUTABLE_PATH"])
            if browser_executable is not None:
                browser_executable = browser_executable.expanduser().resolve()
                os.environ["PLAYWRIGHT_EXECUTABLE_PATH"] = str(browser_executable)
                browser_cache = Path(
                    os.environ.get("PLAYWRIGHT_BROWSERS_PATH", "")
                ).expanduser().resolve()
                if not browser_cache.is_dir():
                    os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(browser_executable.parent)
            with sync_playwright() as playwright:
                browser_cache_path()
                browser_path = Path(browser_executable_path(playwright)).resolve()
            report["browserExecutable"] = str(browser_path)
            print(f"复用现有 Chromium {browser_path}", flush=True)

            command = shlex.join([sys.executable, str(Path(__file__).relative_to(ROOT)), *sys.argv[1:]])
            result = run_smoke(command)
            browser_results = json.loads((run_dir / "browser-results.json").read_text(encoding="utf-8"))
            report.update(
                status="passed" if result == 0 else "failed",
                exitCode=result,
                runId=browser_results["runId"],
                browserResults="browser-results.json",
                browserErrors=browser_results["browser"],
                requestIds=browser_results["requestIds"],
                screenshots=browser_results["screenshots"],
            )
            if result:
                report["error"] = browser_results["error"]
        except Exception as exc:
            result = 1
            report.update(status="failed", exitCode=result, error=str(exc))
            logger.exception("请假 smoke 失败")
        finally:
            report["finishedAt"] = datetime.now(UTC).isoformat()
            (run_dir / "review.json").write_text(
                json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8",
            )
    print(f"请假 smoke {'通过' if result == 0 else '失败'}；证据保留在 {run_dir}")
    if result:
        print(f"详情见 {run_dir / 'smoke.log'}", file=sys.stderr)
    return result


if __name__ == "__main__":
    raise SystemExit(main())
