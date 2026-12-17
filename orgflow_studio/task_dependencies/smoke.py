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
    project_title = f"任务依赖浏览器冒烟项目 {stamp}"
    task_titles = ["设计", "开发", "验收"]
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

    browser_path = Path(
        os.environ.get("PLAYWRIGHT_BROWSERS_PATH", ROOT / ".tmp" / "playwright-browsers")
    ).expanduser().resolve()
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
                "未找到可用 Chromium。请将 PLAYWRIGHT_BROWSERS_PATH 指向已安装的浏览器缓存："
                f"{browser_path}。此冒烟不会下载浏览器。"
            ) from exc
        context = await browser.new_context()
        page = await context.new_page()
        browser_diagnostics: list[str] = []
        page.on("console", lambda message: browser_diagnostics.append(
            f"console.{message.type}: {message.text}"
        ))
        page.on("pageerror", lambda error: browser_diagnostics.append(f"pageerror: {error}"))
        page.on("requestfailed", lambda request: browser_diagnostics.append(
            f"requestfailed: {request.method} {request.url} ({request.failure})"
        ))
        page.on("response", lambda response: browser_diagnostics.append(
            f"response.{response.status}: {response.request.method} {response.url}"
        ) if response.status >= 400 else None)
        page.set_default_timeout(60_000)
        page.set_default_navigation_timeout(60_000)
        try:
            await page.goto(frontend_url, wait_until="commit")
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

            # 建立设计 → 开发 → 验收的依赖链。
            design = page.locator(f"#project-task-{task_ids[0]}")
            development = await save_dependencies(titles[1], [task_ids[0]])
            acceptance = await save_dependencies(titles[2], [task_ids[1]])
            await expect(design.get_by_test_id("task-readiness")).to_have_text("可开始")
            await expect(development).to_contain_text(f"前置任务：{titles[0]}")
            await expect(development.get_by_test_id("task-readiness")).to_have_text("阻塞中，等待前置任务")
            await expect(acceptance).to_contain_text(f"前置任务：{titles[1]}")
            await expect(acceptance.get_by_test_id("task-readiness")).to_have_text("阻塞中，等待前置任务")

            readiness_filter = page.get_by_label("按开始状态筛选")
            await readiness_filter.select_option("waiting")
            await expect(rows.locator(".meeting-task-title")).to_have_text(titles[1:])
            await readiness_filter.select_option("ready")
            await expect(rows.locator(".meeting-task-title")).to_have_text([titles[0]])
            await readiness_filter.select_option("all")

            await page.get_by_role("button", name="依赖顺序").click()
            expected_order = titles
            await expect(rows.locator(".meeting-task-title")).to_have_text(expected_order)

            stored = {task["id"]: task for task in api_request(api_url, f"/workspaces/{WORKSPACE_ID}/tasks")}
            if [stored[task_id]["dependsOnTaskIds"] for task_id in task_ids] != [
                [], [task_ids[0]], [task_ids[1]],
            ]:
                raise RuntimeError("前置关系没有持久化到后端。")
            if [stored[task_id]["status"] for task_id in task_ids] != ["open"] * 3:
                raise RuntimeError("配置前置关系时不应自动修改任务进度。")

            # Reopen while the chain is unfinished to verify persisted readiness.
            await page.reload(wait_until="commit")
            await page.locator(".app-shell").wait_for()
            await page.get_by_role("button", name="会议纪要行动项").click()
            await page.get_by_role("button", name="项目任务列表").click()
            await page.get_by_label("筛选项目").select_option(project_id)
            await page.get_by_role("button", name="依赖顺序").click()
            rows = page.get_by_test_id("project-task")
            await rows.nth(2).wait_for()
            await expect(rows.locator(".meeting-task-title")).to_have_text(expected_order)
            reloaded_design = page.locator(f"#project-task-{task_ids[0]}")
            reloaded_development = page.locator(f"#project-task-{task_ids[1]}")
            reloaded_acceptance = page.locator(f"#project-task-{task_ids[2]}")
            await expect(reloaded_development).to_contain_text(f"前置任务：{titles[0]}")
            await expect(reloaded_design.get_by_test_id("task-readiness")).to_have_text("可开始")
            await expect(reloaded_development.get_by_test_id("task-readiness")).to_have_text(
                "阻塞中，等待前置任务",
            )
            await expect(reloaded_acceptance.get_by_test_id("task-readiness")).to_have_text(
                "阻塞中，等待前置任务",
            )
            await expect(page.get_by_role("button", name="依赖顺序")).to_have_attribute(
                "aria-pressed", "true",
            )

            # Remove the development prerequisite, verify readiness, then restore the chain.
            await reloaded_development.get_by_role("button", name="编辑任务").click()
            development_editor = reloaded_development.locator(".meeting-task-edit")
            await development_editor.get_by_role(
                "button", name=f"移除前置任务 {titles[0]}",
            ).click()
            await development_editor.get_by_role("button", name="保存任务").click()
            await development_editor.wait_for(state="detached")
            await expect(reloaded_development.get_by_test_id("task-readiness")).to_have_text("可开始")
            stored = {task["id"]: task for task in api_request(api_url, f"/workspaces/{WORKSPACE_ID}/tasks")}
            if stored[task_ids[1]]["dependsOnTaskIds"]:
                raise RuntimeError("移除前置任务后，后端仍保留依赖关系。")

            reloaded_development = await save_dependencies(titles[1], [task_ids[0]])
            await expect(reloaded_development.get_by_test_id("task-readiness")).to_have_text(
                "阻塞中，等待前置任务",
            )
            stored = {task["id"]: task for task in api_request(api_url, f"/workspaces/{WORKSPACE_ID}/tasks")}
            if stored[task_ids[1]]["dependsOnTaskIds"] != [task_ids[0]]:
                raise RuntimeError("重新添加前置任务后，后端没有恢复依赖关系。")

            list_predecessor_link = reloaded_development.get_by_role(
                "button", name=f"{titles[0]} · 未完成",
            )
            await list_predecessor_link.click()
            await expect(reloaded_design.get_by_role(
                "button", name="收起实际用时",
            )).to_be_visible()

            # 日历中验证开发任务的阻塞标记和前置任务跳转。
            await page.get_by_role("button", name="项目日历").click()
            await page.get_by_role("region", name="项目日历").wait_for()
            await page.get_by_label("按项目筛选").select_option(project_id)
            blocked_unscheduled = page.get_by_role(
                "group",
                name=f"未排期任务：{titles[1]}，阻塞中",
                exact=True,
            )
            await blocked_unscheduled.get_by_role("button", name=titles[1], exact=True).click()
            blocked_bar = page.get_by_test_id("timeline-task-bar").filter(has_text=titles[1])
            await blocked_bar.wait_for()
            if "blocked" not in (await blocked_bar.get_attribute("class") or "").split():
                raise RuntimeError("日历排期条没有显示阻塞样式。")
            blocked_aria_label = await blocked_bar.get_attribute("aria-label") or ""
            if "阻塞中，等待前置任务完成" not in blocked_aria_label:
                raise RuntimeError("日历排期条没有显示阻塞状态。")
            blocked_row = blocked_bar.locator("xpath=..")
            await expect(blocked_row.get_by_text("阻塞中", exact=True)).to_be_visible()
            await blocked_row.get_by_role("button", name=f"前置：{titles[0]}").click()
            await expect(page.get_by_role("heading", name=titles[0], exact=True)).to_be_visible()

            await page.get_by_role("button", name="会议纪要行动项").click()
            await page.get_by_role("button", name="项目任务列表").click()
            await page.get_by_label("筛选项目").select_option(project_id)
            rows = page.get_by_test_id("project-task")
            await rows.nth(2).wait_for()
            reloaded_design = page.locator(f"#project-task-{task_ids[0]}")
            reloaded_development = page.locator(f"#project-task-{task_ids[1]}")
            reloaded_acceptance = page.locator(f"#project-task-{task_ids[2]}")
            await reloaded_design.get_by_role("button", name="标记为已完成").click()
            await expect(reloaded_design.get_by_test_id("task-readiness")).to_have_text("已完成")
            await expect(reloaded_development.get_by_test_id("task-readiness")).to_have_text("可开始")
            await expect(reloaded_acceptance.get_by_test_id("task-readiness")).to_have_text(
                "阻塞中，等待前置任务",
            )
            await expect(reloaded_development).to_contain_text("状态：进行中")
            stored = {task["id"]: task for task in api_request(api_url, f"/workspaces/{WORKSPACE_ID}/tasks")}
            if [stored[task_id]["status"] for task_id in task_ids] != ["completed", "open", "open"]:
                raise RuntimeError("完成设计后，后续任务状态不应被自动修改。")

            await page.reload(wait_until="commit")
            await page.locator(".app-shell").wait_for()
            await page.get_by_role("button", name="会议纪要行动项").click()
            await page.get_by_role("button", name="项目任务列表").click()
            await page.get_by_label("筛选项目").select_option(project_id)
            rows = page.get_by_test_id("project-task")
            await rows.nth(2).wait_for()
            reloaded_development = page.locator(f"#project-task-{task_ids[1]}")
            reloaded_acceptance = page.locator(f"#project-task-{task_ids[2]}")
            await expect(reloaded_development.get_by_test_id("task-readiness")).to_have_text("可开始")
            await expect(reloaded_acceptance.get_by_test_id("task-readiness")).to_have_text(
                "阻塞中，等待前置任务",
            )
            await readiness_filter.select_option("waiting")
            await expect(rows.locator(".meeting-task-title")).to_have_text([titles[2]])
            await readiness_filter.select_option("ready")
            await expect(rows.locator(".meeting-task-title")).to_have_text([titles[1]])
            await readiness_filter.select_option("all")

            await page.get_by_role("button", name="项目日历").click()
            await page.get_by_role("region", name="项目日历").wait_for()
            await page.get_by_label("按项目筛选").select_option(project_id)
            unblocked_bar = page.get_by_test_id("timeline-task-bar").filter(has_text=titles[1])
            await unblocked_bar.wait_for()
            if "blocked" in (await unblocked_bar.get_attribute("class") or "").split():
                raise RuntimeError("完成前置任务后，日历排期条仍显示阻塞样式。")
            unblocked_aria_label = await unblocked_bar.get_attribute("aria-label") or ""
            if "阻塞中" in unblocked_aria_label:
                raise RuntimeError("完成前置任务后，日历排期条仍显示阻塞状态。")
            await expect(unblocked_bar.locator("xpath=..").locator(".timeline-task-blocking")).to_have_count(0)
            await unblocked_bar.click()
            await expect(page.get_by_text("开始条件：可开始", exact=True)).to_be_visible()
        except Exception:
            state = await page.evaluate("""() => ({
              url: location.href,
              title: document.title,
              body: document.body.innerText.slice(0, 500),
              root: document.querySelector('#root')?.innerHTML.slice(0, 500),
            })""")
            print(f"Chromium 页面状态：{state}", file=sys.stderr)
            print("Chromium 浏览器诊断日志：", file=sys.stderr)
            print("\n".join(browser_diagnostics) or "（无浏览器诊断事件）", file=sys.stderr)
            raise
        finally:
            await page.close()
            await context.close()
            await browser.close()

    print("实测通过：设计、开发、验收依赖链已持久化；初始仅设计可开始；完成设计后，开发可开始且验收仍等待前置任务，筛选结果随状态更新。")


