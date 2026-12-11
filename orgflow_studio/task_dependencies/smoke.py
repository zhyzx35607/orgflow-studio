"""在真实 FastAPI 与 Chromium 中验证任务依赖编辑、排序和开始状态。"""

from __future__ import annotations

import asyncio
import os
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import date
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


def create_example_project(api_url: str) -> tuple[str, list[str], list[str]]:
    stamp = time.strftime("%Y%m%d%H%M%S", time.gmtime())
    project_title = f"任务依赖浏览器冒烟项目 {stamp}"
    task_titles = [f"依赖冒烟任务 {stamp}-{index}" for index in range(1, 4)]
    passages = [f"执行 {title}。" for title in task_titles]
    meeting = api_request(api_url, f"/workspaces/{WORKSPACE_ID}/meetings", "POST", {
        "title": project_title,
        "meetingDate": date.today().isoformat(),
        "notes": "\n".join(passages),
        "createdBy": "mem_lin",
    })
    tasks = api_request(api_url, f"/workspaces/{WORKSPACE_ID}/meetings/{meeting['id']}/tasks", "POST", {
        "actorId": "mem_lin",
        "tasks": [
            {
                "title": title,
                "assigneeId": "mem_lin",
                "dueDate": date.today().isoformat(),
                "sourcePassage": passage,
            }
            for title, passage in zip(task_titles, passages, strict=True)
        ],
    })
    return meeting["id"], task_titles, [task["id"] for task in tasks["created"]]


