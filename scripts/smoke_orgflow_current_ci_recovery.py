"""Read existing OrgFlow demo tasks and time reports through real local services."""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import re
import sqlite3
import sys
import tempfile
from contextlib import redirect_stderr, redirect_stdout
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
WORKSPACE_ID = "ws_nebula"
PROJECT_ID = "meeting_seed_nebula"
TASK_ID = "project_task_seed_nebula"
WORKSPACE_PATH = f"/api/workspaces/{WORKSPACE_ID}"
logger = logging.getLogger(__name__)


def get_json(url: str) -> Any:
    with urlopen(url, timeout=15) as response:
        return json.load(response)


def read_state(api_url: str, database_path: Path) -> dict[str, Any]:
    """Keep full records in memory so before/after checks also cover hidden fields."""
    state: dict[str, Any] = {}
    with sqlite3.connect(f"{database_path.as_uri()}?mode=ro", uri=True) as connection:
        connection.row_factory = sqlite3.Row
        for key, endpoint, table, fields in (
            (
                "tasks", "tasks", "project_tasks",
                {"id": "id", "title": "title", "meetingId": "meeting_id",
                 "assigneeId": "assignee_id", "dueDate": "due_date", "status": "status"},
            ),
            (
                "timeEntries", "time-entries?actorId=mem_lin", "time_entries",
                {"id": "id", "projectId": "project_id", "taskId": "task_id",
                 "memberId": "member_id", "date": "work_date",
                 "durationMinutes": "duration_minutes", "description": "description",
                 "status": "status"},
            ),
        ):
            records = get_json(f"{api_url}{WORKSPACE_PATH}/{endpoint}")
            api_records = {record["id"]: record for record in records}
            rows = connection.execute(
                f"SELECT * FROM {table} WHERE workspace_id = ? ORDER BY id", (WORKSPACE_ID,),
            ).fetchall()
            database_records = {row["id"]: dict(row) for row in rows}
            if len(api_records) != len(records) or api_records.keys() != database_records.keys():
                raise RuntimeError(f"{key} 的 API/SQLite 编号不一致或出现重复记录。")
            for record_id, record in api_records.items():
                for field, column in fields.items():
                    expected = database_records[record_id][column]
                    if field == "dueDate":
                        expected = expected or ""
                    if record[field] != expected:
                        raise RuntimeError(f"API/SQLite 不一致：{key}.{record_id}.{field}")
            state[key] = {"api": api_records, "sqlite": database_records}
    return state