async def verify_restarted_state(frontend_url: str, api_url: str, project_id: str, task_ids: list[str]) -> None:
    try:
        from playwright.async_api import async_playwright, expect
    except ImportError as exc:
        raise RuntimeError("请使用包含 examples/team_time_off/requirements.txt 的 Python 环境。") from exc

    tasks = {task["id"]: task for task in api_request(api_url, f"/workspaces/{WORKSPACE_ID}/tasks")}
    if [tasks[task_id]["dependsOnTaskIds"] for task_id in task_ids] != [
        [], [task_ids[0]], [task_ids[1]],
    ]:
        raise RuntimeError("重启后，设计到开发到验收的依赖关系没有恢复。")
    if [tasks[task_id]["status"] for task_id in task_ids] != ["completed", "open", "open"]:
        raise RuntimeError("重启后，任务进度没有从本地数据库恢复。")

    browser_path = Path(
        os.environ.get("PLAYWRIGHT_BROWSERS_PATH", ROOT / ".tmp" / "playwright-browsers")
    ).expanduser().resolve()
    os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(browser_path)

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(
            executable_path=str(chromium_executable(playwright, browser_path)),
            headless=True,
            args=["--no-sandbox"],
        )
        context = await browser.new_context()
        page = await context.new_page()
        page.set_default_timeout(60_000)
        try:
            await page.goto(frontend_url, wait_until="commit")
            await page.locator(".app-shell").wait_for()
            gateway = page.locator(".gateway-switch select")
            if await gateway.input_value() != "fastapi":
                async with page.expect_response(
                    lambda response: response.url.endswith("/workspaces/ws_nebula/snapshot"),
                    timeout=15_000,
                ) as snapshot_response:
                    await gateway.select_option("fastapi")
                if (await snapshot_response.value).status != 200:
                    raise RuntimeError("重启后切换 FastAPI 网关失败。")

            await page.get_by_role("button", name="会议纪要行动项").click()
            await page.get_by_role("button", name="项目任务列表").click()
            await page.get_by_label("筛选项目").select_option(project_id)
            rows = page.get_by_test_id("project-task")
            await rows.nth(2).wait_for()
            development = page.locator(f"#project-task-{task_ids[1]}")
            acceptance = page.locator(f"#project-task-{task_ids[2]}")
            await expect(development.get_by_test_id("task-readiness")).to_have_text("可开始")
            await expect(acceptance.get_by_test_id("task-readiness")).to_have_text(
                "阻塞中，等待前置任务",
            )
            await expect(development).to_contain_text("状态：进行中")
            readiness_filter = page.get_by_label("按开始状态筛选")
            await readiness_filter.select_option("waiting")
            await expect(rows.locator(".meeting-task-title")).to_have_text(["验收"])
            await readiness_filter.select_option("ready")
            await expect(rows.locator(".meeting-task-title")).to_have_text(["开发"])
            await page.reload(wait_until="commit")
            await page.locator(".app-shell").wait_for()
            await page.get_by_role("button", name="会议纪要行动项").click()
            await page.get_by_role("button", name="项目任务列表").click()
            await page.get_by_label("筛选项目").select_option(project_id)
            development = page.locator(f"#project-task-{task_ids[1]}")
            await expect(development.get_by_test_id("task-readiness")).to_have_text("可开始")
        finally:
            await page.close()
            await context.close()
            await browser.close()

    print("实测通过：重启 FastAPI 并复用同一 SQLite 文件后，依赖关系、任务状态和列表筛选结果均已恢复。")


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
        api_command = [
            sys.executable,
            "-m",
            "uvicorn",
            "app.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(api_port),
        ]
        with api_log.open("wb") as log_handle:
            api_process = subprocess.Popen(
                api_command,
                cwd=ROOT / "backend",
                env=api_env,
                stdout=log_handle,
                stderr=subprocess.STDOUT,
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
        stop(api_process)
        api_process = None
        with api_log.open("wb") as log_handle:
            api_process = subprocess.Popen(
                api_command,
                cwd=ROOT / "backend",
                env=api_env,
                stdout=log_handle,
                stderr=subprocess.STDOUT,
            )
        wait_for_server(f"{api_url}/api/health", api_process, api_log)
        asyncio.run(verify_restarted_state(frontend_url, api_url, project_id, task_ids))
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
