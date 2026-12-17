"""通过真实 FastAPI、Vite 和 Chromium 验证成员任务负载及任务改派。"""

from __future__ import annotations

import asyncio
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from orgflow_studio.task_timeline.smoke import (
    api_request,
    free_port,
    stop,
    wait_for_server,
)

ROOT = Path(__file__).resolve().parents[2]
WORKSPACE_ID = "ws_nebula"


def chromium_executable(playwright: Any, browser_path: Path) -> Path:
    executable = Path(playwright.chromium.executable_path)
    if executable.is_file():
        return executable
    candidates = sorted(
        [
            *browser_path.glob("chromium-*/chrome-linux*/chrome"),
            *browser_path.glob("chromium-*/chrome-mac*/Chromium.app/Contents/MacOS/Chromium"),
            *browser_path.glob("chromium-*/chrome-win*/chrome.exe"),
            *browser_path.glob(
                "chromium_headless_shell-*/chrome-headless-shell-linux*/chrome-headless-shell"
            ),
        ],
        reverse=True,
    )
    return candidates[0] if candidates else executable


def create_example_project(api_url: str) -> tuple[str, list[str], list[str]]:
    stamp = time.strftime("%Y%m%d%H%M%S", time.gmtime())
    project_title = f"成员负载浏览器冒烟项目 {stamp}"
    task_titles = [f"负载冒烟任务 {stamp}-{index}" for index in range(1, 6)]
    passages = [f"推进 {title}。" for title in task_titles]
    today = datetime.now(UTC).astimezone().date()
    meeting = api_request(api_url, f"/workspaces/{WORKSPACE_ID}/meetings", "POST", {
        "title": project_title,
        "meetingDate": today.isoformat(),
        "notes": "\n".join(passages),
        "createdBy": "mem_lin",
    })
    task_assignments = ["mem_lin", "mem_lin", "mem_lin", "mem_zhou", "mem_lin"]
    due_offsets = [-2, 1, 3, 5, 21]
    tasks = api_request(api_url, f"/workspaces/{WORKSPACE_ID}/meetings/{meeting['id']}/tasks", "POST", {
        "actorId": "mem_lin",
        "tasks": [
            {
                "title": title,
                "assigneeId": assignee_id,
                "dueDate": (today + timedelta(days=offset)).isoformat(),
                "sourcePassage": passage,
            }
            for title, assignee_id, offset, passage in zip(
                task_titles, task_assignments, due_offsets, passages, strict=True,
            )
        ],
    })
    return meeting["id"], task_titles, [task["id"] for task in tasks["created"]]


