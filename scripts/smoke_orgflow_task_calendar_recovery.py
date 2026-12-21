"""保留证据的真实任务日历恢复验证；仅复用已安装的依赖和浏览器。"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import re
import sqlite3
import subprocess
import sys
from collections.abc import Iterator
from contextlib import contextmanager, redirect_stderr, redirect_stdout
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
LOGGER = logging.getLogger(__name__)
WORKSPACE_ID = "ws_nebula"
TASKS_PATH = f"/api/workspaces/{WORKSPACE_ID}/tasks"


def write_json(path: Path, value: Any) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


@contextmanager
def services(run_dir: Path) -> Iterator[tuple[str, str, Path]]:
    from smoke_task_calendar import free_port, stop, wait_for_server

    api_port, web_port = free_port(), free_port()
    while web_port == api_port:
        web_port = free_port()
    api_url, frontend_url = f"http://127.0.0.1:{api_port}", f"http://127.0.0.1:{web_port}"
    database_path = run_dir / "orgflow.sqlite3"
    config_path = run_dir / "vite.recovery.config.mjs"
    config_path.write_text(
        f"import original from {json.dumps(str(ROOT / 'vite.config.ts'))};\n"
        f"export default {{ ...original, cacheDir: {json.dumps(str(run_dir / 'vite-cache'))} }};\n",
        encoding="utf-8",
    )
    env = {
        **os.environ,
        "TMPDIR": str(run_dir),
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONPATH": os.pathsep.join(filter(None, [str(ROOT), os.environ.get("PYTHONPATH")])),
        "NODE_COMPILE_CACHE": str(run_dir / "node-cache"),
        "npm_config_cache": str(run_dir / "npm-cache"),
        "XDG_CACHE_HOME": str(run_dir / "xdg-cache"),
        "XDG_CONFIG_HOME": str(run_dir / "xdg-config"),
        "ORGFLOW_DB_PATH": str(database_path),
        "ORGFLOW_API_TARGET": api_url,
    }
    commands = [
        (
            [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(api_port)],
            ROOT / "backend", f"{api_url}/api/health", "backend.log",
        ),
        (
            ["npm", "run", "dev", "--", "--host", "127.0.0.1", "--port", str(web_port),
             "--strictPort", "--config", str(config_path), "--configLoader", "runner"],
            ROOT, frontend_url, "vite.log",
        ),
    ]
    processes: list[subprocess.Popen[bytes]] = []
    try:
        for command, cwd, url, log_name in commands:
            print(f"启动：{' '.join(command)}（cwd={cwd}）", flush=True)
            log_path = run_dir / log_name
            with log_path.open("wb") as handle:
                process = subprocess.Popen(
                    command, cwd=cwd, env=env, stdout=handle,
                    stderr=subprocess.STDOUT, start_new_session=True,
                )
            processes.append(process)
            wait_for_server(url, process, log_path)
        yield api_url, frontend_url, database_path
    finally:
        for process in reversed(processes):
            stop(process)


@contextmanager
def browser_tempdir(run_dir: Path) -> Iterator[None]:
    runtime_dir = run_dir / "browser-tmp"
    runtime_dir.mkdir()
    descriptor = os.open(runtime_dir, os.O_RDONLY | os.O_DIRECTORY)
    previous = {key: os.environ.get(key) for key in ("TMPDIR", "XDG_RUNTIME_DIR")}
    short_path = f"/proc/{os.getpid()}/fd/{descriptor}"
    try:
        os.environ.update(TMPDIR=short_path, XDG_RUNTIME_DIR=short_path)
        print(f"Chromium 短运行路径：{short_path} -> {runtime_dir}")
        yield
    finally:
        for key, value in previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        os.close(descriptor)


def seed_boundaries(api_url: str, original_task: dict[str, Any], run_dir: Path, today: date) -> dict[str, Any]:
    from smoke_task_calendar import ACTOR_ID, request_json

    sunday = today + timedelta(days=6 - today.weekday())
    next_month = (today.replace(day=28) + timedelta(days=4)).replace(day=1)
    year_end = min(
        (date(today.year - 1, 12, 31), date(today.year, 12, 31)),
        key=lambda candidate: abs((candidate - today).days),
    )
    dates = {
        "week_end": sunday, "week_start": sunday + timedelta(days=1),
        "month_end": next_month - timedelta(days=1), "month_start": next_month,
        "year_end": year_end, "year_start": year_end + timedelta(days=1),
    }
    created = request_json(
        f"{api_url}/api/workspaces/{WORKSPACE_ID}/meetings/{original_task['meetingId']}/tasks",
        "POST",
        {"actorId": ACTOR_ID, "tasks": [
            {"title": f"日历恢复 {due.isoformat()} {key} {run_dir.name}", "assigneeId": ACTOR_ID,
             "dueDate": due.isoformat(), "sourcePassage": original_task["sourcePassage"]}
            for key, due in dates.items()
        ]},
    )["created"]
    if len(created) != len(dates):
        raise RuntimeError("边界任务数量不正确。")
    result = dict(zip(dates, created, strict=True))
    for key, task in result.items():
        if task["dueDate"] != dates[key].isoformat() or task["status"] != "open":
            raise RuntimeError(f"边界任务内容不正确：{task}")
    return result


def snapshot(api_url: str, database_path: Path, run_dir: Path, name: str) -> dict[str, Any]:
    with urlopen(f"{api_url}{TASKS_PATH}", timeout=15) as response:
        api_tasks = json.load(response)
    with sqlite3.connect(database_path) as connection:
        connection.row_factory = sqlite3.Row
        rows = connection.execute(
            "SELECT tasks.*, meetings.title AS meeting_title FROM project_tasks AS tasks "
            "JOIN meetings ON meetings.id = tasks.meeting_id "
            "WHERE tasks.workspace_id = ? ORDER BY tasks.id", (WORKSPACE_ID,),
        ).fetchall()
    state = {
        "api": {task["id"]: task for task in api_tasks},
        "sqlite": {row["id"]: dict(row) for row in rows},
    }
    if len(state["api"]) != len(api_tasks) or state["api"].keys() != state["sqlite"].keys():
        raise RuntimeError("API 和 SQLite 的任务编号集合不一致或出现重复任务。")
    field_pairs = {
        "id": "id", "workspaceId": "workspace_id", "meetingId": "meeting_id",
        "meetingTitle": "meeting_title", "title": "title", "assigneeId": "assignee_id",
        "assigneeName": "assignee_name", "startDate": "start_date", "endDate": "end_date",
        "sourcePassage": "source_passage", "taskOrder": "task_order", "status": "status",
        "createdAt": "created_at", "updatedAt": "updated_at",
    }
    for task_id, task in state["api"].items():
        row = state["sqlite"][task_id]
        expected = {field: row[column] for field, column in field_pairs.items()}
        expected.update(
            dueDate=row["due_date"] or "", groupName=row["group_name"] or "",
            checklistItems=json.loads(row["checklist_items_json"] or "[]"),
            dependsOnTaskIds=json.loads(row["dependency_ids_json"] or "[]"),
        )
        for field, value in expected.items():
            if task[field] != value:
                raise RuntimeError(f"{name} 的 API/SQLite 不一致：{task_id}.{field}")
    write_json(run_dir / f"{name}.json", state)
    return state


def verify_changes(before: dict[str, Any], after: dict[str, Any], selected_id: str,
                   title: str, due_date: str, status: str) -> None:
    for source, allowed in (
        ("api", {"title", "dueDate", "status", "updatedAt"}),
        ("sqlite", {"title", "due_date", "status", "updated_at"}),
    ):
        if before[source].keys() != after[source].keys():
            raise RuntimeError(f"{source} 任务集合意外改变。")
        for task_id, task in before[source].items():
            ignored = allowed if task_id == selected_id else set()
            unchanged_before = {key: value for key, value in task.items() if key not in ignored}
            unchanged_after = {key: value for key, value in after[source][task_id].items() if key not in ignored}
            if unchanged_before != unchanged_after:
                raise RuntimeError(f"{source} 中非目标字段或其他任务被误改：{task_id}")
        selected = after[source][selected_id]
        due_field = "dueDate" if source == "api" else "due_date"
        if (selected["title"], selected[due_field], selected["status"]) != (title, due_date, status):
            raise RuntimeError(f"{source} 中目标任务的标题、截止日期或状态不正确。")


async def recovery_flow(frontend_url: str, api_url: str, database_path: Path, run_dir: Path,
                        executable: Path | None, fixtures: dict[str, Any], before: dict[str, Any],
                        today: date, report: dict[str, Any]) -> None:
    from playwright.async_api import Error as PlaywrightError
    from playwright.async_api import async_playwright, expect
    from smoke_task_calendar import (
        ensure_reference_date,
        find_browser,
        format_date,
        show_task_date,
    )

    errors = {"console.error": [], "pageerror": [], "http5xx": []}
    report["browserErrors"] = errors
    navigation: list[dict[str, Any]] = []
    mutations: list[dict[str, Any]] = []
    report.update(navigation=navigation, taskMutations=mutations)
    expect.set_options(timeout=30_000)
    async with async_playwright() as playwright:
        browser_path = find_browser(playwright, executable)
        report["browserExecutable"] = str(browser_path)
        browser = await playwright.chromium.launch(
            executable_path=str(browser_path), headless=True, args=["--no-sandbox"],
        )
        context = await browser.new_context(timezone_id="UTC", viewport={"width": 1440, "height": 1100})
        page = await context.new_page()
        page.set_default_timeout(30_000)
        page.on("console", lambda message: errors["console.error"].append(message.text) if message.type == "error" else None)
        page.on("pageerror", lambda error: errors["pageerror"].append(str(error)))
        context.on("response", lambda response: errors["http5xx"].append(f"{response.status} {response.url}") if response.status >= 500 else None)

        def record_mutation(request: Any) -> None:
            path = urlsplit(request.url).path
            if request.method in {"POST", "PATCH", "PUT", "DELETE"} and path.startswith(f"{TASKS_PATH}/"):
                mutations.append({"method": request.method, "path": path, "body": request.post_data_json})

        context.on("request", record_mutation)
        calendar = page.locator(".task-due-calendar")
        grid = page.get_by_role("grid", name="任务截止日历", exact=True)

        async def show_date(due: date, period: str) -> None:
            await show_task_date(calendar, due, period, today)
            await expect(grid.locator(f'[data-task-id="{fixtures["undated"]["id"]}"]')).to_have_count(0)
            heading = await calendar.locator(".task-due-calendar-title p").inner_text()
            navigation.append({"view": period, "targetDate": due.isoformat(), "heading": heading})

        async def verify_event(task: dict[str, Any]) -> None:
            due = date.fromisoformat(task["dueDate"])
            state = ("completed" if task["status"] == "completed" else "overdue" if due < today
                     else "upcoming" if (due - today).days <= 3 else "open")
            label = {"completed": "已完成", "overdue": "已逾期", "upcoming": "3天内到期", "open": "进行中"}[state]
            event = grid.locator(f'.task-calendar-event[data-task-id="{task["id"]}"]')
            await expect(event).to_have_count(1)
            await expect(event).to_have_class(re.compile(rf"(^|\s)task-calendar-event-{state}(\s|$)"))
            await expect(event).to_have_attribute("aria-label", f"打开任务：{task['title']}，{label}，截止日期 {due}")
            await expect(event.locator(".task-calendar-event-title")).to_have_text(task["title"])
            await expect(event.locator(".task-calendar-event-status")).to_have_text(label)
            cell_label = await event.evaluate("element => element.closest('[role=gridcell]')?.getAttribute('aria-label')")
            expected_cell = format_date(due) + ("，今天" if due == today else "")
            if cell_label != expected_cell:
                raise RuntimeError(f"任务日期单元格不正确：{task['id']}，{cell_label} != {expected_cell}")

        async def open_calendar() -> None:
            async with page.expect_response(lambda response: urlsplit(response.url).path == TASKS_PATH and response.request.method == "GET" and response.status == 200):
                await page.get_by_role("button", name="任务日历", exact=True).click()
            await expect(calendar).to_be_visible()

        try:
            ensure_reference_date(today)
            await page.goto(frontend_url, wait_until="domcontentloaded")
            await expect(page.locator(".app-shell")).to_be_visible()
            await page.locator(".gateway-switch select").select_option("fastapi")
            await open_calendar()
            selected = before["api"][fixtures["upcoming"]["id"]]
            await show_date(date.fromisoformat(selected["dueDate"]), "week")
            await verify_event(selected)
            await page.screenshot(path=str(run_dir / "01-calendar-before.png"), full_page=True)
            await grid.locator(f'[data-task-id="{selected["id"]}"]').click()
            row = page.locator(f"#project-task-{selected['id']}")
            await expect(row).to_be_visible()
            await expect(row.locator(".meeting-task-title")).to_have_text(selected["title"])
            await row.get_by_role("button", name="编辑任务", exact=True).click()
            new_title = f"Recovery edited {run_dir.name}"
            new_due = (today - timedelta(days=today.weekday()) + timedelta(days=8)).isoformat()
            await row.get_by_label("任务名称", exact=True).fill(new_title)
            await row.get_by_label(f"任务截止日期 {selected['title']}", exact=True).fill(new_due)
            selected_path = f"{TASKS_PATH}/{selected['id']}"
            async with page.expect_response(lambda response: urlsplit(response.url).path == selected_path and response.request.method == "PATCH") as saved:
                await row.get_by_role("button", name="保存任务", exact=True).click()
            if (await saved.value).status != 200:
                raise RuntimeError("真实 UI 编辑任务 PATCH 失败。")
            await expect(row.locator(".meeting-task-title")).to_have_text(new_title)
            await expect(row.locator(".meeting-task-copy > .muted").filter(has_text="截止日期：")).to_contain_text(f"截止日期：{new_due}")
            await expect(row.locator(".meeting-task-edit")).to_have_count(0)
            edited = snapshot(api_url, database_path, run_dir, "02-after-edit")
            verify_changes(before, edited, selected["id"], new_title, new_due, "open")
            await page.screenshot(path=str(run_dir / "02-task-edited.png"), full_page=True)
            async with page.expect_response(lambda response: urlsplit(response.url).path == selected_path and response.request.method == "PATCH") as completed:
                await row.get_by_role("button", name="标记为已完成", exact=True).click()
            if (await completed.value).status != 200:
                raise RuntimeError("真实 UI 完成任务 PATCH 失败。")
            await expect(row.get_by_role("button", name="重新打开任务", exact=True)).to_be_visible()
            await expect(row.get_by_test_id("task-readiness")).to_have_text("已完成")
            await expect(row.locator(".meeting-task-copy > .muted").filter(has_text="截止日期：")).to_contain_text("状态：已完成")
            after = snapshot(api_url, database_path, run_dir, "03-after-complete")
            verify_changes(before, after, selected["id"], new_title, new_due, "completed")
            await page.screenshot(path=str(run_dir / "03-task-completed.png"), full_page=True)
            await open_calendar()
            await show_date(date.fromisoformat(new_due), "week")
            await verify_event(after["api"][selected["id"]])
            await page.screenshot(path=str(run_dir / "04-calendar-completed.png"), full_page=True)
            await show_date(date.fromisoformat(selected["dueDate"]), "week")
            old_due = date.fromisoformat(selected["dueDate"])
            old_label = format_date(old_due) + ("，今天" if old_due == today else "")
            old_cell = grid.get_by_role("gridcell", name=old_label, exact=True)
            await expect(old_cell.locator(f'[data-task-id="{selected["id"]}"]')).to_have_count(0)

            for period in ("week", "month"):
                await show_date(today - timedelta(days=40), period)
                await show_date(today + timedelta(days=40), period)
                for key, fixture in fixtures.items():
                    task = after["api"][fixture["id"]]
                    if not task["dueDate"]:
                        continue
                    await show_date(date.fromisoformat(task["dueDate"]), period)
                    await verify_event(task)
                    if key.endswith(("_end", "_start")):
                        await page.screenshot(path=str(run_dir / f"boundary-{period}-{key}.png"), full_page=True)
                await show_date(today, period)
            await page.wait_for_load_state("networkidle")
            final = snapshot(api_url, database_path, run_dir, "04-after-navigation")
            if final != after:
                raise RuntimeError("日历只读导航意外修改了 API 或 SQLite 任务。")
            undated_id = fixtures["undated"]["id"]
            if final["api"][undated_id]["dueDate"] != "" or final["sqlite"][undated_id]["due_date"] is not None:
                raise RuntimeError("未排期任务的 API 空日期或 SQLite NULL 不正确。")
            expected_patches = [item for item in mutations if item["method"] == "PATCH" and item["path"] == selected_path]
            if len(expected_patches) != 2 or any(item["method"] in {"PATCH", "PUT", "DELETE"} and item["path"] != selected_path for item in mutations):
                raise RuntimeError(f"任务写请求不符合预期：{mutations}")
            if any(errors.values()):
                raise RuntimeError(f"浏览器出现错误：{errors}")
            ensure_reference_date(today)
            report.update(selectedTaskId=selected["id"], editedTitle=new_title, editedDueDate=new_due,
                          unchangedOtherTasks=len(before["api"]) - 1, originalDateCleared=True,
                          undatedDatabaseNull=True, readonlyNavigationUnchanged=True)
            print("真实编辑、完成、返回日历及周/月/年边界验证通过；其他任务未变。")
            print("console.error=0，pageerror=0，HTTP 5xx=0。")
        except Exception:
            try:
                await page.screenshot(path=str(run_dir / "failure.png"), full_page=True)
                (run_dir / "failure-page.txt").write_text(await page.locator("body").inner_text(timeout=5_000), encoding="utf-8")
            except (OSError, PlaywrightError) as diagnostic_error:
                report["diagnosticError"] = str(diagnostic_error)
            raise
        finally:
            await context.close()
            await browser.close()


def main() -> int:
    parser = argparse.ArgumentParser(description="复用原完整 smoke，并真实编辑/完成任务，核对 UI、API、SQLite 和周/月/年边界；不安装依赖。")
    parser.add_argument("--output-dir", type=Path, help="保留日志、截图、SQLite 与 JSON 的空目录；必须位于当前 TMPDIR 内")
    parser.add_argument("--browser-executable", type=Path, help="现有 Chromium 路径；默认查找现有 Playwright 缓存，不下载")
    args = parser.parse_args()
    if not os.environ.get("TMPDIR"):
        parser.error("必须设置 TMPDIR；所有运行产物仅写入该目录。")
    tmp_root = Path(os.environ["TMPDIR"]).resolve()
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S.%fZ")
    run_dir = (args.output_dir or tmp_root / f"orgflow-calendar-recovery-{stamp}").resolve()
    if run_dir == tmp_root or not run_dir.is_relative_to(tmp_root):
        parser.error("--output-dir 必须是当前 TMPDIR 下的独立目录。")
    if run_dir.exists() and any(run_dir.iterdir()):
        parser.error(f"输出目录必须为空，避免覆盖已有证据：{run_dir}")
    run_dir.mkdir(parents=True, exist_ok=True)
    sys.dont_write_bytecode = True
    os.environ.update(
        PYTHONDONTWRITEBYTECODE="1", NODE_COMPILE_CACHE=str(run_dir / "node-cache"),
        XDG_CACHE_HOME=str(run_dir / "xdg-cache"), XDG_CONFIG_HOME=str(run_dir / "xdg-config"),
    )
    report: dict[str, Any] = {"status": "running", "startedAt": datetime.now(UTC).isoformat(), "outputDir": str(run_dir)}
    result = 1
    print(f"恢复验证证据目录：{run_dir}", flush=True)
    with (
        (run_dir / "smoke.log").open("w", encoding="utf-8", buffering=1) as log_handle,
        redirect_stdout(log_handle), redirect_stderr(log_handle),
    ):
        try:
            from smoke_task_calendar import (
                ensure_reference_date,
                run_browser_flow,
                seed_tasks,
            )

            if not (ROOT / "node_modules/vite").is_dir():
                raise RuntimeError("缺少已安装的 Vite；请由环境准备步骤提供依赖，本脚本不会安装。")
            with services(run_dir) as (api_url, frontend_url, database_path):
                reference_date = datetime.now(UTC).date()
                report["referenceDate"] = reference_date.isoformat()
                tasks = seed_tasks(api_url, database_path, run_dir, reference_date=reference_date)
                original_before = snapshot(api_url, database_path, run_dir, "00-original-before")
                with browser_tempdir(run_dir):
                    asyncio.run(run_browser_flow(frontend_url, run_dir, args.browser_executable, tasks, reference_date=reference_date))
                    original_after = snapshot(api_url, database_path, run_dir, "00-original-after")
                    if original_before != original_after:
                        raise RuntimeError("原完整 smoke 意外修改了任务。")
                    report["originalSmoke"] = {"status": "passed", "console.error": 0, "pageerror": 0, "http5xx": 0}
                    ensure_reference_date(reference_date)
                    tasks.update(seed_boundaries(api_url, tasks["upcoming"], run_dir, reference_date))
                    report["fixtures"] = {key: task["id"] for key, task in tasks.items()}
                    before = snapshot(api_url, database_path, run_dir, "01-baseline")
                    asyncio.run(recovery_flow(frontend_url, api_url, database_path, run_dir, args.browser_executable, tasks, before, reference_date, report))
                ensure_reference_date(reference_date)
            report["status"] = "passed"
            result = 0
        except Exception as exc:
            report.update(status="failed", error=str(exc))
            LOGGER.exception("恢复验证失败")
        finally:
            report["finishedAt"] = datetime.now(UTC).isoformat()
            write_json(run_dir / "report.json", report)
    print(f"恢复验证{'通过' if result == 0 else '失败'}；证据保留在 {run_dir}")
    if result:
        print(f"详情：{run_dir / 'smoke.log'}", file=sys.stderr)
    return result


if __name__ == "__main__":
    raise SystemExit(main())
