"""通过真实 FastAPI、Vite 和现有 Chromium 验证项目日历筛选及 CSV 导出。"""

from __future__ import annotations

import argparse
import asyncio
import codecs
import csv
import io
import json
import os
import subprocess
import sys
import tempfile
from collections import Counter
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.request import urlopen

if __package__:
    from . import smoke_task_calendar as smoke
else:
    import smoke_task_calendar as smoke


HEADERS = ["项目", "任务", "负责人", "状态", "开始日期", "结束日期", "截止日期", "已记录工时（小时）"]
TASK_BUTTONS = ".timeline-task-name, .timeline-unscheduled-open"
MAIN_TASK_BUTTONS = ".timeline-board-panel .timeline-task-name"
SIDEBAR_TASK_BUTTONS = ".timeline-unscheduled-panel .timeline-unscheduled-open"
WORKSPACE_PATH = f"/api/workspaces/{smoke.WORKSPACE_ID}"


def ensure(condition: Any, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


def get_json(url: str) -> Any:
    with urlopen(url, timeout=20) as response:
        return json.load(response)


def snapshot(api_url: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    tasks = get_json(f"{api_url}{smoke.TASKS_PATH}?actorId={smoke.ACTOR_ID}")
    entries = get_json(f"{api_url}{WORKSPACE_PATH}/time-entries?actorId={smoke.ACTOR_ID}")
    ensure(isinstance(tasks, list) and isinstance(entries, list), "任务或工时 API 未返回列表")
    return tasks, entries


def create_entry(api_url: str, task_id: str, today: date, minutes: int) -> dict[str, Any]:
    entry = smoke.request_json(
        f"{api_url}{WORKSPACE_PATH}/time-entries", "POST",
        {"actorId": smoke.ACTOR_ID, "taskId": task_id, "date": today.isoformat(),
         "durationMinutes": minutes, "description": f"虚构 CSV 冒烟工时 {minutes} 分钟"},
    )
    ensure(entry.get("status") == "completed" and entry.get("durationMinutes") == minutes,
           f"工时创建结果不正确：{entry!r}")
    return entry


def seed_tasks(api_url: str, today: date, suffix: str) -> dict[str, Any]:
    week_start = today - timedelta(days=today.weekday())
    passage = f"虚构项目 CSV 筛选测试来源，禁止用于真实业务：{suffix}"
    projects = []
    for title in (f'虚构,项目 "CSV" {suffix}', f"虚构第二项目 {suffix}"):
        project = smoke.request_json(
            f"{api_url}{WORKSPACE_PATH}/meetings", "POST",
            {"title": title, "meetingDate": today.isoformat(), "notes": passage,
             "createdBy": smoke.ACTOR_ID},
        )
        ensure(project.get("id"), f"虚构项目创建失败：{project!r}")
        projects.append(project)
    specs = [
        ("monday", f'虚构周一,任务 "转义"\n换行 {suffix}', "mem_lin", 0, 0, 1, "open", [75, 30]),
        ("sunday", f"虚构周日已完成 {suffix}", "mem_lin", 6, 6, 6, "completed", [135]),
        ("unscheduled", f"虚构未排期任务 {suffix}", "mem_zhou", 2, None, None, "open", [50]),
        ("previous", f"虚构上周边界任务 {suffix}", "mem_lin", -1, None, None, "open", []),
        ("next_open", f"虚构下周进行中 {suffix}", "mem_lin", 7, 7, 8, "open", []),
        ("next_completed", f"虚构下周已完成 {suffix}", "mem_lin", 11, 10, 11, "completed", [45, 30]),
        ("overlap", f"虚构排期重叠任务 {suffix}", "mem_zhou", 14, 3, 4, "open", []),
        ("secondary", f"虚构第二项目任务 {suffix}", "mem_lin", 3, 3, 3, "open", [20]),
    ]
    tasks_by_key = {}
    for project, project_specs in ((projects[0], specs[:-1]), (projects[1], specs[-1:])):
        created = smoke.request_json(
            f"{api_url}{WORKSPACE_PATH}/meetings/{project['id']}/tasks", "POST",
            {"actorId": smoke.ACTOR_ID, "tasks": [
                {"title": title, "assigneeId": assignee, "dueDate": (week_start + timedelta(days=due)).isoformat(),
                 "sourcePassage": passage}
                for _, title, assignee, due, _, _, _, _ in project_specs
            ]},
        ).get("created", [])
        ensure(len(created) == len(project_specs), f"虚构任务创建数量不正确：{created!r}")
        for spec, task in zip(project_specs, created):
            key, title, _, due, start, end, status, durations = spec
            ensure(task.get("title") == title and task.get("dueDate") == (week_start + timedelta(days=due)).isoformat(),
                   f"虚构任务创建内容不正确：{task!r}")
            task = smoke.request_json(
                f"{api_url}{smoke.TASKS_PATH}/{task['id']}", "PATCH",
                {"actorId": smoke.ACTOR_ID, "status": status,
                 "startDate": (week_start + timedelta(days=start)).isoformat() if start is not None else None,
                 "endDate": (week_start + timedelta(days=end)).isoformat() if end is not None else None},
            )
            tasks_by_key[key] = task
            for minutes in durations:
                create_entry(api_url, task["id"], today, minutes)
    running = smoke.request_json(
        f"{api_url}{WORKSPACE_PATH}/time-entries/start", "POST",
        {"actorId": smoke.ACTOR_ID, "taskId": tasks_by_key["monday"]["id"]},
    )
    ensure(running.get("status") == "running" and running.get("durationMinutes") == 0,
           f"运行中计时创建失败：{running!r}")
    print("已通过公开 API 准备 2 个虚构项目、8 项任务、已完成工时及运行中计时。", flush=True)
    return {"project": projects[0]["id"], "tasks": tasks_by_key}


def matches_date_range(task: dict[str, Any], start: date | None, end: date | None) -> bool:
    first, last = start.isoformat() if start else "", end.isoformat() if end else ""
    due_date = task.get("dueDate") or ""
    due_in_range = bool(due_date and (not first or due_date >= first) and (not last or due_date <= last))
    scheduled = task.get("startDate") and task.get("endDate")
    schedule_in_range = bool(scheduled and (not first or task["endDate"] >= first)
                             and (not last or task["startDate"] <= last))
    return due_in_range or schedule_in_range


def expected_views(tasks: list[dict[str, Any]], display_start: date, display_end: date,
                   project: str = "all", assignee: str = "all", status: str = "all",
                   export_start: date | None = None, export_end: date | None = None,
                   has_date_filter: bool = False) -> dict[str, list[dict[str, Any]]]:
    filtered = [task for task in tasks
                if (project == "all" or task["meetingId"] == project)
                and (assignee == "all" or task["assigneeId"] == assignee)
                and (status == "all" or task["status"] == status)]
    range_start = export_start if has_date_filter else display_start
    range_end = export_end if has_date_filter else display_end
    csv_tasks = [task for task in filtered if matches_date_range(task, range_start, range_end)]
    csv_ids = {task["id"] for task in csv_tasks}
    return {
        "main": [task for task in csv_tasks if matches_date_range(task, display_start, display_end)],
        "sidebar": [task for task in filtered
                    if (not task.get("startDate") or not task.get("endDate"))
                    and (not has_date_filter or task["id"] in csv_ids)],
        "csv": csv_tasks,
    }


def completed_minutes(entries: list[dict[str, Any]], task_id: str) -> int:
    return sum(entry["durationMinutes"] for entry in entries
               if entry["taskId"] == task_id and entry["status"] == "completed")


async def verify_visible(view: Any, expected: dict[str, list[dict[str, Any]]],
                         entries: list[dict[str, Any]]) -> None:
    from playwright.async_api import expect

    main_titles = [task["title"] for task in expected["main"]]
    sidebar_titles = [task["title"] for task in expected["sidebar"]]
    ensure(len(set(main_titles)) == len(main_titles) and len(set(sidebar_titles)) == len(sidebar_titles),
           "同一日历区域内的任务标题必须唯一")
    selectors = {
        "main": f".project-timeline-view {MAIN_TASK_BUTTONS}",
        "sidebar": f".project-timeline-view {SIDEBAR_TASK_BUTTONS}",
    }
    try:
        await view.page.wait_for_function(
            """({selectors, mainTitles, sidebarTitles}) => {
              const titlesFor = selector => Array.from(document.querySelectorAll(selector), item => item.textContent).sort();
              return JSON.stringify(titlesFor(selectors.main)) === JSON.stringify([...mainTitles].sort()) &&
                JSON.stringify(titlesFor(selectors.sidebar)) === JSON.stringify([...sidebarTitles].sort());
            }""",
            arg={"selectors": selectors, "mainTitles": main_titles, "sidebarTitles": sidebar_titles},
            timeout=5_000,
        )
    except Exception as exc:
        actual_main = await view.locator(MAIN_TASK_BUTTONS).all_text_contents()
        actual_sidebar = await view.locator(SIDEBAR_TASK_BUTTONS).all_text_contents()
        raise RuntimeError(
            "主日历/未排期侧栏与 API 日期/项目/负责人/状态筛选结果不一致："
            f"主日历期望 {main_titles!r}，实际 {actual_main!r}；"
            f"侧栏期望 {sidebar_titles!r}，实际 {actual_sidebar!r}"
        ) from exc

    for region_name, selector in (("main", MAIN_TASK_BUTTONS), ("sidebar", SIDEBAR_TASK_BUTTONS)):
        region_tasks = expected[region_name]
        buttons = view.locator(selector)
        tasks_by_title = {task["title"]: task for task in region_tasks}
        for index, title in enumerate(await buttons.all_text_contents()):
            task = tasks_by_title[title]
            label = buttons.nth(index).locator("..")
            await expect(label).to_contain_text(task["assigneeName"])
            await expect(label).to_contain_text("已完成" if task["status"] == "completed" else "进行中")
            await expect(label).to_contain_text(f"已记录工时：{completed_minutes(entries, task['id']) / 60:.2f} 小时")
            await expect(label).to_contain_text(task.get("dueDate") or "")
    await expect(view.get_by_text(
        f"符合日期范围的任务：{len(expected['csv'])} 项。CSV 包含全部筛选结果，日历按当前周或月展示。",
        exact=True,
    )).to_be_visible()
    export_button = view.get_by_role("button", name="导出 CSV", exact=True)
    if expected["csv"]:
        await expect(export_button).to_be_enabled()
    else:
        await expect(export_button).to_be_disabled()
    await expect(view.locator('[role="alert"]')).to_have_count(0)


async def verify_range(view: Any, start: date, end: date, period: str) -> None:
    from playwright.async_api import expect

    heading = (f"{start.year} 年 {start.month} 月" if period == "month" else
               f"{start.year}年{start.month}月{start.day}日 – {end.month}月{end.day}日")
    await expect(view.locator(".timeline-range-controls strong")).to_have_text(heading)
    await expect(view.locator(".timeline-period-switch").get_by_role(
        "button", name="月" if period == "month" else "周", exact=True)).to_have_class("active")
    await expect(view.locator(".timeline-day-heading")).to_have_count((end - start).days + 1)


async def check_download(view: Any, expected: dict[str, list[dict[str, Any]]], entries: list[dict[str, Any]],
                         start: date, end: date) -> None:
    ensure(expected["csv"], "下载检查必须具有可见任务")
    await verify_visible(view, expected, entries)
    async with view.page.expect_download(timeout=30_000) as download_info:
        await view.get_by_role("button", name="导出 CSV", exact=True).click()
    download = await download_info.value
    ensure(download.suggested_filename == f"项目日历-{start.isoformat()}-{end.isoformat()}.csv",
           f"CSV 文件名与当前时段不一致：{download.suggested_filename}")
    download_path = await download.path()
    ensure(download_path, "浏览器未提供 CSV 下载文件")
    contents = Path(download_path).read_bytes()
    ensure(contents.startswith(codecs.BOM_UTF8), "CSV 缺少 UTF-8 BOM")
    text = contents.decode("utf-8-sig")
    rows = list(csv.reader(io.StringIO(text, newline=""), strict=True))
    ensure(rows and rows[0] == HEADERS, f"CSV 中文列名或列顺序不正确：{rows[:1]!r}")
    expected_rows = [
        [task["meetingTitle"], task["title"], task["assigneeName"],
         "已完成" if task["status"] == "completed" else "进行中",
         task.get("startDate") or "", task.get("endDate") or "", task.get("dueDate") or "",
         f"{completed_minutes(entries, task['id']) / 60:.2f}"]
        for task in expected["csv"]
    ]
    ensure(Counter(map(tuple, rows[1:])) == Counter(map(tuple, expected_rows)),
           f"CSV 与当前可见任务及真实 API 工时不同：\n期望 {expected_rows!r}\n实际 {rows[1:]!r}")
    ensure([row[6] for row in rows[1:]] == sorted(row[6] for row in expected_rows), "CSV 未按截止日期排序")
    serialized = io.StringIO(newline="")
    csv.writer(serialized, quoting=csv.QUOTE_ALL, lineterminator="\r\n").writerows(rows)
    canonical = serialized.getvalue()
    ensure(text in (canonical, canonical.removesuffix("\r\n")), "CSV 引号、转义或 CRLF 记录分隔符不正确")
    print(f"CSV 通过：{len(expected['csv'])} 项任务，{start.isoformat()} 至 {end.isoformat()}，列、转义和工时完全一致。", flush=True)


async def check_details(view: Any, task: dict[str, Any], entries: list[dict[str, Any]]) -> None:
    from playwright.async_api import expect

    titles = await view.locator(TASK_BUTTONS).all_text_contents()
    await view.locator(TASK_BUTTONS).nth(titles.index(task["title"])).click()
    details = view.locator(".timeline-task-details")
    await expect(details.locator("h4").first).to_have_text(task["title"])
    task_entries = [entry for entry in entries if entry["taskId"] == task["id"]]
    minutes = completed_minutes(entries, task["id"])
    duration = f"{minutes // 60} 小时 {minutes % 60} 分" if minutes >= 60 else f"{minutes} 分"
    await expect(details.locator(".task-time-heading")).to_contain_text(f"{len(task_entries)} 条记录 · 累计 {duration}")
    await details.get_by_role("button", name="关闭任务详情", exact=True).click()


async def open_timeline(page: Any, frontend_url: str, reload: bool = False) -> Any:
    from playwright.async_api import expect

    if reload:
        await page.reload(wait_until="domcontentloaded")
    else:
        await page.goto(frontend_url, wait_until="domcontentloaded")
    await expect(page.locator(".app-shell")).to_be_visible()
    gateway = page.locator(".gateway-switch select")
    if await gateway.input_value() != "fastapi":
        async with page.expect_response(lambda response: response.url.split("?")[0].endswith(
            f"{WORKSPACE_PATH}/snapshot") and response.request.method == "GET" and response.status == 200):
            await gateway.select_option("fastapi")
    await expect(gateway).to_have_value("fastapi")
    async with page.expect_response(lambda response: response.url.split("?")[0].endswith(smoke.TASKS_PATH)
                                    and response.request.method == "GET" and response.status == 200):
        await page.get_by_role("button", name="项目日历", exact=True).click()
    view = page.locator(".project-timeline-view")
    await expect(view).to_be_visible()
    await expect(view.get_by_role("button", name="刷新", exact=True)).to_be_enabled()
    return view


async def run_browser(frontend_url: str, api_url: str, executable: Path | None,
                      fixture: dict[str, Any], today: date) -> None:
    try:
        from playwright.async_api import async_playwright, expect
    except ImportError as exc:
        raise RuntimeError("请使用已安装 Playwright 的 Python 环境；此脚本不会安装浏览器或依赖。") from exc

    console_errors: list[str] = []
    page_errors: list[str] = []
    server_errors: list[str] = []
    week_start = today - timedelta(days=today.weekday())
    week_end = week_start + timedelta(days=6)
    tasks, entries = snapshot(api_url)
    expect.set_options(timeout=30_000)
    os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(Path.home() / ".cache/ms-playwright"))
    async with async_playwright() as playwright:
        browser_path = smoke.find_browser(playwright, executable)
        print(f"复用现有 Chromium：{browser_path}", flush=True)
        browser = await playwright.chromium.launch(executable_path=str(browser_path), headless=True, args=["--no-sandbox"])
        context = None
        try:
            context = await browser.new_context(timezone_id="UTC", viewport={"width": 1440, "height": 1100}, accept_downloads=True)
            context.on("response", lambda response: server_errors.append(f"{response.status} {response.url}")
                       if response.status >= 500 else None)
            page = await context.new_page()
            page.on("pageerror", lambda error: page_errors.append(str(error)))
            page.on("console", lambda message: console_errors.append(message.text) if message.type == "error" else None)
            page.set_default_timeout(30_000)
            smoke.ensure_reference_date(today)
            view = await open_timeline(page, frontend_url)
            await verify_range(view, week_start, week_end, "week")
            await verify_visible(view, expected_views(tasks, week_start, week_end), entries)
            project = fixture["project"]
            project_select = view.get_by_label("按项目筛选", exact=True)
            owner_select = view.get_by_label("按负责人筛选", exact=True)
            status_select = view.get_by_label("按状态筛选", exact=True)
            await project_select.select_option(project)
            current = expected_views(tasks, week_start, week_end, project)
            ensure(len(current["csv"]) == 4, "主项目本周 CSV 应包含四项边界、未排期和重叠任务")
            await check_download(view, current, entries, week_start, week_end)
            await check_details(view, fixture["tasks"]["monday"], entries)
            await owner_select.select_option("mem_lin")
            await verify_visible(view, expected_views(tasks, week_start, week_end, project, "mem_lin"), entries)
            await status_select.select_option("open")
            await check_download(view, expected_views(tasks, week_start, week_end, project, "mem_lin", "open"), entries, week_start, week_end)
            await status_select.select_option("completed")
            await check_download(view, expected_views(tasks, week_start, week_end, project, "mem_lin", "completed"), entries, week_start, week_end)
            await check_details(view, fixture["tasks"]["sunday"], entries)
            await owner_select.select_option("mem_zhou")
            await verify_visible(view, expected_views(tasks, week_start, week_end, project, "mem_zhou", "completed"), entries)
            await status_select.select_option("open")
            await verify_visible(view, expected_views(tasks, week_start, week_end, project, "mem_zhou", "open"), entries)
            await owner_select.select_option("all")
            await status_select.select_option("all")
            date_start = week_start + timedelta(days=3)
            date_end = week_start + timedelta(days=4)
            start_input = view.get_by_label("筛选开始日期", exact=True)
            end_input = view.get_by_label("筛选结束日期", exact=True)
            await start_input.fill(date_start.isoformat())
            await end_input.fill(date_end.isoformat())
            explicit_range = expected_views(tasks, week_start, week_end, project, export_start=date_start,
                                            export_end=date_end, has_date_filter=True)
            await check_download(view, explicit_range, entries,
                                 date_start, date_end)
            await start_input.fill((date_end + timedelta(days=1)).isoformat())
            await expect(view.locator('[role="alert"]')).to_contain_text("筛选结束日期不能早于开始日期。")
            await expect(view.get_by_role("button", name="导出 CSV", exact=True)).to_be_disabled()
            await start_input.fill(date_start.isoformat())
            await end_input.fill("")
            await start_input.fill("")
            await view.locator(".timeline-period-switch").get_by_role("button", name="月", exact=True).click()
            month_start = today.replace(day=1)
            next_month = (month_start + timedelta(days=32)).replace(day=1)
            month_end = next_month - timedelta(days=1)
            await verify_range(view, month_start, month_end, "month")
            await check_download(view, expected_views(tasks, month_start, month_end, project), entries, month_start, month_end)
            await view.get_by_role("button", name="下一时间段", exact=True).click()
            next_month_end = (next_month + timedelta(days=32)).replace(day=1) - timedelta(days=1)
            await verify_range(view, next_month, next_month_end, "month")
            await verify_visible(view, expected_views(tasks, next_month, next_month_end, project), entries)
            await view.get_by_role("button", name="上一时间段", exact=True).click()
            await verify_range(view, month_start, month_end, "month")
            await view.get_by_role("button", name="今天", exact=True).click()
            await view.locator(".timeline-period-switch").get_by_role("button", name="周", exact=True).click()
            await verify_range(view, week_start, week_end, "week")
            await view.get_by_role("button", name="下一时间段", exact=True).click()
            next_start, next_end = week_start + timedelta(days=7), week_end + timedelta(days=7)
            await verify_range(view, next_start, next_end, "week")
            await owner_select.select_option("mem_lin")
            await status_select.select_option("completed")
            await check_download(view, expected_views(tasks, next_start, next_end, project, "mem_lin", "completed"), entries, next_start, next_end)
            changed = fixture["tasks"]["next_completed"]
            smoke.request_json(f"{api_url}{smoke.TASKS_PATH}/{changed['id']}", "PATCH",
                               {"actorId": smoke.ACTOR_ID, "dueDate": next_end.isoformat()})
            create_entry(api_url, changed["id"], today, 15)
            tasks, entries = snapshot(api_url)
            async with page.expect_response(lambda response: response.url.split("?")[0].endswith(smoke.TASKS_PATH)
                                            and response.request.method == "GET" and response.status == 200):
                await view.get_by_role("button", name="刷新", exact=True).click()
            await expect(view.get_by_role("button", name="刷新", exact=True)).to_be_enabled()
            await expect(project_select).to_have_value(project)
            await expect(owner_select).to_have_value("mem_lin")
            await expect(status_select).to_have_value("completed")
            await verify_range(view, next_start, next_end, "week")
            await check_download(view, expected_views(tasks, next_start, next_end, project, "mem_lin", "completed"), entries, next_start, next_end)
            updated = next(task for task in tasks if task["id"] == changed["id"])
            await check_details(view, updated, entries)
            await view.get_by_role("button", name="清除筛选", exact=True).click()
            for select in (project_select, owner_select, status_select):
                await expect(select).to_have_value("all")
            await verify_range(view, week_start, week_end, "week")
            await check_download(view, expected_views(tasks, week_start, week_end), entries, week_start, week_end)
            view = await open_timeline(page, frontend_url, reload=True)
            await verify_visible(view, expected_views(tasks, week_start, week_end), entries)
            await view.get_by_label("按项目筛选", exact=True).select_option(project)
            await view.get_by_label("按负责人筛选", exact=True).select_option("mem_lin")
            await view.get_by_label("按状态筛选", exact=True).select_option("completed")
            await view.get_by_role("button", name="下一时间段", exact=True).click()
            await verify_range(view, next_start, next_end, "week")
            await check_download(view, expected_views(tasks, next_start, next_end, project, "mem_lin", "completed"), entries, next_start, next_end)
            await check_details(view, updated, entries)
            smoke.ensure_reference_date(today)
            ensure(not console_errors and not page_errors and not server_errors, "浏览器存在运行时错误或 HTTP 5xx")
        except Exception as exc:
            diagnostics = [*(f"console.error: {message}" for message in console_errors),
                           *(f"pageerror: {message}" for message in page_errors),
                           *(f"HTTP 5xx: {message}" for message in server_errors)]
            raise RuntimeError(f"{exc}\n" + "\n".join(diagnostics)) from exc
        finally:
            try:
                if context is not None:
                    await context.close()
            finally:
                await browser.close()
    print("项目/负责人/状态/周月筛选、清空、刷新保留条件、CSV 和页面重载持久化均通过。", flush=True)
    print("console.error=0，pageerror=0，HTTP 5xx=0。", flush=True)


def main() -> int:
    parser = argparse.ArgumentParser(description="启动真实应用验证项目日历 CSV；仅复用已有依赖和 Chromium。")
    parser.add_argument("--launch", action="store_true", help="启动真实 FastAPI 和 Vite（默认行为）")
    parser.add_argument("--browser-executable", type=Path, help="现有 Chromium 路径；默认复用 Playwright 缓存")
    args = parser.parse_args()
    if not (smoke.ROOT / "node_modules/vite").is_dir():
        print("找不到已有 Vite 依赖；请先准备项目依赖，此脚本不会执行 npm ci。", file=sys.stderr)
        return 1
    tmp_root = Path(os.environ.get("TMPDIR", tempfile.gettempdir())).resolve()
    tmp_root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="orgflow-project-timeline-csv-", dir=tmp_root) as temporary_dir:
        run_dir = Path(temporary_dir)
        processes: list[subprocess.Popen[bytes]] = []
        try:
            api_port, web_port = smoke.free_port(), smoke.free_port()
            while web_port == api_port:
                web_port = smoke.free_port()
            api_url, web_url = f"http://127.0.0.1:{api_port}", f"http://127.0.0.1:{web_port}"
            database = run_dir / "orgflow.sqlite3"
            env = {**os.environ, "TMPDIR": str(run_dir), "PYTHONDONTWRITEBYTECODE": "1",
                   "NODE_COMPILE_CACHE": str(run_dir / "node-cache"), "ORGFLOW_DB_PATH": str(database),
                   "ORGFLOW_API_TARGET": api_url}
            env["PYTHONPATH"] = os.pathsep.join(filter(None, [str(smoke.ROOT), env.get("PYTHONPATH")]))
            commands = [
                ([sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(api_port)],
                 smoke.ROOT / "backend", f"{api_url}/api/health", "backend.log"),
                (["npm", "run", "dev", "--", "--host", "127.0.0.1", "--port", str(web_port), "--strictPort"],
                 smoke.ROOT, web_url, "vite.log"),
            ]
            for command, cwd, url, log_name in commands:
                log_path = run_dir / log_name
                with log_path.open("wb") as log_handle:
                    process = subprocess.Popen(command, cwd=cwd, env=env, stdout=log_handle,
                                               stderr=subprocess.STDOUT, start_new_session=True)
                processes.append(process)
                smoke.wait_for_server(url, process, log_path)
            print(f"真实 FastAPI：{api_url}；Vite：{web_url}；临时数据库：{database}", flush=True)
            today = datetime.now(UTC).date()
            fixture = seed_tasks(api_url, today, run_dir.name)
            asyncio.run(run_browser(web_url, api_url, args.browser_executable, fixture, today))
        except (OSError, RuntimeError, subprocess.SubprocessError, ValueError, csv.Error) as exc:
            print(f"项目日历 CSV smoke 失败：{exc}", file=sys.stderr)
            for log_name in ("backend.log", "vite.log"):
                log_path = run_dir / log_name
                if log_path.is_file():
                    print(f"{log_name}：\n{log_path.read_text(errors='replace')[-6_000:]}", file=sys.stderr)
            return 1
        finally:
            for process in reversed(processes):
                smoke.stop(process)
    print("项目日历 CSV smoke 通过；浏览器、子进程、临时数据库和日志已清理。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
