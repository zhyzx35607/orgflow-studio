"""验证实际冒烟协程在启动 Playwright 前拒绝工作区外缓存。"""

import asyncio
import importlib.util
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
CASES = (
    ("examples/team_time_off/smoke.py", "run_browser_flow", ("http://127.0.0.1:1", 1)),
    ("orgflow_studio/project_calendar/smoke.py", "run_browser_flow", ("", "", ROOT / ".tmp")),
    ("orgflow_studio/task_comments_attachments/smoke.py", "run_browser_flow", ("", "", "", "", "", "", "", b"", "", b"")),
    ("orgflow_studio/task_dependencies/smoke.py", "run_dependency_flow", ("", "", "", [], [])),
    ("orgflow_studio/team_directory/smoke.py", "run_browser_flow", ("",)),
    ("scripts/smoke-meeting-finder.py", "run_browser_flow", ("",)),
)


def main() -> None:
    passed = 0
    with (
        tempfile.TemporaryDirectory(prefix="orgflow-browser-guard-", dir="/tmp") as external,
        tempfile.TemporaryDirectory(prefix="browser-guard-", dir=ROOT / ".tmp") as internal,
    ):
        outside = Path(external).resolve()
        link = Path(internal) / "outside-link"
        link.symlink_to(outside, target_is_directory=True)
        for index, (filename, entrypoint, arguments) in enumerate(CASES):
            spec = importlib.util.spec_from_file_location(f"guard_smoke_{index}", ROOT / filename)
            if spec is None or spec.loader is None:
                raise RuntimeError(f"无法载入 {filename}")
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            for label, browser_path in (("external directory", outside), ("workspace symlink", link)):
                with (
                    patch.dict(os.environ, {"PLAYWRIGHT_BROWSERS_PATH": str(browser_path)}),
                    patch("playwright.async_api.async_playwright") as browser_factory,
                ):
                    try:
                        asyncio.run(getattr(module, entrypoint)(*arguments))
                    except RuntimeError as error:
                        if str(outside) not in str(error):
                            raise AssertionError(f"{filename}: 拒绝原因不是解析后的缓存路径") from error
                    else:
                        raise AssertionError(f"{filename}: 未拒绝 {label}")
                    browser_factory.assert_not_called()
                passed += 1
                print(f"PASS {filename}: rejects {label}; Playwright not started")
    print(f"{passed}/12 browser-cache guard checks passed")


if __name__ == "__main__":
    main()
