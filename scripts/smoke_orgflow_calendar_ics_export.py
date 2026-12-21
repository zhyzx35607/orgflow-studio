"""通过真实 FastAPI、Vite 和 Chromium 验证工作区任务日历 ICS 导出。"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import quote
from urllib.request import urlopen

if __package__:
    from . import smoke_task_calendar as smoke
else:
    import smoke_task_calendar as smoke


def ensure(condition: Any, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


def shift_month(value: date, amount: int) -> date:
    year, month_index = divmod(value.year * 12 + value.month - 1 + amount, 12)
    return date(year, month_index + 1, 1)


def seed_tasks(api_url: str, database: Path, today: date) -> list[dict[str, Any]]:
    week_start = today - timedelta(days=today.weekday())
    month_start = today.replace(day=1)
    month_end = shift_month(month_start, 1) - timedelta(days=1)
    grid_start = month_start - timedelta(days=month_start.weekday())
    grid_end = month_end + timedelta(days=6 - month_end.weekday())
    passage = "来源,分号;反斜线\\与换行\n" + "折叠测试与多字节字符" * 14
    title = "检查,分号;反斜线\\与换行\n折叠测试" + "多字节" * 14
    meeting = smoke.request_json(
        f"{api_url}/api/workspaces/{smoke.WORKSPACE_ID}/meetings", "POST",
        {"title": f"ICS smoke {database.parent.name}", "meetingDate": today.isoformat(),
         "notes": passage, "createdBy": smoke.ACTOR_ID},
    )
    specs = [
        (week_start + timedelta(days=2), title),
        (week_start + timedelta(days=6), "周日任务"),
        (week_start - timedelta(days=1), "周范围之前的任务"),
        (week_start + timedelta(days=7), "周范围之后的任务"),
        (month_start, "月初边界任务"),
        (month_end, "月末边界任务"),
        (grid_start, "月视图首格任务"),
        (grid_end, "月视图末格任务"),
        (grid_start - timedelta(days=1), "月视图范围前任务"),
        (grid_end + timedelta(days=1), "月视图范围后任务"),
        (today, "没有截止日期的任务"),
    ]
    result = smoke.request_json(
        f"{api_url}/api/workspaces/{smoke.WORKSPACE_ID}/meetings/{meeting['id']}/tasks", "POST",
        {"actorId": smoke.ACTOR_ID, "tasks": [
            {"title": task_title, "assigneeId": smoke.ACTOR_ID,
             "dueDate": due.isoformat(), "sourcePassage": passage}
            for due, task_title in specs
        ]},
    )
    created = result.get("created", [])
    ensure(len(created) == len(specs), f"新建任务数量不正确：{result!r}")
    for (due, task_title), task in zip(specs, created):
        ensure(task.get("title") == task_title and task.get("dueDate") == due.isoformat(),
               f"新建任务内容不正确：{task!r}")
    with sqlite3.connect(database) as connection:
        cursor = connection.execute(
            "UPDATE project_tasks SET due_date = NULL WHERE workspace_id = ? AND id = ?",
            (smoke.WORKSPACE_ID, created[-1]["id"]),
        )
        ensure(cursor.rowcount == 1, "无法清除未排期任务的截止日期")
    with urlopen(f"{api_url}{smoke.TASKS_PATH}", timeout=20) as response:
        tasks = json.load(response)
    ensure(isinstance(tasks, list), f"任务列表 API 返回了非列表数据：{tasks!r}")
    tasks_by_id = {task.get("id"): task for task in tasks if task.get("id")}
    for index, (created_task, (due, task_title)) in enumerate(zip(created, specs)):
        task = tasks_by_id.get(created_task["id"])
        expected_due_date = "" if index == len(specs) - 1 else due.isoformat()
        ensure(task is not None and task.get("title") == task_title
               and (task.get("dueDate") or "") == expected_due_date,
               f"任务列表 API 未返回完整的种子任务：{created_task['id']} / {task!r}")
    print(f"已准备 {len(specs)} 条 ICS 边界、转义、折叠及空日期测试任务。")
    return tasks


def parse_calendar(contents: bytes) -> list[dict[str, str]]:
    text = contents.decode("utf-8")
    ensure(text.endswith("\r\n"), "ICS 缺少末尾 CRLF")
    ensure(not re.search(r"[\r\n]", text.replace("\r\n", "")), "ICS 使用了非 CRLF 换行")
    lines: list[str] = []
    for line in text[:-2].split("\r\n"):
        ensure(len(line.encode("utf-8")) <= 75, "ICS 物理行超过 75 octets")
        if line.startswith((" ", "\t")):
            ensure(lines, "ICS 首行不能是折叠续行")
            lines[-1] += line[1:]
        else:
            lines.append(line)
    ensure(lines[:4] == ["BEGIN:VCALENDAR", "VERSION:2.0",
                         "PRODID:-//OrgFlow Studio//Task Due Calendar//ZH", "CALSCALE:GREGORIAN"]
           and lines[-1:] == ["END:VCALENDAR"], "ICS 缺少 VCALENDAR 元数据")
    events: list[dict[str, str]] = []
    current: dict[str, str] | None = None
    timezone: list[str] | None = None
    timezone_seen = False
    for line in lines[4:-1]:
        if line == "BEGIN:VTIMEZONE":
            ensure(current is None and timezone is None and not timezone_seen,
                   "ICS UTC 时区组件重复或发生嵌套")
            timezone = []
        elif timezone is not None:
            if line == "END:VTIMEZONE":
                ensure(len(timezone) == 6 and timezone[:2] == ["TZID:UTC", "BEGIN:STANDARD"]
                       and re.fullmatch(r"DTSTART:\d{8}T\d{6}", timezone[2])
                       and timezone[3:] == ["TZOFFSETFROM:+0000", "TZOFFSETTO:+0000", "END:STANDARD"],
                       f"ICS UTC 时区组件不正确：{timezone!r}")
                timezone = None
                timezone_seen = True
            else:
                timezone.append(line)
        elif line == "BEGIN:VEVENT":
            ensure(current is None, "ICS 事件发生嵌套")
            current = {}
        elif line == "END:VEVENT":
            ensure(current is not None, "ICS 结束了未开始的事件")
            events.append(current)
            current = None
        else:
            ensure(current is not None and ":" in line, f"ICS 事件结构不正确：{line!r}")
            name, value = line.split(":", 1)
            ensure(name not in current, f"ICS 事件包含重复属性：{name}")
            current[name] = value
    ensure(current is None, "ICS 事件缺少 END:VEVENT")
    ensure(timezone is None, "ICS 时区缺少 END:VTIMEZONE")
    ensure(events or timezone_seen, "ICS 至少需要一个组件；空任务应导出 UTC 时区且不添加事件")
    return events


def escape_text(value: str) -> str:
    return (value.replace("\\", "\\\\").replace("\r\n", "\n").replace("\r", "\n")
            .replace("\n", "\\n").replace(";", "\\;").replace(",", "\\,"))


def unescape_text(value: str) -> str:
    return re.sub(r"\\([\\,;nN])", lambda match: "\n" if match[1] in "nN" else match[1], value)


def verify_export(contents: bytes, visible: dict[str, date], tasks: dict[str, dict[str, Any]]) -> None:
    events: dict[str, dict[str, str]] = {}
    for event in parse_calendar(contents):
        description = unescape_text(event.get("DESCRIPTION", ""))
        match = re.match(r"任务 ID: ([^\n]+)", description)
        ensure(match, f"ICS 事件描述缺少任务 ID：{description!r}")
        task_id = match[1]
        ensure(task_id not in events, f"ICS 重复导出了任务：{task_id}")
        events[task_id] = event
    ensure(set(events) == set(visible),
           f"ICS 与日历任务不同：期望 {sorted(visible)}，实际 {sorted(events)}")
    for task_id, due in visible.items():
        task, event = tasks[task_id], events[task_id]
        description = "\n".join([
            f"任务 ID: {task_id}",
            f"定位信息: 工作区 {task['workspaceId']} / 会议 {task['meetingId']}",
            f"会议: {task['meetingTitle']}",
            f"负责人: {task['assigneeName']} ({task['assigneeId']})",
            f"来源: {task['sourcePassage'] or '无'}",
        ])
        workspace_uid = quote(task["workspaceId"], safe="~()*!.'-_")
        task_uid = quote(task_id, safe="~()*!.'-_")
        expected = {
            "UID": f"{workspace_uid}-{task_uid}@orgflow-studio",
            "DTSTART;VALUE=DATE": due.strftime("%Y%m%d"),
            "DTEND;VALUE=DATE": (due + timedelta(days=1)).strftime("%Y%m%d"),
            "SUMMARY": escape_text(task["title"]), "DESCRIPTION": escape_text(description),
        }
        for name, value in expected.items():
            ensure(event.get(name) == value, f"任务 {task_id} 的 {name} 不正确：{event.get(name)!r}")
        ensure(re.fullmatch(r"\d{8}T\d{6}Z", event.get("DTSTAMP", "")),
               f"任务 {task_id} 的 DTSTAMP 格式不正确")


async def snapshot(calendar: Any) -> tuple[dict[str, date], set[date]]:
    cells = await calendar.locator("[role=gridcell]").evaluate_all(
        "elements => elements.map(cell => ({label: cell.getAttribute('aria-label'),"
        "ids: [...cell.querySelectorAll('.task-calendar-event[data-task-id]')]"
        ".map(event => event.getAttribute('data-task-id'))}))"
    )
    visible: dict[str, date] = {}
    grid_dates: set[date] = set()
    for cell in cells:
        match = re.match(r"^(\d{4})年(\d{1,2})月(\d{1,2})日", cell["label"] or "")
        ensure(match, f"无法读取日历日期单元格：{cell!r}")
        due = date(*(int(value) for value in match.groups()))
        grid_dates.add(due)
        for task_id in cell["ids"]:
            ensure(task_id and task_id not in visible, f"日历任务 ID 缺失或重复：{task_id!r}")
            visible[task_id] = due
    ensure(grid_dates, "日历网格没有日期单元格")
    return visible, grid_dates


async def check_download(calendar: Any, tasks: dict[str, dict[str, Any]], empty: bool = False) -> None:
    from playwright.async_api import expect

    _, grid_dates = await snapshot(calendar)
    expected = {task["id"]: date.fromisoformat(task["dueDate"]) for task in tasks.values()
                if task.get("dueDate") and date.fromisoformat(task["dueDate"]) in grid_dates}
    ensure(bool(expected) != empty, f"测试范围的预期任务数量不正确：{len(expected)}")
    await expect(calendar.locator(".task-calendar-event[data-task-id]")).to_have_count(len(expected))
    visible, _ = await snapshot(calendar)
    ensure(visible == expected, f"日历与真实截止日期范围不同：期望 {expected!r}，实际 {visible!r}")
    async with calendar.page.expect_download(timeout=30_000) as download_info:
        await calendar.get_by_role("button", name="导出 ICS", exact=True).click()
    download = await download_info.value
    ensure(download.suggested_filename == "任务截止日历.ics", f"下载文件名不正确：{download.suggested_filename}")
    download_path = await download.path()
    ensure(download_path, "浏览器没有提供 ICS 下载路径")
    verify_export(Path(download_path).read_bytes(), visible, tasks)
    message = "当前显示时段没有任务，已下载空日历文件。" if empty else f"已导出当前显示时段的 {len(visible)} 项任务。"
    await expect(calendar.get_by_role("status")).to_have_text(message)
    print(f"ICS 下载通过：{len(visible)} 个事件与当前显示的任务、日期和来源完全一致。")


async def run_browser(frontend_url: str, executable: Path | None, tasks: list[dict[str, Any]], today: date) -> None:
    try:
        from playwright.async_api import async_playwright, expect
    except ImportError as exc:
        raise RuntimeError("请在 Python 虚拟环境安装 examples/team_time_off/requirements.txt。") from exc

    errors: list[str] = []
    tasks_by_id = {task["id"]: task for task in tasks}
    last_due = max([today, *(date.fromisoformat(task["dueDate"]) for task in tasks if task.get("dueDate"))])
    empty_month = shift_month(last_due, 3)
    expect.set_options(timeout=30_000)
    os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(Path.home() / ".cache/ms-playwright"))
    async with async_playwright() as playwright:
        browser_path = smoke.find_browser(playwright, executable)
        print(f"复用现有 Chromium：{browser_path}")
        browser = await playwright.chromium.launch(
            executable_path=str(browser_path), headless=True, args=["--no-sandbox"]
        )
        context = None
        try:
            context = await browser.new_context(
                timezone_id="UTC", viewport={"width": 1440, "height": 1100}, accept_downloads=True
            )
            context.on("response", lambda response: errors.append(f"HTTP 5xx: {response.status} {response.url}")
                       if response.status >= 500 else None)
            page = await context.new_page()
            page.on("pageerror", lambda error: errors.append(f"pageerror: {error}"))
            page.on("console", lambda message: errors.append(f"console.error: {message.text}")
                    if message.type == "error" else None)
            page.set_default_timeout(30_000)
            smoke.ensure_reference_date(today)
            await page.goto(frontend_url, wait_until="domcontentloaded")
            await expect(page.locator(".app-shell")).to_be_visible()
            await page.locator(".gateway-switch select").select_option("fastapi")
            async with page.expect_response(
                lambda response: response.url.endswith(smoke.TASKS_PATH)
                and response.request.method == "GET" and response.status == 200
            ):
                await page.get_by_role("button", name="任务日历", exact=True).click()
            calendar = page.locator(".task-due-calendar")
            await expect(calendar).to_be_visible()
            for period, target in [("week", today), ("month", today), ("month", empty_month)]:
                await smoke.show_task_date(calendar, target, period, today)
                await check_download(calendar, tasks_by_id, empty=target == empty_month)
            smoke.ensure_reference_date(today)
            ensure(not errors, "浏览器出现错误")
        except Exception as exc:
            raise RuntimeError(f"{exc}\n" + "\n".join(errors)) from exc
        finally:
            try:
                if context is not None:
                    await context.close()
            finally:
                await browser.close()
    print("console.error=0，pageerror=0，HTTP 5xx=0。")


def main() -> int:
    parser = argparse.ArgumentParser(description="启动真实应用并验证任务日历 ICS；不安装浏览器。")
    parser.add_argument("--browser-executable", type=Path, help="复用现有 Chromium；默认查找 Playwright 缓存")
    args = parser.parse_args()
    if not (smoke.ROOT / "node_modules/vite").is_dir():
        print("请先运行 npm ci，再执行任务日历 ICS smoke。", file=sys.stderr)
        return 1

    tmp_root = Path(os.environ.get("TMPDIR", tempfile.gettempdir())).resolve()
    tmp_root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="orgflow-calendar-ics-", dir=tmp_root) as temporary_dir:
        run_dir = Path(temporary_dir)
        processes: list[subprocess.Popen[bytes]] = []
        try:
            api_port, web_port = smoke.free_port(), smoke.free_port()
            while web_port == api_port:
                web_port = smoke.free_port()
            api_url, web_url = f"http://127.0.0.1:{api_port}", f"http://127.0.0.1:{web_port}"
            database = run_dir / "orgflow.sqlite3"
            env = {**os.environ, "TMPDIR": str(run_dir), "PYTHONDONTWRITEBYTECODE": "1",
                   "NODE_COMPILE_CACHE": str(run_dir / "node-cache"),
                   "ORGFLOW_DB_PATH": str(database), "ORGFLOW_API_TARGET": api_url}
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
            today = datetime.now(UTC).date()
            tasks = seed_tasks(api_url, database, today)
            asyncio.run(run_browser(web_url, args.browser_executable, tasks, today))
        except (OSError, RuntimeError, subprocess.SubprocessError, ValueError) as exc:
            print(f"任务日历 ICS smoke 失败：{exc}", file=sys.stderr)
            for log_name in ("backend.log", "vite.log"):
                log_path = run_dir / log_name
                if log_path.is_file():
                    print(f"{log_name}：\n{log_path.read_text(errors='replace')[-6_000:]}", file=sys.stderr)
            return 1
        finally:
            for process in reversed(processes):
                smoke.stop(process)
    print("任务日历 ICS smoke 通过；浏览器、临时数据库、日志和服务已清理。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