async def browser_flow(frontend_url: str, api_url: str, run_dir: Path,
                       executable: Path | None, state: dict[str, Any],
                       report: dict[str, Any]) -> None:
    from playwright.async_api import Error as PlaywrightError
    from playwright.async_api import async_playwright, expect
    from smoke_task_calendar import find_browser, show_task_date

    from orgflow_studio.time_entries.smoke import select_fastapi

    task = state["tasks"]["api"][TASK_ID]
    entries = list(state["timeEntries"]["api"].values())
    snapshot = get_json(f"{api_url}{WORKSPACE_PATH}/snapshot")
    names = sorted({member["name"] for member in snapshot["members"] if member["name"]})
    names_pattern = re.compile("|".join(re.escape(name) for name in names)) if names else None
    errors: dict[str, list[Any]] = {"console.error": [], "pageerror": [], "http5xx": []}
    writes: list[dict[str, str]] = []
    report.update(browserErrors=errors, apiWriteRequests=writes, screenshots=[])
    expect.set_options(timeout=30_000)

    async with async_playwright() as playwright:
        browser_path = find_browser(playwright, executable)
        report["browserExecutable"] = str(browser_path)
        print(f"复用现有 Chromium：{browser_path}", flush=True)
        browser = await playwright.chromium.launch(
            executable_path=str(browser_path), headless=True, args=["--no-sandbox"],
        )
        context = None
        try:
            context = await browser.new_context(
                timezone_id="UTC", viewport={"width": 1440, "height": 1100},
            )
            page = await context.new_page()
            page.set_default_timeout(30_000)
            page.on("console", lambda message: errors["console.error"].append(message.text)
                    if message.type == "error" else None)
            page.on("pageerror", lambda error: errors["pageerror"].append(str(error)))
            context.on("response", lambda response: errors["http5xx"].append(
                {"status": response.status, "path": urlsplit(response.url).path},
            ) if response.status >= 500 else None)

            def record_write(request: Any) -> None:
                path = urlsplit(request.url).path
                if path.startswith("/api/") and request.method in {"POST", "PUT", "PATCH", "DELETE"}:
                    writes.append({"method": request.method, "path": path})

            context.on("request", record_write)

            async def screenshot(filename: str) -> None:
                masks = [page.locator(".context-controls .ctx-select")]
                if names_pattern:
                    masks.append(page.get_by_text(names_pattern))
                await page.screenshot(
                    path=str(run_dir / filename), full_page=True, mask=masks,
                    mask_color="#64748b", animations="disabled",
                )
                report["screenshots"].append(filename)

            try:
                # The first request to Vite can spend several seconds transforming the
                # complete application graph in a cold, isolated cache. Give that
                # navigation enough time to finish before asserting on the app shell.
                await page.goto(frontend_url, wait_until="domcontentloaded", timeout=120_000)
                await expect(page.locator(".app-shell")).to_be_visible()
                await select_fastapi(page)
                await page.get_by_role("button", name="会议纪要行动项", exact=True).click()
                await page.get_by_role("button", name="项目任务列表", exact=True).click()
                await page.get_by_label("筛选项目", exact=True).select_option(PROJECT_ID)
                row = page.locator(f"#project-task-{TASK_ID}")
                await expect(row.locator(".meeting-task-title")).to_have_text(task["title"])
                await expect(row).to_contain_text(task["dueDate"])
                await row.get_by_role("button", name="记录实际用时", exact=True).click()
                panel = row.locator(".task-time-panel")
                await expect(panel.locator(".task-time-entry")).to_have_count(2)
                for entry in entries:
                    await expect(panel).to_contain_text(entry["description"])
                await screenshot("01-project-task.png")

                await page.get_by_role("button", name="任务日历", exact=True).click()
                calendar = page.locator(".task-due-calendar")
                await expect(calendar).to_be_visible()
                await show_task_date(calendar, date.fromisoformat(task["dueDate"]),
                                     "week", datetime.now(UTC).date())
                event = page.get_by_role("grid", name="任务截止日历", exact=True).locator(
                    f'[data-task-id="{TASK_ID}"]',
                )
                await expect(event.locator(".task-calendar-event-title")).to_have_text(task["title"])
                await screenshot("02-task-calendar.png")
                await event.click()
                await expect(row.locator(".meeting-task-title")).to_have_text(task["title"])

                await page.get_by_role("button", name="项目工时与周报", exact=True).click()
                await expect(page.get_by_role("heading", name="项目工时周报", exact=True)).to_be_visible()
                await page.get_by_label("选择周次日期", exact=True).fill("2026-12-08")
                await page.get_by_label("按成员筛选", exact=True).select_option("all")
                await page.get_by_label("按项目筛选", exact=True).select_option(PROJECT_ID)
                report_rows = page.locator(".time-report-table tbody tr")
                await expect(report_rows).to_have_count(2)
                for entry in entries:
                    member_row = report_rows.filter(has_text=entry["memberName"])
                    await expect(member_row).to_have_count(1)
                    await expect(member_row).to_contain_text(entry["taskTitle"])
                    await expect(member_row).to_contain_text(f'{entry["durationMinutes"]} 分')
                await expect(page.get_by_text("合计 1 小时 35 分", exact=False)).to_be_visible()
                await screenshot("03-time-report.png")
                await report_rows.first.get_by_role("button", name="打开任务", exact=True).click()
                await expect(row.locator(".task-time-panel .task-time-entry")).to_have_count(2)
                await page.wait_for_load_state("networkidle")
                if any(errors.values()) or writes:
                    raise RuntimeError("浏览器出现 console.error/pageerror/HTTP 5xx，或发出了 API 写请求。")
                report["browserFlow"] = "passed"
                print("任务列表、任务日历、实际用时与周报读取通过；55 + 40 = 95 分钟。", flush=True)
            except Exception:
                try:
                    await screenshot("failure-sanitized.png")
                except (OSError, PlaywrightError) as diagnostic_error:
                    report["diagnosticError"] = str(diagnostic_error)
                raise
        finally:
            if context is not None:
                await context.close()
            await browser.close()


