"""通过隔离的 FastAPI、Vite 和 Chromium 验证任务日历内联改期并保留证据。"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sqlite3
import subprocess
import sys
import traceback
from collections.abc import Iterator
from contextlib import contextmanager, redirect_stderr, redirect_stdout
from datetime import UTC, date, datetime, timedelta
from http.client import HTTPException
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit
from urllib.request import urlopen
from zoneinfo import ZoneInfo

if __package__:
    from . import smoke_task_calendar as smoke
else:
    import smoke_task_calendar as smoke


BROWSER_TIMEZONE = "America/Los_Angeles"


def ensure(condition: Any, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


def write_json(path: Path, value: Any) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def ensure_reference_date(reference: date) -> None:
    current = datetime.now(ZoneInfo(BROWSER_TIMEZONE)).date()
    ensure(current == reference, f"冒烟运行期间跨越 {BROWSER_TIMEZONE} 日期：{reference} -> {current}；请重新运行。")


async def show_task_date(calendar: Any, due: date, period: str, today: date) -> None:
    from playwright.async_api import expect

    ensure_reference_date(today)
    weekly = period == "week"
    await calendar.get_by_role("button", name="周视图" if weekly else "月视图", exact=True).click()
    await calendar.get_by_role("button", name="本周" if weekly else "本月", exact=True).click()
    current = today - timedelta(days=today.weekday()) if weekly else today.replace(day=1)
    target = due - timedelta(days=due.weekday()) if weekly else due.replace(day=1)
    while True:
        heading = (f"{smoke.format_date(current)} 至 {smoke.format_date(current + timedelta(days=6))}"
                   if weekly else f"{current.year}年{current.month}月")
        await expect(calendar.locator(".task-due-calendar-title p")).to_have_text(heading)
        if current == target:
            break
        direction = 1 if target > current else -1
        if weekly:
            button = "下一周" if direction > 0 else "上一周"
            current += timedelta(days=direction * 7)
        else:
            button = "下个月" if direction > 0 else "上个月"
            year, month = divmod(current.year * 12 + current.month - 1 + direction, 12)
            current = date(year, month + 1, 1)
        await calendar.get_by_role("button", name=button, exact=True).click()
    ensure_reference_date(today)


def public_report(report: dict[str, Any]) -> dict[str, Any]:
    fields = ("status", "startedAt", "finishedAt", "referenceDate", "browserTimezone", "browserLocalDate",
              "errorCounts", "expectedFailureCounts", "successfulPatchCount", "attemptedPatchCount",
              "servicesStopped", "browserClosed", "screenshots")
    result = {field: report[field] for field in fields if field in report}
    task_names = {task_id: name for name, task_id in report.get("fixtures", {}).items()}
    result["checks"] = []
    for check in report.get("checks", []):
        safe = {field: value for field, value in check.items() if field in {
            "scenario", "status", "oldDueDate", "startDate", "endDate", "dueDate", "mutationCount",
            "draftPreserved", "savedDatesUnchanged", "unsavedMessage", "autoNavigated",
        }}
        if "taskId" in check:
            safe["task"] = task_names.get(check["taskId"], "fixture")
        if "taskIds" in check:
            safe["tasks"] = [task_names.get(task_id, "fixture") for task_id in check["taskIds"]]
        result["checks"].append(safe)
    result["services"] = [{"log": service["log"], "returnCode": service["returnCode"]}
                          for service in report.get("services", [])]
    result["artifacts"] = ["smoke.log", "backend.log", "vite.log", "browser.json", "network.json",
                           "mutations.json", "trace.zip", "report.json"]
    if "error" in report:
        result["failure"] = "验证未通过；诊断仅保留在本地 smoke.log 与 report.json。"
    return result


@contextmanager
def services(run_dir: Path, report: dict[str, Any]) -> Iterator[tuple[str, str, Path]]:
    api_port, web_port = smoke.free_port(), smoke.free_port()
    while web_port == api_port:
        web_port = smoke.free_port()
    api_url, web_url = f"http://127.0.0.1:{api_port}", f"http://127.0.0.1:{web_port}"
    database = run_dir / "orgflow.sqlite3"
    config = run_dir / "vite.reschedule.config.mjs"
    config.write_text(
        f"import original from {json.dumps(str(smoke.ROOT / 'vite.config.ts'))};\n"
        f"export default {{ ...original, cacheDir: {json.dumps(str(run_dir / 'vite-cache'))} }};\n",
        encoding="utf-8",
    )
    environment = {
        **os.environ,
        "TMPDIR": str(run_dir),
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONPATH": os.pathsep.join(filter(None, [str(smoke.ROOT), os.environ.get("PYTHONPATH")])),
        "NODE_COMPILE_CACHE": str(run_dir / "node-cache"),
        "npm_config_cache": str(run_dir / "npm-cache"),
        "XDG_CACHE_HOME": str(run_dir / "xdg-cache"),
        "XDG_CONFIG_HOME": str(run_dir / "xdg-config"),
        "ORGFLOW_DB_PATH": str(database),
        "ORGFLOW_API_TARGET": api_url,
    }
    commands = [
        ([sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(api_port)],
         smoke.ROOT / "backend", f"{api_url}/api/health", "backend.log"),
        (["npm", "run", "dev", "--", "--host", "127.0.0.1", "--port", str(web_port), "--strictPort",
          "--config", str(config), "--configLoader", "runner"], smoke.ROOT, web_url, "vite.log"),
    ]
    started: list[tuple[subprocess.Popen[bytes], str]] = []
    report.update(apiUrl=api_url, frontendUrl=web_url, services=[])
    try:
        for command, working_directory, health_url, log_name in commands:
            print(f"启动：{' '.join(command)}（cwd={working_directory}）", flush=True)
            log_path = run_dir / log_name
            with log_path.open("wb") as handle:
                process = subprocess.Popen(
                    command, cwd=working_directory, env=environment,
                    stdout=handle, stderr=subprocess.STDOUT, start_new_session=True,
                )
            started.append((process, log_name))
            smoke.wait_for_server(health_url, process, log_path)
        yield api_url, web_url, database
    finally:
        for process, log_name in reversed(started):
            smoke.stop(process)
            report["services"].append({"log": log_name, "pid": process.pid, "returnCode": process.returncode})
        report["servicesStopped"] = all(process.poll() is not None for process, _ in started)


@contextmanager
def browser_tempdir(run_dir: Path) -> Iterator[None]:
    runtime = run_dir / "browser-tmp"
    runtime.mkdir()
    descriptor = os.open(runtime, os.O_RDONLY | os.O_DIRECTORY)
    previous = {key: os.environ.get(key) for key in ("TMPDIR", "XDG_RUNTIME_DIR")}
    try:
        short_path = f"/proc/{os.getpid()}/fd/{descriptor}"
        os.environ.update(TMPDIR=short_path, XDG_RUNTIME_DIR=short_path)
        yield
    finally:
        for key, value in previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        os.close(descriptor)


def seed_tasks(api_url: str, today: date, run_dir: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    monday = today - timedelta(days=today.weekday())
    next_month = (today.replace(day=28) + timedelta(days=4)).replace(day=1)
    old_dates = {
        "single": (monday + timedelta(days=1), monday + timedelta(days=1)),
        "multi": (monday + timedelta(days=2), monday + timedelta(days=4)),
        "cancel": (monday + timedelta(days=6), monday + timedelta(days=6)),
    }
    multi_end = next_month + timedelta(days=2)
    if multi_end == old_dates["multi"][1]:
        multi_end += timedelta(days=1)
    targets = {
        "single": ((monday + timedelta(days=9)).isoformat(), (monday + timedelta(days=9)).isoformat()),
        "multi": ((next_month - timedelta(days=1)).isoformat(), multi_end.isoformat()),
        "cancel": ((monday + timedelta(days=16)).isoformat(), (monday + timedelta(days=18)).isoformat()),
    }
    meeting = smoke.request_json(
        f"{api_url}/api/workspaces/{smoke.WORKSPACE_ID}/meetings", "POST",
        {"title": f"日历内联改期 {run_dir.name}", "meetingDate": today.isoformat(),
         "notes": "\n".join(f"内联改期验证：{key}" for key in old_dates), "createdBy": smoke.ACTOR_ID},
    )
    created = smoke.request_json(
        f"{api_url}/api/workspaces/{smoke.WORKSPACE_ID}/meetings/{meeting['id']}/tasks", "POST",
        {"actorId": smoke.ACTOR_ID, "tasks": [
            {"title": f"日历改期 {key} {run_dir.name}", "assigneeId": smoke.ACTOR_ID,
             "dueDate": end.isoformat(), "sourcePassage": f"内联改期验证：{key}"}
            for key, (_, end) in old_dates.items()
        ]},
    )["created"]
    ensure(len(created) == len(old_dates), "种子任务数量不正确。")
    fixtures = {}
    for (key, (start, end)), task in zip(old_dates.items(), created, strict=True):
        fixtures[key] = smoke.request_json(
            f"{api_url}{smoke.TASKS_PATH}/{task['id']}", "PATCH",
            {"actorId": smoke.ACTOR_ID, "startDate": start.isoformat(),
             "endDate": end.isoformat(), "dueDate": end.isoformat()},
        )
    write_json(run_dir / "fixtures.json", {"tasks": fixtures, "targets": targets})
    return fixtures, targets


def snapshot(api_url: str, database: Path, run_dir: Path, name: str) -> dict[str, Any]:
    with urlopen(f"{api_url}{smoke.TASKS_PATH}", timeout=15) as response:
        tasks = json.load(response)
    ensure(isinstance(tasks, list), "任务列表 API 未返回列表。")
    by_id = {task["id"]: task for task in tasks}
    ensure(len(by_id) == len(tasks), "任务列表包含重复编号。")
    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        rows = connection.execute(
            "SELECT id, due_date, start_date, end_date FROM project_tasks WHERE workspace_id = ? ORDER BY id",
            (smoke.WORKSPACE_ID,),
        ).fetchall()
    persisted = {row["id"]: dict(row) for row in rows}
    ensure(by_id.keys() == persisted.keys(), "API 与 SQLite 任务集合不一致。")
    for task_id, task in by_id.items():
        for api_field, column in (("dueDate", "due_date"), ("startDate", "start_date"), ("endDate", "end_date")):
            ensure((task.get(api_field) or "") == (persisted[task_id][column] or ""),
                   f"{name} 的 API/SQLite 日期不一致：{task_id}.{api_field}")
    write_json(run_dir / f"{name}.json", {"api": by_id, "sqlite": persisted})
    return by_id


def verify_state(before: dict[str, Any], after: dict[str, Any], changed: dict[str, dict[str, str]]) -> None:
    ensure(before.keys() == after.keys(), "改期意外新增或删除了任务。")
    for task_id, original in before.items():
        current = after[task_id]
        expected = changed.get(task_id, {})
        for field, value in original.items():
            if field == "updatedAt" and expected:
                continue
            ensure(current.get(field) == expected.get(field, value),
                   f"任务 {task_id}.{field} 意外变化：{value!r} -> {current.get(field)!r}")


async def run_browser(web_url: str, api_url: str, database: Path, run_dir: Path,
                      executable: Path | None, fixtures: dict[str, Any], targets: dict[str, Any],
                      baseline: dict[str, Any], today: date, report: dict[str, Any]) -> None:
    from playwright.async_api import Error as PlaywrightError
    from playwright.async_api import async_playwright, expect

    errors: dict[str, list[Any]] = {"console.error": [], "pageerror": [], "http5xx": []}
    expected_failures: dict[str, list[Any]] = {"console.error": [], "requestfailed": []}
    browser_log: list[dict[str, Any]] = []
    network_log: list[dict[str, Any]] = []
    mutations: list[dict[str, Any]] = []
    changed: dict[str, dict[str, str]] = {}
    phase = "success"
    failure_path = f"{smoke.TASKS_PATH}/{fixtures['cancel']['id']}"
    report.update(browserErrors=errors, expectedNetworkFailure=expected_failures,
                  taskMutations=mutations, checks=[], screenshots=[], browserTimezone=BROWSER_TIMEZONE)
    expect.set_options(timeout=30_000)

    def timestamp() -> str:
        return datetime.now(UTC).isoformat()

    def record_console(message: Any) -> None:
        expected = (phase == "expected-network-failure" and message.type == "error"
                    and "net::ERR_CONNECTION_RESET" in message.text
                    and urlsplit(message.location.get("url", "")).path == failure_path)
        entry = {"at": timestamp(), "type": message.type, "text": message.text,
                 "location": message.location, "expectedFailure": expected, "phase": phase}
        browser_log.append(entry)
        if message.type == "error":
            (expected_failures if expected else errors)["console.error"].append(entry)

    def record_error(error: Any) -> None:
        entry = {"at": timestamp(), "type": "pageerror", "text": str(error)}
        browser_log.append(entry)
        errors["pageerror"].append(entry)

    def record_request(request: Any) -> None:
        path = urlsplit(request.url).path
        entry = {"at": timestamp(), "type": "request", "method": request.method,
                 "url": request.url, "resourceType": request.resource_type, "body": request.post_data}
        network_log.append(entry)
        if request.method in {"PATCH", "PUT", "POST", "DELETE"} and path in {
            f"{smoke.TASKS_PATH}/{task['id']}" for task in fixtures.values()
        }:
            mutations.append({"method": request.method, "path": path, "body": request.post_data_json,
                              "expectedFailure": phase == "expected-network-failure" and path == failure_path})

    def record_response(response: Any) -> None:
        entry = {"at": timestamp(), "type": "response", "method": response.request.method,
                 "url": response.url, "status": response.status}
        network_log.append(entry)
        if response.status >= 500:
            errors["http5xx"].append(entry)

    def record_request_failure(request: Any) -> None:
        expected = (phase == "expected-network-failure" and request.method == "PATCH"
                    and urlsplit(request.url).path == failure_path
                    and request.failure == "net::ERR_CONNECTION_RESET")
        entry = {"at": timestamp(), "type": "requestfailed", "method": request.method,
                 "url": request.url, "failure": request.failure, "expectedFailure": expected, "phase": phase}
        network_log.append(entry)
        if expected:
            expected_failures["requestfailed"].append(entry)
        else:
            errors.setdefault("requestfailed", []).append(entry)

    async with async_playwright() as playwright:
        browser_path = smoke.find_browser(playwright, executable)
        report["browserExecutable"] = str(browser_path)
        browser = await playwright.chromium.launch(
            executable_path=str(browser_path), headless=True, args=["--no-sandbox"],
        )
        context = None
        page = None
        tracing = False
        try:
            context = await browser.new_context(timezone_id=BROWSER_TIMEZONE, viewport={"width": 1440, "height": 1100})
            await context.tracing.start(screenshots=True, snapshots=True, sources=True)
            tracing = True
            context.on("request", record_request)
            context.on("response", record_response)
            context.on("requestfailed", record_request_failure)
            page = await context.new_page()
            page.set_default_timeout(30_000)
            page.on("console", record_console)
            page.on("pageerror", record_error)
            calendar = page.get_by_test_id("task-due-calendar")
            details = calendar.get_by_test_id("calendar-task-details")
            editor = details.get_by_test_id("calendar-schedule-editor")
            start_input = editor.get_by_test_id("calendar-schedule-start-date")
            end_input = editor.get_by_test_id("calendar-schedule-end-date")

            async def screenshot(name: str) -> None:
                await page.screenshot(path=str(run_dir / name), full_page=True)
                report["screenshots"].append(name)

            async def open_calendar() -> None:
                if not await calendar.is_visible():
                    async with page.expect_response(lambda response:
                        urlsplit(response.url).path == smoke.TASKS_PATH
                        and response.request.method == "GET" and response.status == 200
                    ):
                        await page.get_by_role("button", name="任务日历", exact=True).click()
                await expect(calendar).to_be_visible()

            async def verify_visible_position(task: dict[str, Any]) -> None:
                due = date.fromisoformat(task["dueDate"])
                event = calendar.locator(f'.task-calendar-event[data-task-id="{task["id"]}"]')
                await expect(event).to_have_count(1)
                await expect(event).to_be_visible()
                cell_label = await event.evaluate(
                    "element => element.closest('[role=gridcell]')?.getAttribute('aria-label')",
                )
                ensure(cell_label == smoke.format_date(due) + ("，今天" if due == today else ""),
                       f"日历任务 {task['id']} 仍在错误日期：{cell_label}")
                await expect(event).to_have_attribute("aria-label", re.compile(
                    rf"截止日期 {task['dueDate']}$",
                ))

            async def verify_position(task: dict[str, Any], period: str = "week") -> None:
                await show_task_date(calendar, date.fromisoformat(task["dueDate"]), period, today)
                await verify_visible_position(task)

            async def verify_details(task: dict[str, Any]) -> None:
                await expect(details).to_be_visible()
                await expect(details.locator("h4")).to_have_text(task["title"])
                await expect(details).to_contain_text(f"截止日期：{task['dueDate']}")
                await expect(details.get_by_test_id("calendar-task-schedule")).to_have_text(
                    f"任务排期：{task['startDate']} 至 {task['endDate']}",
                )

            async def select_task(task: dict[str, Any]) -> None:
                await verify_position(task)
                await calendar.locator(f'.task-calendar-event[data-task-id="{task["id"]}"]').click()
                await verify_details(task)
                await expect(editor).to_have_count(0)

            async def edit_task(task: dict[str, Any]) -> None:
                await details.get_by_test_id("calendar-schedule-edit").click()
                await expect(editor).to_be_visible()
                await expect(start_input).to_have_value(task["startDate"])
                await expect(end_input).to_have_value(task["endDate"])

            async def verify_original(task: dict[str, Any], name: str) -> None:
                await details.get_by_test_id("calendar-task-original").click()
                row = page.locator(f"#project-task-{task['id']}")
                await expect(row).to_be_visible()
                await expect(row.locator(".meeting-task-title")).to_have_text(task["title"])
                await expect(row).to_contain_text(f"截止日期：{task['dueDate']}")
                await expect(row).to_contain_text(f"任务排期：{task['startDate']} 至 {task['endDate']}")
                await screenshot(name)
                await open_calendar()

            async def reschedule(key: str, number: str) -> dict[str, Any]:
                task = fixtures[key]
                new_start, new_end = targets[key]
                await select_task(task)
                await screenshot(f"{number}-{key}-before.png")
                await edit_task(task)
                await start_input.fill(new_start)
                await end_input.fill(new_end)
                await screenshot(f"{number}-{key}-draft.png")
                mutation_count = len(mutations)
                async with page.expect_response(lambda response:
                    urlsplit(response.url).path == f"{smoke.TASKS_PATH}/{task['id']}"
                    and response.request.method == "PATCH"
                ) as response_info:
                    await editor.get_by_test_id("calendar-schedule-save").click()
                response = await response_info.value
                ensure(response.status == 200, f"{key} 改期 API 失败：{response.status} {await response.text()}")
                updated = await response.json()
                expected_dates = {"startDate": new_start, "endDate": new_end, "dueDate": new_end}
                expected_payload = {"actorId": smoke.ACTOR_ID, **expected_dates}
                ensure(len(mutations) == mutation_count + 1, f"{key} 没有使用一次原子任务修改。")
                ensure(mutations[-1]["body"] == expected_payload, f"{key} PATCH 日期不完整：{mutations[-1]}")
                for field, expected in expected_dates.items():
                    ensure(updated.get(field) == expected, f"{key} 保存响应 {field} 不正确：{updated!r}")
                changed[task["id"]] = expected_dates
                await expect(editor).to_have_count(0)
                await verify_details(updated)
                await expect(details.get_by_role("status")).to_have_text("任务排期已保存。")
                await verify_visible_position(updated)
                await screenshot(f"{number}-{key}-new-position.png")
                await show_task_date(calendar, date.fromisoformat(task["dueDate"]), "week", today)
                old_cell = calendar.get_by_role("gridcell", name=smoke.format_date(date.fromisoformat(task["dueDate"]))
                                               + ("，今天" if task["dueDate"] == today.isoformat() else ""), exact=True)
                await expect(old_cell.locator(f'[data-task-id="{task["id"]}"]')).to_have_count(0)
                await screenshot(f"{number}-{key}-old-position-empty.png")
                await verify_position(updated, "month")
                await screenshot(f"{number}-{key}-month-position.png")
                current = snapshot(api_url, database, run_dir, f"{number}-{key}-saved")
                verify_state(baseline, current, changed)
                await verify_original(updated, f"{number}-{key}-original-task.png")
                report["checks"].append({"scenario": key, "status": "passed", "taskId": task["id"],
                                         "oldDueDate": task["dueDate"], **expected_dates,
                                         "autoNavigated": True,
                                         "mutation": mutations[-1], "response": updated})
                print(f"{key}：一次 PATCH 同步三个日期；新旧位置、周/月视图、详情、API 和 SQLite 一致。", flush=True)
                return updated

            ensure_reference_date(today)
            await page.goto(web_url, wait_until="domcontentloaded")
            browser_date = await page.evaluate("new Date().toLocaleDateString('en-CA')")
            report["browserLocalDate"] = browser_date
            ensure(browser_date == today.isoformat(), "浏览器与种子日期不一致。")
            await expect(page.locator(".app-shell")).to_be_visible()
            await page.locator(".gateway-switch select").select_option("fastapi")
            await open_calendar()
            single = await reschedule("single", "01")
            multi = await reschedule("multi", "02")

            cancel = fixtures["cancel"]
            await select_task(cancel)
            await screenshot("03-cancel-before.png")
            await edit_task(cancel)
            await start_input.fill(targets["cancel"][0])
            await end_input.fill(targets["cancel"][1])
            await screenshot("03-cancel-draft.png")
            mutation_count = len(mutations)
            await editor.get_by_test_id("calendar-schedule-cancel").click()
            await expect(editor).to_have_count(0)
            await verify_details(cancel)
            await verify_position(cancel)
            await edit_task(cancel)
            await screenshot("03-cancel-reopened-original-values.png")
            await editor.get_by_test_id("calendar-schedule-cancel").click()
            await details.get_by_role("button", name="关闭任务详情", exact=True).click()
            await select_task(cancel)
            await edit_task(cancel)
            await expect(start_input).not_to_have_value(targets["cancel"][0])
            await expect(end_input).not_to_have_value(targets["cancel"][1])
            await editor.get_by_test_id("calendar-schedule-cancel").click()
            await show_task_date(calendar, date.fromisoformat(targets["cancel"][1]), "week", today)
            await expect(calendar.locator(f'.task-calendar-event[data-task-id="{cancel["id"]}"]')).to_have_count(0)
            ensure(len(mutations) == mutation_count, "取消操作不应产生任务修改请求。")
            after_cancel = snapshot(api_url, database, run_dir, "03-after-cancel")
            verify_state(baseline, after_cancel, changed)
            report["checks"].append({"scenario": "cancel", "status": "passed", "taskId": cancel["id"],
                                     "mutationCount": len(mutations) - mutation_count,
                                     "persistedDates": {field: cancel[field] for field in ("startDate", "endDate", "dueDate")}})
            print("取消：零 PATCH、日期与旧位置不变，关闭重开后无残留草稿。", flush=True)

            await select_task(cancel)
            await edit_task(cancel)
            await start_input.fill(targets["cancel"][0])
            await end_input.fill(targets["cancel"][1])
            await screenshot("04-failure-draft.png")
            mutation_count = len(mutations)

            async def interrupt_save(route: Any) -> None:
                if route.request.method == "PATCH":
                    await route.abort("connectionreset")
                else:
                    await route.continue_()

            phase = "expected-network-failure"
            await page.route(f"**{failure_path}", interrupt_save)
            try:
                async with page.expect_event("requestfailed", predicate=lambda request:
                    request.method == "PATCH" and urlsplit(request.url).path == failure_path
                ):
                    await editor.get_by_test_id("calendar-schedule-save").click()
                await expect(editor.get_by_role("alert")).to_contain_text("未保存")
                await expect(start_input).to_have_value(targets["cancel"][0])
                await expect(end_input).to_have_value(targets["cancel"][1])
                await expect(editor.get_by_test_id("calendar-schedule-save")).to_be_enabled()
                await verify_details(cancel)
                await verify_visible_position(cancel)
                await screenshot("04-failure-unsaved-inputs-preserved.png")
                await page.wait_for_load_state("networkidle")
                ensure(len(mutations) == mutation_count + 1 and mutations[-1]["expectedFailure"],
                       "断网场景应只有一次预期失败的 PATCH。")
                ensure(mutations[-1]["body"] == {"actorId": smoke.ACTOR_ID,
                       "startDate": targets["cancel"][0], "endDate": targets["cancel"][1],
                       "dueDate": targets["cancel"][1]}, "失败保存没有提交完整原子日期。")
                ensure(len(expected_failures["requestfailed"]) == 1, "未观察到预期的真实网络中断。")
                after_failure = snapshot(api_url, database, run_dir, "04-after-network-failure")
                verify_state(baseline, after_failure, changed)
                report["checks"].append({"scenario": "network-failure-keeps-draft", "status": "passed",
                                         "taskId": cancel["id"], "draftPreserved": True,
                                         "savedDatesUnchanged": True, "unsavedMessage": True})
            finally:
                await page.unroute(f"**{failure_path}", interrupt_save)
                phase = "success"
            await editor.get_by_test_id("calendar-schedule-cancel").click()
            await expect(editor).to_have_count(0)
            await verify_original(cancel, "04-failure-original-task-unchanged.png")
            print("断网：仅目标 PATCH 被中断；明确未保存、保留草稿，详情/API/SQLite 不变。", flush=True)

            await page.reload(wait_until="domcontentloaded")
            await expect(page.locator(".app-shell")).to_be_visible()
            await expect(page.locator(".gateway-switch select")).to_have_value("fastapi")
            await open_calendar()
            for key, task in (("single", single), ("multi", multi), ("cancel", cancel)):
                await select_task(task)
                await edit_task(task)
                await screenshot(f"05-refresh-{key}-persisted.png")
                await editor.get_by_test_id("calendar-schedule-cancel").click()
                await verify_original(task, f"05-refresh-{key}-original-task.png")
            final = snapshot(api_url, database, run_dir, "05-final")
            verify_state(baseline, final, changed)
            successful = [mutation for mutation in mutations if not mutation["expectedFailure"]]
            report.update(successfulPatchCount=len(successful), attemptedPatchCount=len(mutations))
            ensure(len(mutations) == 3 and len(successful) == 2,
                   f"应恰好发生两次成功与一次预期断网的原子改期 PATCH：{mutations!r}")
            report["checks"].append({"scenario": "refresh-and-reopen", "status": "passed",
                                     "taskIds": [single["id"], multi["id"], cancel["id"]]})
            ensure_reference_date(today)
            ensure(not any(errors.values()), f"浏览器出现错误：{errors!r}")
            print("刷新与离开重开：三个任务的编辑器、原任务详情、API 和持久化日期完全一致。", flush=True)
        except (
            PlaywrightError,
            AssertionError,
            RuntimeError,
            OSError,
            HTTPException,
            ValueError,
            TypeError,
            KeyError,
            IndexError,
            sqlite3.Error,
        ):
            if page is not None:
                try:
                    await page.screenshot(path=str(run_dir / "failure.png"), full_page=True, timeout=5_000)
                    (run_dir / "failure-page.txt").write_text(await page.locator("body").inner_text(timeout=5_000), encoding="utf-8")
                    report["failureUrl"] = page.url
                except (PlaywrightError, OSError) as diagnostic_error:
                    report["diagnosticError"] = str(diagnostic_error)
            raise
        finally:
            try:
                if context is not None:
                    try:
                        if tracing:
                            await context.tracing.stop(path=str(run_dir / "trace.zip"))
                    finally:
                        await context.close()
            finally:
                await browser.close()
                report["browserClosed"] = True
                report["errorCounts"] = {key: len(value) for key, value in errors.items()}
                report["expectedFailureCounts"] = {key: len(value) for key, value in expected_failures.items()}
                write_json(run_dir / "browser.json", browser_log)
                write_json(run_dir / "network.json", network_log)
                write_json(run_dir / "mutations.json", mutations)
    ensure(not any(errors.values()), f"浏览器清理期间出现错误：{errors!r}")
    print("成功路径 console.error=0，pageerror=0，HTTP 5xx=0；预期断网单独计数。", flush=True)


def main() -> int:
    parser = argparse.ArgumentParser(description="真实验证任务日历改期、取消、断网保留草稿、刷新及详情；保留日志、截图、trace 与脱敏报告。")
    parser.add_argument("--output-dir", type=Path, help="当前 TMPDIR 内的空目录；默认创建带时间戳的独立证据目录")
    parser.add_argument("--browser-executable", type=Path, help="复用现有 Chromium；不下载浏览器或安装依赖")
    args = parser.parse_args()
    from playwright.async_api import Error as PlaywrightError

    if not os.environ.get("TMPDIR"):
        parser.error("必须设置 TMPDIR；所有运行产物仅写入该目录。")
    temporary_root = Path(os.environ["TMPDIR"]).resolve()
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S.%fZ")
    run_dir = (args.output_dir or temporary_root / f"orgflow-calendar-reschedule-{stamp}").resolve()
    if run_dir == temporary_root or not run_dir.is_relative_to(temporary_root):
        parser.error("--output-dir 必须是当前 TMPDIR 下的独立目录。")
    if run_dir.exists() and (not run_dir.is_dir() or any(run_dir.iterdir())):
        parser.error(f"证据目录必须为空，避免覆盖：{run_dir}")
    run_dir.mkdir(parents=True, exist_ok=True)
    sys.dont_write_bytecode = True
    report: dict[str, Any] = {"status": "running", "startedAt": datetime.now(UTC).isoformat(), "outputDir": str(run_dir)}
    result = 1
    print(f"日历内联改期 smoke 证据目录：{run_dir}", flush=True)
    with (
        (run_dir / "smoke.log").open("w", encoding="utf-8", buffering=1) as log_handle,
        redirect_stdout(log_handle), redirect_stderr(log_handle),
    ):
        try:
            ensure((smoke.ROOT / "node_modules/vite").is_dir(), "缺少已安装的 Vite，本脚本不会安装依赖。")
            with services(run_dir, report) as (api_url, web_url, database):
                today = datetime.now(ZoneInfo(BROWSER_TIMEZONE)).date()
                report["referenceDate"] = today.isoformat()
                fixtures, targets = seed_tasks(api_url, today, run_dir)
                report["fixtures"] = {key: task["id"] for key, task in fixtures.items()}
                baseline = snapshot(api_url, database, run_dir, "00-baseline")
                with browser_tempdir(run_dir):
                    asyncio.run(run_browser(web_url, api_url, database, run_dir, args.browser_executable,
                                            fixtures, targets, baseline, today, report))
                ensure_reference_date(today)
            ensure(report["servicesStopped"] and report["browserClosed"], "浏览器或隔离服务未干净退出。")
            report["status"] = "passed"
            result = 0
        except (
            PlaywrightError,
            AssertionError,
            RuntimeError,
            OSError,
            HTTPException,
            ValueError,
            TypeError,
            KeyError,
            IndexError,
            sqlite3.Error,
            subprocess.SubprocessError,
        ) as error:
            report.update(status="failed", error=str(error))
            traceback.print_exc()
            for log_name in ("backend.log", "vite.log"):
                log_path = run_dir / log_name
                if log_path.is_file():
                    print(f"{log_name}：\n{log_path.read_text(errors='replace')[-6_000:]}")
        finally:
            report["finishedAt"] = datetime.now(UTC).isoformat()
            write_json(run_dir / "report.json", report)
            write_json(run_dir / "public-report.json", public_report(report))
    print(f"日历内联改期 smoke {'通过' if result == 0 else '失败'}；证据保留在 {run_dir}")
    if result:
        print(f"详情：{run_dir / 'smoke.log'}", file=sys.stderr)
    return result


if __name__ == "__main__":
    raise SystemExit(main())