async def run_dependency_flow(frontend_url: str, api_url: str, project_id: str, titles: list[str], task_ids: list[str]) -> None:
    try:
        from playwright.async_api import async_playwright, expect
    except ImportError as exc:
        raise RuntimeError("请使用包含 examples/team_time_off/requirements.txt 的 Python 环境。") from exc

    browser_path = Path(os.environ.get("PLAYWRIGHT_BROWSERS_PATH", ROOT / ".tmp" / "playwright-browsers")).resolve()
    if not browser_path.is_relative_to(ROOT.resolve()):
        raise RuntimeError(f"Playwright 浏览器目录须位于工作区内：{browser_path}")
    os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(browser_path)

    async with async_playwright() as playwright:
        try:
            browser = await playwright.chromium.launch(headless=True, args=["--no-sandbox"])
        except Exception as exc:
            raise RuntimeError("未找到 Chromium，请在工作区 .tmp/playwright-browsers 下安装 Chromium。") from exc
        context = await browser.new_context()
        page = await context.new_page()
        page.set_default_timeout(60_000)
        page.set_default_navigation_timeout(60_000)
        try:
            await page.goto(frontend_url, wait_until="domcontentloaded")
            await page.locator(".app-shell").wait_for()
            gateway = page.locator(".gateway-switch select")
            if await gateway.input_value() != "fastapi":
                async with page.expect_response(
                    lambda response: response.url.endswith("/workspaces/ws_nebula/snapshot"),
                    timeout=15_000,
                ) as snapshot_response:
                    await gateway.select_option("fastapi")
                if (await snapshot_response.value).status != 200:
                    raise RuntimeError("切换 FastAPI 网关失败。")

            await page.get_by_role("button", name="会议纪要行动项").click()
            await page.get_by_role("button", name="项目任务列表").click()
            await page.get_by_label("筛选项目").select_option(project_id)
            rows = page.get_by_test_id("project-task")
            await rows.nth(2).wait_for()
            if await rows.count() != 3:
                raise RuntimeError("冒烟项目应恰有三条任务。")

            async def save_dependencies(title: str, dependencies: list[str]) -> Any:
                row = page.locator(f"#project-task-{task_ids[titles.index(title)]}")
                await row.get_by_role("button", name="编辑任务").click()
                await row.get_by_label("前置任务").select_option(dependencies)
                await row.get_by_role("button", name="保存任务").click()
                await row.locator(".meeting-task-edit").wait_for(state="detached")
                return row

            # 先建立两条前置关系，再把第一条任务改为依赖第二条，组成三层链。
            await save_dependencies(titles[0], [task_ids[2]])
            await save_dependencies(titles[1], [task_ids[2]])
            first = await save_dependencies(titles[0], [task_ids[1]])
            await expect(first).to_contain_text(f"前置任务：{titles[1]}")
            await expect(first.get_by_test_id("task-readiness")).to_have_text("阻塞中，等待前置任务")
            second = page.locator(f"#project-task-{task_ids[1]}")
            third = page.locator(f"#project-task-{task_ids[2]}")
            await expect(second.get_by_test_id("task-readiness")).to_have_text("阻塞中，等待前置任务")
            await expect(third.get_by_test_id("task-readiness")).to_have_text("可开始")

            await page.get_by_role("button", name="依赖顺序").click()
            expected_order = [titles[2], titles[1], titles[0]]
            await expect(rows.locator(".meeting-task-title")).to_have_text(expected_order)

            stored = {task["id"]: task for task in api_request(api_url, f"/workspaces/{WORKSPACE_ID}/tasks")}
            if [stored[task_id]["dependsOnTaskIds"] for task_id in task_ids] != [
                [task_ids[1]], [task_ids[2]], [],
            ]:
                raise RuntimeError("前置关系没有持久化到后端。")

            # Reopen while the chain is unfinished to verify persisted readiness.
            await page.reload(wait_until="domcontentloaded")
            await page.locator(".app-shell").wait_for()
            await page.get_by_role("button", name="会议纪要行动项").click()
            await page.get_by_role("button", name="项目任务列表").click()
            await page.get_by_label("筛选项目").select_option(project_id)
            await page.get_by_role("button", name="依赖顺序").click()
            rows = page.get_by_test_id("project-task")
            await rows.nth(2).wait_for()
            await expect(rows.locator(".meeting-task-title")).to_have_text(expected_order)
            reloaded_first = page.locator(f"#project-task-{task_ids[0]}")
            reloaded_second = page.locator(f"#project-task-{task_ids[1]}")
            reloaded_third = page.locator(f"#project-task-{task_ids[2]}")
            await expect(reloaded_first).to_contain_text(f"前置任务：{titles[1]}")
            await expect(reloaded_first.get_by_test_id("task-readiness")).to_have_text(
                "阻塞中，等待前置任务",
            )
            await expect(reloaded_second.get_by_test_id("task-readiness")).to_have_text(
                "阻塞中，等待前置任务",
            )
            await expect(reloaded_third.get_by_test_id("task-readiness")).to_have_text("可开始")
            await expect(page.get_by_role("button", name="依赖顺序")).to_have_attribute(
                "aria-pressed", "true",
            )

            # Remove the prerequisite from the task editor, verify it becomes
            # startable, then restore the chain for the remaining checks.
            await reloaded_first.get_by_role("button", name="编辑任务").click()
            first_editor = reloaded_first.locator(".meeting-task-edit")
            await first_editor.get_by_role(
                "button", name=f"移除前置任务 {titles[1]}",
            ).click()
            await first_editor.get_by_role("button", name="保存任务").click()
            await first_editor.wait_for(state="detached")
            await expect(reloaded_first.get_by_test_id("task-readiness")).to_have_text("可开始")
            stored = {task["id"]: task for task in api_request(api_url, f"/workspaces/{WORKSPACE_ID}/tasks")}
            if stored[task_ids[0]]["dependsOnTaskIds"]:
                raise RuntimeError("移除前置任务后，后端仍保留依赖关系。")

            reloaded_first = await save_dependencies(titles[0], [task_ids[1]])
            await expect(reloaded_first.get_by_test_id("task-readiness")).to_have_text(
                "阻塞中，等待前置任务",
            )
            stored = {task["id"]: task for task in api_request(api_url, f"/workspaces/{WORKSPACE_ID}/tasks")}
            if stored[task_ids[0]]["dependsOnTaskIds"] != [task_ids[1]]:
                raise RuntimeError("重新添加前置任务后，后端没有恢复依赖关系。")

            list_predecessor_link = reloaded_first.get_by_role(
                "button", name=f"{titles[1]} · 未完成",
            )
            await list_predecessor_link.click()
            await expect(reloaded_second.get_by_role(
                "button", name="收起实际用时",
            )).to_be_visible()

            # Open the real calendar and verify the blocked task's visible
            # marker and predecessor navigation.
            await page.get_by_role("button", name="项目日历").click()
            await page.get_by_role("region", name="项目日历").wait_for()
            await page.get_by_label("按项目筛选").select_option(project_id)
            blocked_unscheduled = page.get_by_test_id("timeline-unscheduled-task").filter(
                has_text=titles[0],
            )
            await blocked_unscheduled.get_by_role("button", name=titles[0]).click()
            blocked_bar = page.get_by_test_id("timeline-task-bar").filter(has_text=titles[0])
            await blocked_bar.wait_for()
            if "blocked" not in (await blocked_bar.get_attribute("class") or "").split():
                raise RuntimeError("日历排期条没有显示阻塞样式。")
            blocked_aria_label = await blocked_bar.get_attribute("aria-label") or ""
            if "阻塞中，等待前置任务完成" not in blocked_aria_label:
                raise RuntimeError("日历排期条没有显示阻塞状态。")
            blocked_row = blocked_bar.locator("xpath=..")
            await expect(blocked_row.get_by_text("阻塞中", exact=True)).to_be_visible()
            await blocked_row.get_by_role("button", name=f"前置：{titles[1]}").click()
            await expect(page.get_by_role("heading", name=titles[1], exact=True)).to_be_visible()

            await page.get_by_role("button", name="会议纪要行动项").click()
            await page.get_by_role("button", name="项目任务列表").click()
            await page.get_by_label("筛选项目").select_option(project_id)
            rows = page.get_by_test_id("project-task")
            await rows.nth(2).wait_for()
            reloaded_first = page.locator(f"#project-task-{task_ids[0]}")
            reloaded_second = page.locator(f"#project-task-{task_ids[1]}")
            reloaded_third = page.locator(f"#project-task-{task_ids[2]}")
            await expect(reloaded_first.get_by_test_id("task-readiness")).to_have_text(
                "阻塞中，等待前置任务",
            )
            await reloaded_third.get_by_role("button", name="标记为已完成").click()
            await expect(reloaded_second.get_by_test_id("task-readiness")).to_have_text("可开始")
            await reloaded_second.get_by_role("button", name="标记为已完成").click()
            await expect(reloaded_first.get_by_test_id("task-readiness")).to_have_text("可开始")

            await page.get_by_role("button", name="项目日历").click()
            await page.get_by_role("region", name="项目日历").wait_for()
            await page.get_by_label("按项目筛选").select_option(project_id)
            unblocked_bar = page.get_by_test_id("timeline-task-bar").filter(has_text=titles[0])
            await unblocked_bar.wait_for()
            if "blocked" in (await unblocked_bar.get_attribute("class") or "").split():
                raise RuntimeError("完成前置任务后，日历排期条仍显示阻塞样式。")
            unblocked_aria_label = await unblocked_bar.get_attribute("aria-label") or ""
            if "阻塞中" in unblocked_aria_label:
                raise RuntimeError("完成前置任务后，日历排期条仍显示阻塞状态。")
            await expect(unblocked_bar.locator("xpath=..").locator(".timeline-task-blocking")).to_have_count(0)
            await unblocked_bar.click()
            await expect(page.get_by_text("开始条件：可开始", exact=True)).to_be_visible()
        finally:
            await page.close()
            await context.close()
            await browser.close()

    print("实测通过：编辑器可移除并恢复前置关系；项目任务列表与日历均显示阻塞状态，前置任务入口可打开任务；完成前置任务后，列表变为可开始，日历阻塞样式、文字和标记均消失。")


