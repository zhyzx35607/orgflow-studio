"""通过真实 FastAPI、Vite 和 Chromium 验证任务截止日历。"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import signal
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
WORKSPACE_ID = "ws_nebula"
ACTOR_ID = "mem_lin"
TASKS_PATH = f"/api/workspaces/{WORKSPACE_ID}/tasks"


def free_port() -> int:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return int(listener.getsockname()[1])


def wait_for_server(url: str, process: subprocess.Popen[bytes], log_path: Path) -> None:
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        if process.poll() is not None:
            break
        try:
            with urlopen(url, timeout=1):
                return
        except (OSError, URLError):
            time.sleep(0.2)
    raise RuntimeError(f"服务启动失败：{url}\n{log_path.read_text(errors='replace')}")


def stop(process: subprocess.Popen[bytes]) -> None:
    try:
        os.killpg(process.pid, signal.SIGTERM)
    except ProcessLookupError:
        pass
    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        process.wait(timeout=5)


def request_json(url: str, method: str, payload: dict[str, Any]) -> Any:
    request = Request(
        url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method=method,
    )
    try:
        with urlopen(request, timeout=15) as response:
            return json.loads(response.read())
    except HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"{method} {url} 失败：HTTP {exc.code}，{detail}") from exc


def seed_tasks(api_base_url: str, database_path: Path, run_dir: Path) -> dict[str, Any]:
    today = datetime.now(UTC).date()
    passage = f"Smoke task calendar action item {run_dir.name}"
    meeting = request_json(
        f"{api_base_url}/api/workspaces/{WORKSPACE_ID}/meetings",
        "POST",
        {
            "title": f"Smoke task calendar {run_dir.name}",
            "meetingDate": today.isoformat(),
            "notes": passage,
            "createdBy": ACTOR_ID,
        },
    )
    if not meeting.get("id"):
        raise RuntimeError(f"会议创建结果缺少编号：{meeting}")

    task_specs = [
        ("overdue", today - timedelta(days=1)),
        ("upcoming", today + timedelta(days=1)),
        ("completed", today),
        ("undated", today),
    ]
    titles = {key: f"Smoke {key} task {run_dir.name}" for key, _ in task_specs}
    result = request_json(
        f"{api_base_url}/api/workspaces/{WORKSPACE_ID}/meetings/{meeting['id']}/tasks",
        "POST",
        {
            "actorId": ACTOR_ID,
            "tasks": [
                {
                    "title": titles[key],
                    "assigneeId": ACTOR_ID,
                    "dueDate": due_date.isoformat(),
                    "sourcePassage": passage,
                }
                for key, due_date in task_specs
            ],
        },
    )
    created = result.get("created", [])
    if len(created) != len(task_specs):
        raise RuntimeError(f"新建任务数量不正确：{result}")
    tasks_by_key = {key: task for (key, _), task in zip(task_specs, created)}
    for key, due_date in task_specs:
        task = tasks_by_key[key]
        if task.get("title") != titles[key] or task.get("dueDate") != due_date.isoformat():
            raise RuntimeError(f"新建任务内容不正确：{task}")

    completed = tasks_by_key["completed"]
    result = request_json(
        f"{api_base_url}{TASKS_PATH}/{completed['id']}",
        "PATCH",
        {"actorId": ACTOR_ID, "status": "completed"},
    )
    if result.get("status") != "completed":
        raise RuntimeError(f"完成任务失败：{result}")

    undated = tasks_by_key["undated"]
    with sqlite3.connect(database_path) as connection:
        cursor = connection.execute(
            "UPDATE project_tasks SET due_date = NULL WHERE workspace_id = ? AND id = ?",
            (WORKSPACE_ID, undated["id"]),
        )
        if cursor.rowcount != 1:
            raise RuntimeError(f"无法清除未排期任务的截止日期：{undated['id']}")

    tasks_by_key["completed"] = result
    print(
        "已准备 3 条带截止日期的任务（逾期、3 天内到期、已完成）和 1 条无截止日期任务。"
    )
    return tasks_by_key


def format_date(date_value: date) -> str:
    return f"{date_value.year}年{date_value.month}月{date_value.day}日"


async def run_browser_flow(
    frontend_url: str,
    run_dir: Path,
    browser_executable: Path | None,
    tasks: dict[str, Any],
) -> None:
    try:
        from playwright.async_api import Error as PlaywrightError
        from playwright.async_api import async_playwright, expect
    except ImportError as exc:
        raise RuntimeError("请在 Python 虚拟环境安装 examples/team_time_off/requirements.txt。") from exc

    browser_cache = Path(
        os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(Path.home() / ".cache/ms-playwright"))
    ).expanduser()
    console_errors: list[str] = []
    page_errors: list[str] = []
    http_errors: list[str] = []
    expect.set_options(timeout=30_000)

    async with async_playwright() as playwright:
        executable = browser_executable or Path(playwright.chromium.executable_path)
        if not executable.is_file() and browser_executable is None:
            candidates = sorted(browser_cache.glob("chromium-*/chrome-linux*/chrome"), reverse=True)
            candidates += sorted(
                browser_cache.glob("chromium_headless_shell-*/chrome-headless-shell-linux*/chrome-headless-shell"),
                reverse=True,
            )
            if candidates:
                executable = candidates[0]
        if not executable.is_file():
            raise RuntimeError(
                f"找不到已安装的 Chromium；请复用 {browser_cache}，或通过 --browser-executable 指定现有浏览器。"
            )
        print(f"复用现有 Chromium：{executable}")
        browser = await playwright.chromium.launch(
            executable_path=str(executable), headless=True, args=["--no-sandbox"]
        )
        context = None
        page = None
        try:
            context = await browser.new_context(
                timezone_id="UTC", viewport={"width": 1440, "height": 1100}
            )
            context.on(
                "response",
                lambda response: http_errors.append(f"HTTP {response.status}: {response.url}")
                if response.status >= 500
                else None,
            )
            page = await context.new_page()
            page.on("pageerror", lambda error: page_errors.append(str(error)))
            page.on(
                "console",
                lambda message: console_errors.append(
                    f"{message.text} ({message.location.get('url', '')})"
                )
                if message.type == "error"
                else None,
            )
            page.set_default_timeout(30_000)
            await page.goto(frontend_url, wait_until="domcontentloaded")
            await expect(page.locator(".app-shell")).to_be_visible()
            await page.locator(".gateway-switch select").select_option("fastapi")

            async with page.expect_response(
                lambda response: response.url.endswith(TASKS_PATH)
                and response.request.method == "GET"
                and response.status == 200
            ):
                await page.get_by_role("button", name="任务日历", exact=True).click()

            calendar = page.locator(".task-due-calendar")
            await expect(calendar).to_be_visible()
            grid = page.get_by_role("grid", name="任务截止日历", exact=True)
            today = datetime.now(UTC).date()
            dated_entries = [
                ("overdue", tasks["overdue"], today - timedelta(days=1), "overdue", "已逾期"),
                ("upcoming", tasks["upcoming"], today + timedelta(days=1), "upcoming", "3天内到期"),
                ("completed", tasks["completed"], today, "completed", "已完成"),
            ]

            async def verify_events(expected_keys: set[str]) -> None:
                for key, task, due_date, status_class, status_label in dated_entries:
                    event = grid.locator(f'.task-calendar-event[data-task-id="{task["id"]}"]')
                    expected_count = 1 if key in expected_keys else 0
                    await expect(event).to_have_count(expected_count)
                    if key not in expected_keys:
                        continue
                    await expect(event).to_have_attribute(
                        "aria-label",
                        f"打开任务：{task['title']}，{status_label}，截止日期 {due_date.isoformat()}",
                    )
                    await expect(event).to_have_class(
                        re.compile(
                            rf"(^|\s)task-calendar-event-{status_class}(\s|$)"
                        )
                    )
                    cell_label = await event.evaluate(
                        "element => element.closest('[role=gridcell]')?.getAttribute('aria-label')"
                    )
                    expected_label = format_date(due_date)
                    if due_date == today:
                        expected_label += "，今天"
                    if cell_label != expected_label:
                        raise RuntimeError(
                            f"{key} 任务未显示在截止日期所在单元格：期望 {expected_label}，实际 {cell_label}。"
                        )
                undated_event = grid.locator(
                    f'.task-calendar-event[data-task-id="{tasks["undated"]["id"]}"]'
                )
                await expect(undated_event).to_have_count(0)

            week_start = today - timedelta(days=today.weekday())
            week_end = week_start + timedelta(days=6)
            visible_week_keys = {
                key
                for key, _, due_date, _, _ in dated_entries
                if week_start <= due_date <= week_end
            }
            await verify_events(visible_week_keys)
            print("周视图状态、截止日期单元格和无截止日期任务过滤通过。")

            if "upcoming" not in visible_week_keys:
                await calendar.get_by_role("button", name="下一周", exact=True).click()
                await verify_events({"upcoming"})
                next_week_start = week_start + timedelta(days=7)
                await expect(calendar.locator(".task-due-calendar-title p")).to_have_text(
                    f"{format_date(next_week_start)} 至 {format_date(next_week_start + timedelta(days=6))}"
                )
                print("跨周次日任务在下一周视图中通过验证。")
                await calendar.get_by_role("button", name="本周", exact=True).click()

            await calendar.get_by_role("button", name="月视图", exact=True).click()
            await verify_events({key for key, *_ in dated_entries})
            await expect(calendar.locator(".task-due-calendar-title p")).to_have_text(
                f"{today.year}年{today.month}月"
            )
            print("月视图状态、截止日期单元格和无截止日期任务过滤通过。")

            selected_task = tasks["upcoming"]
            await grid.locator(
                f'.task-calendar-event[data-task-id="{selected_task["id"]}"]'
            ).click()
            task_row = page.locator(f"#project-task-{selected_task['id']}")
            await expect(task_row).to_be_visible()
            await expect(task_row.locator(".meeting-task-title")).to_have_text(
                selected_task["title"]
            )
            await page.wait_for_load_state("networkidle")

            errors = console_errors + page_errors + http_errors
            if errors:
                raise RuntimeError("浏览器出现错误：\n" + "\n".join(errors))
        except Exception as exc:
            diagnostics = [str(exc)]
            if page is not None:
                diagnostics.append(f"页面 URL：{page.url}")
                try:
                    diagnostics.append(
                        f"页面内容：{(await page.locator('body').inner_text(timeout=5_000))[:6_000]}"
                    )
                except PlaywrightError as diagnostic_error:
                    diagnostics.append(f"无法读取页面内容：{diagnostic_error}")
            diagnostics.append(
                f"console.error={len(console_errors)}，pageerror={len(page_errors)}，HTTP 5xx={len(http_errors)}"
            )
            diagnostics.extend(console_errors + page_errors + http_errors)
            raise RuntimeError("\n".join(diagnostics)) from exc
        finally:
            try:
                if context is not None:
                    await context.close()
            finally:
                await browser.close()
    print("console.error=0，pageerror=0，HTTP 5xx=0。")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="启动真实应用并验证任务截止日历、任务状态及打开任务；不安装浏览器。"
    )
    parser.add_argument(
        "--browser-executable", type=Path, help="复用现有 Chromium；默认自动查找 Playwright 缓存"
    )
    args = parser.parse_args()
    if not (ROOT / "node_modules/vite").is_dir():
        print("请先运行 npm ci，再执行任务日历 smoke。", file=sys.stderr)
        return 1

    tmp_root = Path(os.environ.get("TMPDIR", tempfile.gettempdir())).resolve()
    tmp_root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="task-calendar-", dir=tmp_root) as temporary_dir:
        run_dir = Path(temporary_dir)
        processes: list[subprocess.Popen[bytes]] = []
        try:
            api_port = free_port()
            web_port = free_port()
            while web_port == api_port:
                web_port = free_port()
            env = {
                **os.environ,
                "TMPDIR": str(run_dir),
                "PYTHONDONTWRITEBYTECODE": "1",
                "NODE_COMPILE_CACHE": str(run_dir / "node-cache"),
            }
            env["PYTHONPATH"] = os.pathsep.join(
                filter(None, [str(ROOT), env.get("PYTHONPATH")])
            )
            env["ORGFLOW_DB_PATH"] = str(run_dir / "orgflow.sqlite3")
            env["ORGFLOW_API_TARGET"] = f"http://127.0.0.1:{api_port}"
            commands = [
                (
                    [
                        sys.executable,
                        "-m",
                        "uvicorn",
                        "app.main:app",
                        "--host",
                        "127.0.0.1",
                        "--port",
                        str(api_port),
                    ],
                    ROOT / "backend",
                    f"http://127.0.0.1:{api_port}/api/health",
                    "backend.log",
                ),
                (
                    [
                        "npm",
                        "run",
                        "dev",
                        "--",
                        "--host",
                        "127.0.0.1",
                        "--port",
                        str(web_port),
                        "--strictPort",
                    ],
                    ROOT,
                    f"http://127.0.0.1:{web_port}",
                    "vite.log",
                ),
            ]
            for command, cwd, url, log_name in commands:
                log_path = run_dir / log_name
                with log_path.open("wb") as log_handle:
                    process = subprocess.Popen(
                        command,
                        cwd=cwd,
                        env=env,
                        stdout=log_handle,
                        stderr=subprocess.STDOUT,
                        start_new_session=True,
                    )
                processes.append(process)
                wait_for_server(url, process, log_path)

            tasks = seed_tasks(
                f"http://127.0.0.1:{api_port}", run_dir / "orgflow.sqlite3", run_dir
            )
            asyncio.run(
                run_browser_flow(
                    f"http://127.0.0.1:{web_port}", run_dir, args.browser_executable, tasks
                )
            )
        except (OSError, RuntimeError, subprocess.SubprocessError, TimeoutError) as exc:
            print(f"任务日历 smoke 失败：{exc}", file=sys.stderr)
            for log_name in ("backend.log", "vite.log"):
                log_path = run_dir / log_name
                if log_path.is_file():
                    print(
                        f"{log_name}：\n{log_path.read_text(errors='replace')[-6_000:]}",
                        file=sys.stderr,
                    )
            return 1
        finally:
            for process in reversed(processes):
                stop(process)
    print("任务日历 smoke 通过；浏览器、临时数据库、日志和服务已清理。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
