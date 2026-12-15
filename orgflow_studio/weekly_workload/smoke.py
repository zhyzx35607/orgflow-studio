"""通过 FastAPI、Vite 和 Chromium 验证成员周负载与任务改派、改期。"""

from __future__ import annotations

import asyncio
import os
import shutil
import signal
import sqlite3
import subprocess
import sys
import tempfile
import time
from datetime import date, timedelta
from pathlib import Path

from orgflow_studio.task_timeline.smoke import (
    api_request,
    free_port,
    stop,
    wait_for_server,
)

ROOT = Path(__file__).resolve().parents[2]
WORKSPACE_ID = "ws_nebula"


def create_example_project(api_url: str, database_path: Path) -> tuple[str, dict[str, str], dict[str, str]]:
    stamp = time.strftime("%Y%m%d%H%M%S", time.gmtime())
    project_title = f"成员周负载冒烟项目 {stamp}"
    titles = {
        "reassign": f"周负载改派任务 {stamp}",
        "reschedule": f"周负载改期任务 {stamp}",
        "next_week": f"周负载下周任务 {stamp}",
        "zhou": f"周负载周牧野任务 {stamp}",
        "unassigned": f"周负载未分配任务 {stamp}",
    }
    week_start = date.today() - timedelta(days=date.today().weekday())
    week_end = week_start + timedelta(days=6)
    next_week_start = week_end + timedelta(days=1)
    due_dates = {
        "reassign": week_end.isoformat(),
        "reschedule": week_end.isoformat(),
        "next_week": (next_week_start + timedelta(days=3)).isoformat(),
        "zhou": week_end.isoformat(),
        "unassigned": week_end.isoformat(),
    }
    passages = {key: f"推进 {title}。" for key, title in titles.items()}
    meeting = api_request(api_url, f"/workspaces/{WORKSPACE_ID}/meetings", "POST", {
        "title": project_title,
        "meetingDate": date.today().isoformat(),
        "notes": "\n".join(passages.values()),
        "createdBy": "mem_lin",
    })
    assignments = {
        "reassign": "mem_lin",
        "reschedule": "mem_lin",
        "next_week": "mem_lin",
        "zhou": "mem_zhou",
        "unassigned": "mem_lin",
    }
    created = api_request(api_url, f"/workspaces/{WORKSPACE_ID}/meetings/{meeting['id']}/tasks", "POST", {
        "actorId": "mem_lin",
        "tasks": [
            {
                "title": titles[key],
                "assigneeId": assignments[key],
                "dueDate": due_dates[key],
                "sourcePassage": passages[key],
            }
            for key in titles
        ],
    })
    task_ids = {key: task["id"] for key, task in zip(titles, created["created"], strict=True)}

    # 项目任务创建 API 要求负责人。保留真实 API 创建过程，再为冒烟场景清空一条负责人。
    with sqlite3.connect(database_path) as connection:
        connection.execute(
            "UPDATE project_tasks SET assignee_id = '', assignee_name = '' WHERE workspace_id = ? AND id = ?",
            (WORKSPACE_ID, task_ids["unassigned"]),
        )

    return meeting["id"], task_ids, titles