def main() -> int:
    if not (ROOT / "node_modules" / "vite").is_dir():
        print("请先在仓库根目录运行 npm ci", file=sys.stderr)
        return 1

    temp_root = ROOT / ".tmp"
    temp_root.mkdir(exist_ok=True)
    run_dir = Path(tempfile.mkdtemp(prefix="task-dependencies-", dir=temp_root))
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
                [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(api_port)],
                cwd=ROOT / "backend", env=api_env, stdout=log_handle, stderr=subprocess.STDOUT,
            )
        api_url = f"http://127.0.0.1:{api_port}"
        wait_for_server(f"{api_url}/api/health", api_process, api_log)
        project_id, titles, task_ids = create_example_project(api_url)
        with web_log.open("wb") as log_handle:
            web_process = subprocess.Popen(
                [
                    "node",
                    str(ROOT / "node_modules" / "vite" / "bin" / "vite.js"),
                    "--host",
                    "127.0.0.1",
                    "--port",
                    str(web_port),
                    "--strictPort",
                ],
                cwd=ROOT, env=web_env, stdout=log_handle, stderr=subprocess.STDOUT,
            )
        frontend_url = f"http://127.0.0.1:{web_port}"
        wait_for_server(frontend_url, web_process, web_log)
        asyncio.run(run_dependency_flow(frontend_url, api_url, project_id, titles, task_ids))
        return 0
    except Exception as exc:  # noqa: BLE001 - surface startup and browser failures as smoke results
        print(f"项目任务依赖浏览器冒烟失败：{exc}", file=sys.stderr)
        return 1
    finally:
        stop(web_process)
        stop(api_process)
        shutil.rmtree(run_dir, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