async def run_browser_flow(
    frontend_url: str,
    api_url: str,
    project_id: str,
    task_titles: list[str],
    task_ids: list[str],
) -> None:
    try:
        from playwright.async_api import async_playwright, expect
    except ImportError as exc:
        raise RuntimeError(
            "请在当前 Python 环境安装 examples/team_time_off/requirements.txt 中的 Playwright。"
        ) from exc

    browser_cache = Path(os.environ.get("TMPDIR", ROOT / ".tmp")) / "playwright-browsers"
    browser_path = Path(os.environ.get("PLAYWRIGHT_BROWSERS_PATH", browser_cache)).resolve()
    os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(browser_path)

    async with async_playwright() as playwright:
        try:
            browser = await playwright.chromium.launch(
                executable_path=str(chromium_executable(playwright, browser_path)),
                headless=True,
                args=["--no-sandbox"],
            )
        except Exception as exc:
            raise RuntimeError(
                "未找到可用 Chromium。请运行 `python -m playwright install chromium`，"
                "或将 PLAYWRIGHT_BROWSERS_PATH 指向已安装的 Playwright 浏览器缓存。"
            ) from exc
        context = await browser.new_context()
        page = await context.new_page()
        browser_diagnostics: list[str] = []
        page.on("console", lambda message: browser_diagnostics.append(
            f"console.{message.type}: {message.text}"
        ) if message.type == "error" else None)
        page.on("pageerror", lambda error: browser_diagnostics.append(f"pageerror: {error}"))
        page.on("requestfailed", lambda request: browser_diagnostics.append(
            f"requestfailed: {request.method} {request.url} ({request.failure})"
        ))
        page.on("response", lambda response: browser_diagnostics.append(
            f"response.{response.status}: {response.request.method} {response.url}"
        ) if response.status >= 400 else None)

        async def open_workload() -> None:
            await page.get_by_role("button", name="团队目录", exact=True).click()
            workload_button = page.get_by_role("button", name="任务负载", exact=True)
            await workload_button.click()
            await expect(workload_button).to_have_attribute("aria-pressed", "true")

        async def accept_dialog(dialog: object) -> None:
            browser_diagnostics.append(f"dialog: {dialog.message}")
            await dialog.accept()

        page.on("dialog", accept_dialog)
        # 首次启动时 Vite 需要编译 React 页面；在繁忙的 CI/共享环境中可超过 30 秒。
        page.set_default_timeout(60_000)
        page.set_default_navigation_timeout(60_000)
        try:
            await page.goto(frontend_url, wait_until="commit")
            await page.locator(".app-shell").wait_for()
            gateway = page.locator(".gateway-switch select")
            if await gateway.input_value() != "fastapi":
                async with page.expect_response(
                    lambda response: response.url.endswith("/workspaces/ws_nebula/snapshot"),
                    timeout=60_000,
                ) as snapshot_response:
                    await gateway.select_option("fastapi")
                if (await snapshot_response.value).status != 200:
                    raise RuntimeError("切换 FastAPI 网关失败。")

            await open_workload()
            await page.get_by_label("按项目筛选").select_option(project_id)
            lin = page.locator(".assignee-workload-member").filter(has_text="林知夏")
            zhou = page.locator(".assignee-workload-member").filter(has_text="周牧野")
            await expect(lin).to_have_count(1)
            await expect(zhou).to_have_count(1)
            await expect(lin.locator(".assignee-workload-stats")).to_contain_text(
                "4 项未完成"
            )
            await expect(lin.locator(".assignee-workload-stats")).to_contain_text(
                "3 项近期到期"
            )
            await expect(lin.locator(".assignee-workload-overdue-count")).to_contain_text(
                "其中 1 项已逾期"
            )
            await expect(zhou.locator(".assignee-workload-stats")).to_contain_text(
                "1 项未完成"
            )
            await expect(zhou.locator(".assignee-workload-stats")).to_contain_text(
                "1 项近期到期"
            )
            await expect(lin.locator(".assignee-workload-task-link")).to_have_count(3)
            await expect(lin).not_to_contain_text(task_titles[4])

            await page.get_by_label("按成员筛选").select_option("mem_lin")
            await expect(page.locator(".assignee-workload-member")).to_have_count(1)
            await expect(page.locator(".assignee-workload-member")).to_contain_text("林知夏")
            await page.get_by_label("按成员筛选").select_option("all")

            moved_task = lin.locator(".assignee-workload-task-link").filter(has_text=task_titles[0])
            await moved_task.click()
            task_row = page.locator(f"#project-task-{task_ids[0]}")
            await task_row.wait_for()
            await task_row.get_by_role("button", name="编辑任务").click()
            await task_row.get_by_label("任务负责人").select_option("mem_zhou")
            async with page.expect_response(
                lambda response: response.request.method == "PATCH"
                and response.url.endswith(f"/workspaces/{WORKSPACE_ID}/tasks/{task_ids[0]}"),
            ) as reassignment_response:
                await task_row.get_by_role("button", name="保存任务").click()
            if (await reassignment_response.value).status != 200:
                raise RuntimeError("在任务详情中改派负责人失败。")
            await expect(task_row.locator(".meeting-task-edit")).to_have_count(0)
            await expect(task_row.locator(".meeting-task-copy")).to_contain_text("负责人：周牧野")

            stored_tasks = {
                task["id"]: task
                for task in api_request(api_url, f"/workspaces/{WORKSPACE_ID}/tasks")
            }
            if stored_tasks[task_ids[0]]["assigneeId"] != "mem_zhou":
                raise RuntimeError("改派后的负责人没有持久化到后端。")

            await open_workload()
            await page.get_by_label("按项目筛选").select_option(project_id)
            lin = page.locator(".assignee-workload-member").filter(has_text="林知夏")
            zhou = page.locator(".assignee-workload-member").filter(has_text="周牧野")
            await expect(lin.locator(".assignee-workload-stats")).to_contain_text("3 项未完成")
            await expect(lin.locator(".assignee-workload-stats")).to_contain_text("2 项近期到期")
            await expect(zhou.locator(".assignee-workload-stats")).to_contain_text("2 项未完成")
            await expect(zhou.locator(".assignee-workload-stats")).to_contain_text("2 项近期到期")
            await expect(zhou.locator(".assignee-workload-overdue-count")).to_contain_text(
                "其中 1 项已逾期"
            )
            await expect(zhou.locator(".assignee-workload-task-link").filter(has_text=task_titles[0])).to_have_count(1)

            await zhou.locator(".assignee-workload-task-link").filter(has_text=task_titles[0]).click()
            task_row = page.locator(f"#project-task-{task_ids[0]}")
            await task_row.wait_for()
            async with page.expect_response(
                lambda response: response.request.method == "PATCH"
                and response.url.endswith(f"/workspaces/{WORKSPACE_ID}/tasks/{task_ids[0]}"),
            ) as completion_response:
                await task_row.get_by_role("button", name="标记为已完成").click()
            if (await completion_response.value).status != 200:
                raise RuntimeError("在任务详情中更新状态失败。")
            await expect(task_row.locator(".meeting-task-copy")).to_contain_text("状态：已完成")

            await open_workload()
            await page.get_by_label("按项目筛选").select_option(project_id)
            zhou = page.locator(".assignee-workload-member").filter(has_text="周牧野")
            await expect(zhou.locator(".assignee-workload-stats")).to_contain_text("1 项未完成")
            await expect(zhou.locator(".assignee-workload-stats")).to_contain_text("1 项近期到期")
            await expect(zhou.locator(".assignee-workload-task-link").filter(has_text=task_titles[0])).to_have_count(0)

            await page.reload(wait_until="commit")
            await page.locator(".app-shell").wait_for()
            await open_workload()
            await page.get_by_label("按项目筛选").select_option(project_id)
            zhou = page.locator(".assignee-workload-member").filter(has_text="周牧野")
            await expect(zhou.locator(".assignee-workload-stats")).to_contain_text("1 项未完成")
            await expect(zhou.locator(".assignee-workload-stats")).to_contain_text("1 项近期到期")
            fatal_diagnostics = [
                event for event in browser_diagnostics
                if event.startswith(("console.error:", "pageerror:", "response.5"))
            ]
            if fatal_diagnostics:
                raise RuntimeError(
                    "浏览器出现 console.error、pageerror 或 HTTP 5xx：\n"
                    + "\n".join(fatal_diagnostics)
                )
        except Exception:
            print("Chromium 浏览器诊断日志：", file=sys.stderr)
            print("\n".join(browser_diagnostics) or "（无浏览器诊断事件）", file=sys.stderr)
            raise
        finally:
            await page.close()
            await context.close()
            await browser.close()

    print("已验证目录负载入口、成员筛选、未完成与近期到期统计、任务详情改派及状态更新后的即时与持久化变化。")