def main() -> int:
    parser = argparse.ArgumentParser(
        description="启动真实 FastAPI/Vite，以现有 Chromium 只读检查内置任务和工时；不下载浏览器。",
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
            parser.error(f"输出目录必须为空：{run_dir}")
        run_dir.mkdir(parents=True, exist_ok=True)
    else:
        if tmp_root.is_relative_to(ROOT):
            parser.error("TMPDIR 必须位于仓库外，避免在工作区写入运行产物。")
        run_dir = Path(tempfile.mkdtemp(prefix="orgflow-current-ci-recovery-", dir=tmp_root))
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(ROOT))
    os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", "/root/.cache/ms-playwright")
    report: dict[str, Any] = {
        "status": "running", "startedAt": datetime.now(UTC).isoformat(),
        "outputDir": str(run_dir), "readOnly": True,
        "sanitization": "截图遮盖工作区选择器、当前成员及成员姓名；仅使用内置演示数据。",
    }
    print(f"只读 smoke 证据目录：{run_dir}", flush=True)
    result = 1
    with (
        (run_dir / "smoke.log").open("w", encoding="utf-8", buffering=1) as log_handle,
        redirect_stdout(log_handle), redirect_stderr(log_handle),
    ):
        from smoke_orgflow_task_calendar_recovery import (
            browser_tempdir,
            services,
            write_json,
        )

        try:
            from orgflow_studio.time_entries.smoke import assert_seed_data

            if not (ROOT / "node_modules/vite").is_dir():
                raise RuntimeError("缺少已安装的 Vite；请先运行 npm ci，本脚本不会安装依赖。")
            with services(run_dir) as (api_url, frontend_url, database_path):
                report.update(apiUrl=api_url, frontendUrl=frontend_url)
                assert_seed_data(f"{api_url}/api")
                before = read_state(api_url, database_path)
                task = before["tasks"]["api"].get(TASK_ID)
                entries = before["timeEntries"]["api"]
                if not task or task["meetingId"] != PROJECT_ID or task["status"] != "open":
                    raise RuntimeError("缺少预期的内置项目任务。")
                if len(entries) != 2 or sum(entry["durationMinutes"] for entry in entries.values()) != 95:
                    raise RuntimeError("内置工时应为两条、共 95 分钟。")
                report["sample"] = {
                    "workspaceId": WORKSPACE_ID, "projectId": PROJECT_ID, "taskId": TASK_ID,
                    "dueDate": task["dueDate"], "taskStatus": task["status"],
                    "taskCount": len(before["tasks"]["api"]), "timeEntryIds": sorted(entries),
                    "timeEntryCount": len(entries), "totalMinutes": 95,
                }
                try:
                    with browser_tempdir(run_dir):
                        asyncio.run(browser_flow(frontend_url, api_url, run_dir,
                                                 args.browser_executable, before, report))
                finally:
                    after = read_state(api_url, database_path)
                    report["recordsUnchanged"] = before == after
                    if before != after:
                        raise RuntimeError("只读浏览意外修改了 API 或 SQLite 中的任务/工时。")
            report["status"] = "passed"
            result = 0
        except Exception as exc:
            report.update(status="failed", error=str(exc))
            logger.exception("只读 smoke 失败")
        finally:
            report["finishedAt"] = datetime.now(UTC).isoformat()
            write_json(run_dir / "review.json", report)
    print(f"只读 smoke {'通过' if result == 0 else '失败'}；证据保留在 {run_dir}")
    if result:
        print(f"详情：{run_dir / 'smoke.log'}", file=sys.stderr)
    return result


if __name__ == "__main__":
    raise SystemExit(main())