async def run_browser_flow(
    frontend_url: str,
    api_url: str,
    project_id: str,
    task_ids: dict[str, str],
    titles: dict[str, str],
) -> None:
    try:
        from playwright.async_api import async_playwright, expect
    except ImportError as exc:
        raise RuntimeError(
            "请在当前 Python 环境安装 examples/team_time_off/requirements.txt 中的 Playwright。"
        ) from exc

    browser_path = Path(
        os.environ.get("PLAYWRIGHT_BROWSERS_PATH", ROOT / ".tmp" / "playwright-browsers")
    ).resolve()
    os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(browser_path)

    async with async_playwright() as playwright:
        try:
            browser = await playwright.chromium.launch(headless=True, args=["--no-sandbox"])
        except Exception as exc:
            raise RuntimeError(
                "未找到可用 Chromium。请运行 `python -m playwright install chromium`，"
                "或将 PLAYWRIGHT_BROWSERS_PATH 指向已安装的浏览器缓存。"
            ) from exc

        context = await browser.new_context()
        page = await context.new_page()
        page.set_default_timeout(60_000)
        page.set_default_navigation_timeout(60_000)
        diagnostics: list[str] = []
        page.on("console", lambda message: diagnostics.append(f"console.{message.type}: {message.text}")
                if message.type == "error" else None)
        page.on("pageerror", lambda error: diagnostics.append(f"pageerror: {error}"))
        page.on("requestfailed", lambda request: diagnostics.append(
            f"requestfailed: {request.method} {request.url} ({request.failure})"
        ))
        page.on("response", lambda response: diagnostics.append(
            f"response.{response.status}: {response.request.method} {response.url}"
        ) if response.status >= 400 else None)

        async def workload_member(member_name: str):
            return page.get_by_test_id("weekly-workload-member").filter(has_text=member_name)

        async def open_task(task_id: str, title: str):
            await page.get_by_role("button", name=f"打开任务详情：{title}").click()
            task_row = page.locator(f"#project-task-{task_id}")
            await task_row.wait_for()
            await task_row.get_by_role("button", name="编辑任务").click()
            return task_row

        try:
            await page.goto(frontend_url, wait_until="domcontentloaded")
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

            await page.get_by_role("button", name="成员周负载").click()
            await page.get_by_label("按项目筛选").select_option(project_id)
            lin = await workload_member("林知夏")
            zhou = await workload_member("周牧野")
            await expect(lin).to_have_count(1)
            await expect(zhou).to_have_count(1)
            await expect(lin).to_contain_text("本周 2 项待办")
            await expect(lin).to_contain_text("本周截止 2 项")
            await expect(zhou).to_contain_text("本周 1 项待办")
            await expect(zhou).to_contain_text("本周截止 1 项")
            unassigned = page.get_by_test_id("weekly-workload-unassigned")
            await expect(unassigned).to_contain_text(titles["unassigned"])

            await page.get_by_role("button", name="下一周").click()
            await expect(lin).to_contain_text("本周 1 项待办")
            await expect(lin).to_contain_text(titles["next_week"])
            await page.get_by_role("button", name="上一周").click()
            await expect(lin).to_contain_text("本周 2 项待办")

            task_row = await open_task(task_ids["reassign"], titles["reassign"])
            await task_row.get_by_label("任务负责人").select_option("mem_zhou")
            async with page.expect_response(
                lambda response: response.request.method == "PATCH"
                and response.url.endswith(f"/workspaces/{WORKSPACE_ID}/tasks/{task_ids['reassign']}"),
            ) as reassignment_response:
                await task_row.get_by_role("button", name="保存任务").click()
            if (await reassignment_response.value).status != 200:
                raise RuntimeError("从周负载打开任务详情后改派负责人失败。")

            await page.get_by_role("button", name="返回成员周负载查看最新统计").click()
            await expect(page.get_by_label("按项目筛选")).to_have_value(project_id)
            lin = await workload_member("林知夏")
            zhou = await workload_member("周牧野")
            await expect(lin).to_contain_text("本周 1 项待办")
            await expect(zhou).to_contain_text("本周 2 项待办")
            await expect(zhou).to_contain_text(titles["reassign"])

            task_row = await open_task(task_ids["reschedule"], titles["reschedule"])
            next_week_date = (date.today() - timedelta(days=date.today().weekday()) + timedelta(days=9)).isoformat()
            await task_row.get_by_label("任务截止日期").fill(next_week_date)
            async with page.expect_response(
                lambda response: response.request.method == "PATCH"
                and response.url.endswith(f"/workspaces/{WORKSPACE_ID}/tasks/{task_ids['reschedule']}"),
            ) as reschedule_response:
                await task_row.get_by_role("button", name="保存任务").click()
            if (await reschedule_response.value).status != 200:
                raise RuntimeError("从周负载打开任务详情后修改截止日期失败。")

            await page.get_by_role("button", name="返回成员周负载查看最新统计").click()
            await expect(page.get_by_label("按项目筛选")).to_have_value(project_id)
            lin = await workload_member("林知夏")
            await expect(lin).to_contain_text("本周 0 项待办")
            await page.get_by_role("button", name="下一周").click()
            await expect(lin).to_contain_text("本周 2 项待办")
            await expect(lin).to_contain_text(titles["reschedule"])

            stored_tasks = {
                task["id"]: task
                for task in api_request(api_url, f"/workspaces/{WORKSPACE_ID}/tasks")
            }
            if stored_tasks[task_ids["reassign"]]["assigneeId"] != "mem_zhou":
                raise RuntimeError("改派后的负责人没有持久化到后端。")
            if stored_tasks[task_ids["reschedule"]]["dueDate"] != next_week_date:
                raise RuntimeError("修改后的截止日期没有持久化到后端。")

            await page.reload(wait_until="domcontentloaded")
            await page.locator(".app-shell").wait_for()
            await page.get_by_role("button", name="成员周负载").click()
            await page.get_by_label("按项目筛选").select_option(project_id)
            await page.get_by_role("button", name="下一周").click()
            lin = await workload_member("林知夏")
            await expect(lin).to_contain_text("本周 2 项待办")
            await expect(lin).to_contain_text(titles["reschedule"])
        except Exception:
            print("Chromium 浏览器诊断日志：", file=sys.stderr)
            print("\n".join(diagnostics) or "（无浏览器诊断事件）", file=sys.stderr)
            raise
        finally:
            await page.close()
            await context.close()
            await browser.close()

    print("已验证成员周负载、周次切换、未分配任务、负责人改派、截止日期调整与刷新后的持久化结果。")


def main() -> int:
    if not (ROOT / "node_modules" / "vite").is_dir():
        print("请先在仓库根目录运行 npm ci", file=sys.stderr)
        return 1

    temp_root = Path(os.environ.get("TMPDIR", ROOT / ".tmp"))
    temp_root.mkdir(parents=True, exist_ok=True)
    run_dir = Path(tempfile.mkdtemp(prefix="weekly-workload-", dir=temp_root))
    api_process: subprocess.Popen[bytes] | None = None
    web_process: subprocess.Popen[bytes] | None = None
    try:
        api_port, web_port = free_port(), free_port()
        api_log, web_log = run_dir / "api.log", run_dir / "vite.log"
        database_path = run_dir / "orgflow.sqlite3"
        api_env = os.environ.copy()
        api_env["ORGFLOW_DB_PATH"] = str(database_path)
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
        project_id, task_ids, titles = create_example_project(api_url, database_path)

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
        wait_for_server(f"{frontend_url}/api/health", web_process, web_log)
        asyncio.run(run_browser_flow(frontend_url, api_url, project_id, task_ids, titles))
        print(
            "PASS 真实端到端冒烟：FastAPI/SQLite + Vite + Chromium；按周查看多成员负载，"
            "改派负责人和截止日期并验证统计与刷新结果。"
        )
        return 0
    except Exception as exc:  # noqa: BLE001 - report startup and real-browser failures
        print(f"成员周负载浏览器冒烟失败：{exc}", file=sys.stderr)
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
