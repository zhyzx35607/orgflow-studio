"""不修改基线脚本及断言，只在关闭浏览器前保存页面，并复制服务日志与任务快照。"""

from __future__ import annotations

import argparse
import importlib.util
import json
import shutil
import sys
from pathlib import Path

from playwright.async_api import BrowserContext


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    repo = args.repo.resolve()
    output = args.output_dir.resolve()
    output.mkdir(parents=True, exist_ok=True)
    if any(output.iterdir()):
        parser.error("输出目录必须为空。")
    tools_root = Path(__file__).resolve().parents[3]
    sys.path.insert(0, str(tools_root / "scripts"))
    from smoke_orgflow_task_calendar_recovery import snapshot

    spec = importlib.util.spec_from_file_location("baseline_smoke", repo / "scripts/smoke_task_calendar.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    original_seed = module.seed_tasks
    original_flow = module.run_browser_flow
    original_stop = module.stop
    original_close = BrowserContext.close
    state = {}

    def capture_seed(api_url, database_path, run_dir):
        tasks = original_seed(api_url, database_path, run_dir)
        state.update(api_url=api_url, database_path=database_path, run_dir=run_dir)
        (output / "fixtures.json").write_text(json.dumps(tasks, ensure_ascii=False, indent=2) + "\n")
        snapshot(api_url, database_path, output, "before")
        return tasks

    async def capture_close(context, *arguments, **keywords):
        try:
            for index, page in enumerate(context.pages):
                await page.screenshot(path=str(output / f"page-{index}.png"), full_page=True)
                text = await page.locator("body").inner_text()
                (output / f"page-{index}.txt").write_text(text + "\n")
        finally:
            await original_close(context, *arguments, **keywords)

    async def capture_flow(*arguments, **keywords):
        try:
            return await original_flow(*arguments, **keywords)
        finally:
            snapshot(state["api_url"], state["database_path"], output, "after")

    def capture_stop(process):
        original_stop(process)
        if "run_dir" in state:
            for name in ("backend.log", "vite.log"):
                shutil.copyfile(state["run_dir"] / name, output / f"{name}.txt")

    module.seed_tasks = capture_seed
    module.run_browser_flow = capture_flow
    module.stop = capture_stop
    BrowserContext.close = capture_close
    original_arguments = sys.argv
    try:
        sys.argv = [str(repo / "scripts/smoke_task_calendar.py")]
        return module.main()
    finally:
        sys.argv = original_arguments
        BrowserContext.close = original_close


if __name__ == "__main__":
    raise SystemExit(main())