def main() -> int:
    if not (ROOT / "node_modules" / "vite").is_dir():
        print("请先在仓库根目录运行 npm ci", file=sys.stderr)
        return 1

    temp_root = Path(os.environ.get("TMPDIR", ROOT / ".tmp"))
    temp_root.mkdir(parents=True, exist_ok=True)
    run_dir = Path(tempfile.mkdtemp(prefix="assignee-workload-", dir=temp_root))
    api_process: subprocess.Popen[bytes] | None = None
    web_process: subprocess.Popen[bytes] | None = None
    try:
        api_port, web_port = free_port(), free_port()
        api_log, web_log = run_dir / "api.log", run_dir / "vite.log"
        api_env = os.environ.copy()
        api_env["ORGFLOW_DB_PATH"] = str(run_dir / "orgflow.sqlite3")
        python_paths = [str(ROOT)]
        if api_env.get("PYTHONPATH"):
            python_paths.append(api_env["PYTHONPATH"])
        api_env["PYTHONPATH"] = os.pathsep.join(python_paths)
        web_env = os.environ.copy()
        web_env["ORGFLOW_API_TARGET"] = f"http://127.0.0.1:{api_port}"
        with api_log.open("wb") as log_handle:
            api_process = subprocess.Popen(
                [
                    sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1",
                    "--port", str(api_port),
                ],
                cwd=ROOT / "backend",
                env=api_env,
                stdout=log_handle,
                stderr=subprocess.STDOUT,
            )
        api_url = f"http://127.0.0.1:{api_port}"
        wait_for_server(f"{api_url}/api/health", api_process, api_log)
        project_id, task_titles, task_ids = create_example_project(api_url)
        with web_log.open("wb") as log_handle:
            web_process = subprocess.Popen(
                [
                    "npm", "run", "dev", "--", "--host", "127.0.0.1", "--port", str(web_port),
                    "--strictPort",
                ],
                cwd=ROOT,
                env=web_env,
                stdout=log_handle,
                stderr=subprocess.STDOUT,
                start_new_session=(os.name == "posix"),
            )
        frontend_url = f"http://127.0.0.1:{web_port}"
        wait_for_server(frontend_url, web_process, web_log)
        # Warm and verify Vite's API proxy before Chromium's startup probe.
        wait_for_server(f"{frontend_url}/api/health", web_process, web_log)
        asyncio.run(run_browser_flow(frontend_url, api_url, project_id, task_titles, task_ids))
        print(
            "PASS 真实端到端冒烟：FastAPI/SQLite + Vite + Chromium；从成员目录打开负载，按项目和成员筛选，"
            "打开任务详情，改派负责人、完成任务，并验证负载即时更新及刷新持久化。"
        )
        return 0
    except Exception as exc:  # noqa: BLE001 - report startup and real-browser failures
        print(f"成员任务负载浏览器冒烟失败：{exc}", file=sys.stderr)
        if run_dir.exists():
            for log_path in (run_dir / "api.log", run_dir / "vite.log"):
                if log_path.exists():
                    print(f"{log_path.name} 尾部日志：", file=sys.stderr)
                    print("\n".join(log_path.read_text(errors="replace").splitlines()[-40:]), file=sys.stderr)
        return 1
    finally:
        if web_process is not None and web_process.poll() is None and os.name == "posix":
            try:
                os.killpg(web_process.pid, signal.SIGTERM)
                web_process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                os.killpg(web_process.pid, signal.SIGKILL)
                web_process.wait(timeout=5)
        else:
            stop(web_process)
        stop(api_process)
        shutil.rmtree(run_dir, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
