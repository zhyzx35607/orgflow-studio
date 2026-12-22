"""通过真实 FastAPI、Vite、Chromium 下载并独立解析项目日历 ICS，保留导入证据。"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import traceback
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

if __package__:
    from . import smoke_task_calendar as smoke
else:
    import smoke_task_calendar as smoke


@contextmanager
def browser_tempdir(run_dir: Path) -> Iterator[None]:
    runtime_dir = run_dir / "browser-tmp"
    runtime_dir.mkdir()
    descriptor = os.open(runtime_dir, os.O_RDONLY | os.O_DIRECTORY)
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


def write_json(path: Path, value: Any) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def inspect_calendar(path: Path) -> dict[tuple[str, str], Any]:
    from icalendar import Calendar

    content = path.read_bytes()
    if not content.endswith(b"\r\n") or b"\n" in content.replace(b"\r\n", b""):
        raise AssertionError("ICS 必须仅使用 CRLF 换行，且保留末尾 CRLF。")
    physical_lines = content.split(b"\r\n")[:-1]
    if any(len(line) > 75 for line in physical_lines):
        raise AssertionError("ICS 物理行超过 RFC 5545 的 75 octet 折行限制。")
    for line in physical_lines:
        line.decode("utf-8")
    if not any(line.startswith(b" ") for line in physical_lines):
        raise AssertionError("长中文字段未覆盖 UTF-8 折行。")
    calendar = Calendar.from_ical(content)
    if str(calendar.get("VERSION")) != "2.0" or not calendar.get("PRODID"):
        raise AssertionError("缺少日历版本或 PRODID。")
    events: dict[tuple[str, str], Any] = {}
    uids: set[str] = set()
    for event in calendar.walk("VEVENT"):
        uid = str(event.get("UID", ""))
        if not uid or uid in uids or not event.get("DTSTAMP"):
            raise AssertionError("事件 UID 为空、重复或缺少 DTSTAMP。")
        uids.add(uid)
        link = str(event.get("URL", ""))
        parameters = parse_qs(urlparse(link).fragment)
        if parameters.get("workspace") != [smoke.WORKSPACE_ID] or not parameters.get("project"):
            raise AssertionError(f"事件深链接缺少工作区或项目：{link}")
        key = (parameters["project"][0], parameters.get("task", [""])[0])
        if key in events:
            raise AssertionError(f"重复事件身份：{key}")
        if link not in str(event.get("DESCRIPTION", "")):
            raise AssertionError("DESCRIPTION 缺少可恢复的详情 URL。")
        events[key] = event
    return events


async def create_project(page: Any, title: str, milestone_date: date, task_title: str, due_date: date) -> tuple[dict[str, Any], dict[str, Any]]:
    from playwright.async_api import expect

    await page.get_by_role("button", name="会议纪要行动项", exact=True).click()
    await page.get_by_role("button", name="新建项目", exact=True).click()
    await page.get_by_label("新项目名称", exact=True).fill(title)
    await page.get_by_label("项目开始日", exact=True).fill(milestone_date.isoformat())
    async with page.expect_response(lambda response: response.request.method == "POST" and response.url.endswith("/meetings")) as pending:
        await page.get_by_role("button", name="创建项目", exact=True).click()
    project = await (await pending.value).json()
    await expect(page.get_by_label("纪要标题", exact=True)).to_have_value(title)
    notes = f"{task_title}。\n以上均为本地合成的虚构项目和行动项，仅用于日历导出验收。"
    editor = page.get_by_label("会议纪要正文", exact=True)
    await editor.fill(notes)
    async with page.expect_response(lambda response: response.request.method == "PUT" and response.url.endswith(f"/meetings/{project['id']}")):
        await page.get_by_role("button", name="保存纪要", exact=True).click()
    await page.get_by_label("手工选句", exact=True).check()
    await editor.click()
    await editor.press("Control+A")
    await page.get_by_role("button", name="加入候选项", exact=True).click()
    await page.get_by_label("行动项标题 1", exact=True).fill(task_title)
    await page.get_by_label("负责人 1", exact=True).select_option(smoke.ACTOR_ID)
    await page.get_by_label("截止日期 1", exact=True).fill(due_date.isoformat())
    await page.get_by_label("选择行动项 1", exact=True).check()
    async with page.expect_response(lambda response: response.request.method == "POST" and response.url.endswith(f"/meetings/{project['id']}/tasks")) as pending:
        await page.get_by_role("button", name="确认创建 1 项任务", exact=True).click()
    result = await (await pending.value).json()
    if len(result.get("created", [])) != 1:
        raise AssertionError(f"UI 新建任务失败：{result}")
    project["notes"] = notes
    return project, result["created"][0]


def seed_boundaries(api_url: str, database_path: Path, today: date, projects: dict[str, Any], tasks: dict[str, Any]) -> None:
    source_passage = tasks["start"]["sourcePassage"]
    if not source_passage or source_passage not in projects["all_day"]["notes"]:
        raise AssertionError("边界测试任务原文必须来自已保存的会议纪要。")
    specifications = [
        ("end", "截止范围末日（虚构）", 6, "mem_zhou"),
        ("before", "范围开始前一天（虚构）", -1, smoke.ACTOR_ID),
        ("after", "范围结束后一天（虚构）", 7, smoke.ACTOR_ID),
        ("month_end", "三十天范围末日（虚构）", 29, smoke.ACTOR_ID),
        ("month_after", "三十天范围结束后一天（虚构）", 30, smoke.ACTOR_ID),
        ("completed", "已完成事项不得导出（虚构）", 3, smoke.ACTOR_ID),
        ("undated", "无日期事项不得导出（虚构）", 3, smoke.ACTOR_ID),
        ("invalid", "无效日期事项不得导出（虚构）", 3, smoke.ACTOR_ID),
    ]
    result = smoke.request_json(
        f"{api_url}/api/workspaces/{smoke.WORKSPACE_ID}/meetings/{projects['all_day']['id']}/tasks", "POST",
        {"actorId": smoke.ACTOR_ID, "tasks": [
            {"title": title, "assigneeId": assignee, "dueDate": (today + timedelta(days=offset)).isoformat(), "sourcePassage": source_passage}
            for _, title, offset, assignee in specifications
        ]},
    )
    if len(result["created"]) != len(specifications):
        raise AssertionError("边界任务创建数量不正确。")
    tasks.update({specification[0]: task for specification, task in zip(specifications, result["created"], strict=True)})
    smoke.request_json(f"{api_url}{smoke.TASKS_PATH}/{tasks['completed']['id']}", "PATCH", {"actorId": smoke.ACTOR_ID, "status": "completed"})
    with sqlite3.connect(database_path) as connection:
        for key, value in (("undated", None), ("invalid", today.isoformat() + "x")):
            cursor = connection.execute("UPDATE project_tasks SET due_date = ? WHERE workspace_id = ? AND id = ?", (value, smoke.WORKSPACE_ID, tasks[key]["id"]))
            if cursor.rowcount != 1:
                raise AssertionError(f"临时数据库日期 fixture 写入失败：{key}")
    completed_project = smoke.request_json(
        f"{api_url}/api/workspaces/{smoke.WORKSPACE_ID}/meetings", "POST",
        {"title": "全部任务已完成的里程碑（虚构）", "meetingDate": (today + timedelta(days=4)).isoformat(), "notes": "虚构已完成项目", "createdBy": smoke.ACTOR_ID},
    )
    completed_task = smoke.request_json(
        f"{api_url}/api/workspaces/{smoke.WORKSPACE_ID}/meetings/{completed_project['id']}/tasks", "POST",
        {"actorId": smoke.ACTOR_ID, "tasks": [{"title": "已完成项目任务（虚构）", "assigneeId": smoke.ACTOR_ID, "dueDate": (today + timedelta(days=4)).isoformat(), "sourcePassage": "虚构已完成项目"}]},
    )["created"][0]
    smoke.request_json(f"{api_url}{smoke.TASKS_PATH}/{completed_task['id']}", "PATCH", {"actorId": smoke.ACTOR_ID, "status": "completed"})
    projects["completed"] = completed_project


async def run_browser_flow(frontend_url: str, api_url: str, database_path: Path, output_dir: Path, browser_executable: Path | None, report: dict[str, Any]) -> None:
    from playwright.async_api import Error as PlaywrightError
    from playwright.async_api import async_playwright, expect

    today = datetime.now(UTC).date()
    end_date = today + timedelta(days=6)
    errors: dict[str, list[str]] = {"console.error": [], "pageerror": [], "HTTP 5xx": []}
    report.update(reference_date=today.isoformat(), errors=errors, artifacts={}, downloads=[])
    projects: dict[str, Any] = {}
    tasks: dict[str, Any] = {}
    seen_uids: dict[tuple[str, str], str] = {}
    uid_owners: dict[str, tuple[str, str]] = {}
    expect.set_options(timeout=30_000)
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(executable_path=str(smoke.find_browser(playwright, browser_executable)), headless=True, args=["--no-sandbox"])
        context = await browser.new_context(timezone_id="UTC", viewport={"width": 1440, "height": 1100}, accept_downloads=True)
        context.on("response", lambda response: errors["HTTP 5xx"].append(f"{response.status} {response.url}") if response.status >= 500 else None)

        def observe_page(observed: Any) -> None:
            observed.on("pageerror", lambda error: errors["pageerror"].append(str(error)))
            observed.on("console", lambda message: errors["console.error"].append(message.text) if message.type == "error" else None)

        context.on("page", observe_page)
        page = await context.new_page()
        try:
            await page.goto(frontend_url, wait_until="domcontentloaded")
            await expect(page.locator(".app-shell")).to_be_visible()
            await page.locator(".gateway-switch select").select_option("fastapi")
            projects["all_day"], tasks["start"] = await create_project(page, "蓝杉,交付;项目\\日历（虚构）", today, "中文长任务,分号;反斜线\\与验收回归" + "多字节折行验证" * 5 + "（虚构）", today)
            projects["timed"], tasks["timed_task"] = await create_project(page, "青禾明确时间项目（虚构）", today + timedelta(days=3), "明确时间项目的全天任务（虚构）", today + timedelta(days=2))
            timed_project = projects["timed"]
            start_utc = f"{timed_project['meetingDate']}T14:30:00Z"
            end_utc = f"{timed_project['meetingDate']}T15:45:00Z"
            projects["timed"] = smoke.request_json(
                f"{api_url}/api/workspaces/{smoke.WORKSPACE_ID}/meetings/{timed_project['id']}", "PUT",
                {"title": timed_project["title"], "meetingDate": timed_project["meetingDate"], "notes": timed_project["notes"], "startUtc": start_utc, "endUtc": end_utc, "organizerTimeZone": "America/New_York"},
            )
            seed_boundaries(api_url, database_path, today, projects, tasks)
            report["fixtures"] = {"projects": projects, "tasks": tasks}
            await page.reload(wait_until="domcontentloaded")
            await page.get_by_role("button", name="项目日历", exact=True).click()
            panel = page.get_by_role("region", name="近期里程碑与到期任务", exact=True)
            await expect(panel).to_be_visible()
            await page.get_by_label("按项目筛选", exact=True).select_option("all")
            await page.get_by_label("按负责人筛选", exact=True).select_option("all")
            await page.get_by_label("按状态筛选", exact=True).select_option("all")
            start_input = page.get_by_label("筛选开始日期", exact=True)
            end_input = page.get_by_label("筛选结束日期", exact=True)
            await expect(start_input).to_have_value("")
            await expect(end_input).to_have_value("")
            await expect(panel).to_contain_text(f"{today.isoformat()} 至 {end_date.isoformat()}（含起止日）")
            export_button = panel.get_by_role("button", name="导出日历（.ics）", exact=True)
            await expect(export_button).to_be_enabled()

            async def download(name: str) -> dict[tuple[str, str], Any]:
                async with page.expect_download() as pending_download:
                    await export_button.click()
                downloaded = await pending_download.value
                if downloaded.suggested_filename != "项目日历.ics":
                    raise AssertionError(f"下载文件名错误：{downloaded.suggested_filename}")
                path = output_dir / name
                await downloaded.save_as(path)
                report["artifacts"][name] = str(path)
                exported = inspect_calendar(path)
                for key, event in exported.items():
                    uid = str(event["UID"])
                    if key in seen_uids and seen_uids[key] != uid:
                        raise AssertionError(f"跨范围或筛选导出 UID 不稳定：{key}")
                    if uid in uid_owners and uid_owners[uid] != key:
                        raise AssertionError(f"不同事项在跨次导出中复用了 UID：{uid}")
                    seen_uids[key] = uid
                    uid_owners[uid] = key
                report["downloads"].append({
                    "filename": name,
                    "range": await panel.locator(".milestone-calendar-header p").inner_text(),
                    "filters": {label: await page.get_by_label(label, exact=True).input_value() for label in ("按项目筛选", "按负责人筛选", "按状态筛选", "筛选开始日期", "筛选结束日期")},
                    "event_count": len(exported),
                    "events": [{"project_id": key[0], "task_id": key[1], "uid": str(event["UID"])} for key, event in exported.items()],
                })
                return exported

            events = await download("project-calendar.ics")
            alpha_id, beta_id = projects["all_day"]["id"], projects["timed"]["id"]
            expected = {(alpha_id, ""), (beta_id, ""), (alpha_id, tasks["start"]["id"]), (alpha_id, tasks["end"]["id"]), (beta_id, tasks["timed_task"]["id"])}
            if set(events) != expected:
                raise AssertionError(f"范围边界、完成/无日期/非法日期排除不正确：实际 {set(events)}，预期 {expected}")
            for key, event in events.items():
                expected_project = projects["all_day"] if key[0] == alpha_id else projects["timed"]
                expected_title = "里程碑" if not key[1] else next(task["title"] for task in tasks.values() if task["id"] == key[1])
                if str(event["SUMMARY"]) != f"{expected_project['title']} · {expected_title}":
                    raise AssertionError("中文、逗号、分号或反斜线经独立解析后未完整还原。")
                if f"项目：{expected_project['title']}\n事项：{expected_title}\n详情：" not in str(event["DESCRIPTION"]):
                    raise AssertionError("DESCRIPTION 的项目身份或换行转义未完整还原。")
                if key == (beta_id, ""):
                    if event.decoded("DTSTART") != datetime.fromisoformat(start_utc.replace("Z", "+00:00")) or event.decoded("DTEND") != datetime.fromisoformat(end_utc.replace("Z", "+00:00")):
                        raise AssertionError("明确 UTC 开始/结束时刻导出不正确。")
                    if event["DTSTART"].params.get("VALUE") == "DATE":
                        raise AssertionError("明确时间事件不得降级为全天事件。")
                else:
                    expected_date = today if not key[1] else date.fromisoformat(next(task["dueDate"] for task in tasks.values() if task["id"] == key[1]))
                    if event["DTSTART"].params.get("VALUE") != "DATE" or type(event.decoded("DTSTART")) is not date or event.decoded("DTSTART") != expected_date or event.decoded("DTEND") != expected_date + timedelta(days=1):
                        raise AssertionError("全天事件日期或 exclusive DTEND 不正确。")
            await expect(panel.get_by_role("status")).to_contain_text("5 项未完成事项")
            screenshot = output_dir / "project-calendar.png"
            await page.screenshot(path=str(screenshot), full_page=True)
            report["artifacts"][screenshot.name] = str(screenshot)
            report["import_examples"] = {
                "all_day": {"summary": str(events[(alpha_id, "")]["SUMMARY"]), "start_date": today.isoformat(), "exclusive_end_date": (today + timedelta(days=1)).isoformat()},
                "timed": {"summary": str(events[(beta_id, "")]["SUMMARY"]), "start_utc": start_utc, "end_utc": end_utc},
            }
            write_json(output_dir / "import-examples.json", report["import_examples"])
            print(f"真实下载 ICS：{output_dir / 'project-calendar.ics'}", flush=True)
            print(f"日历截图：{screenshot}", flush=True)
            print(f"导入样例：{json.dumps(report['import_examples'], ensure_ascii=False)}", flush=True)

            repeated = await download("project-calendar-repeat.ics")
            if {key: str(event["UID"]) for key, event in repeated.items()} != {key: str(event["UID"]) for key, event in events.items()}:
                raise AssertionError("重复导出 UID 不稳定。")
            await panel.get_by_role("button", name="近 30 天", exact=True).click()
            await expect(start_input).to_have_value(today.isoformat())
            await expect(end_input).to_have_value(tasks["month_end"]["dueDate"])
            await expect(panel).to_contain_text(f"{today.isoformat()} 至 {tasks['month_end']['dueDate']}（含起止日）")
            if set(await download("project-calendar-month.ics")) != expected | {(alpha_id, tasks[key]["id"]) for key in ("after", "month_end")}:
                raise AssertionError("近 30 天快捷范围未包含末日或未排除范围外事项。")
            await expect(panel.get_by_role("status")).to_contain_text("7 项未完成事项")
            month_screenshot = output_dir / "project-calendar-month.png"
            await page.screenshot(path=str(month_screenshot), full_page=True)
            report["artifacts"][month_screenshot.name] = str(month_screenshot)
            await panel.get_by_role("button", name="近 7 天", exact=True).click()
            await expect(start_input).to_have_value(today.isoformat())
            await expect(end_input).to_have_value(end_date.isoformat())
            if set(await download("project-calendar-week.ics")) != expected:
                raise AssertionError("近 7 天快捷范围未恢复默认七天导出结果。")
            await page.get_by_label("按项目筛选", exact=True).select_option(alpha_id)
            if set(await download("project-filter.ics")) != {key for key in expected if key[0] == alpha_id}:
                raise AssertionError("项目筛选未应用于导出。")
            await page.get_by_label("按负责人筛选", exact=True).select_option("mem_zhou")
            if set(await download("assignee-filter.ics")) != {(alpha_id, ""), (alpha_id, tasks["end"]["id"])}:
                raise AssertionError("负责人筛选未应用于导出。")
            await page.get_by_label("按负责人筛选", exact=True).select_option("all")
            await page.get_by_label("按状态筛选", exact=True).select_option("open")
            if set(await download("open-status-filter.ics")) != {key for key in expected if key[0] == alpha_id}:
                raise AssertionError("进行中状态筛选未应用于导出。")
            await page.get_by_label("按项目筛选", exact=True).select_option(projects["completed"]["id"])
            await page.get_by_label("按状态筛选", exact=True).select_option("completed")
            downloads: list[str] = []
            page.on("download", lambda item: downloads.append(item.suggested_filename))
            await export_button.click()
            await expect(panel.get_by_role("status")).to_have_text("当前筛选范围内没有有效日期的未完成里程碑或到期任务可导出。")
            await page.wait_for_timeout(250)
            if downloads:
                raise AssertionError("无可导出事项时不应产生下载。")
            await page.get_by_label("筛选开始日期", exact=True).fill((end_date + timedelta(days=1)).isoformat())
            await expect(export_button).to_be_disabled()
            await page.get_by_label("按项目筛选", exact=True).select_option(alpha_id)
            await page.get_by_label("筛选开始日期", exact=True).fill(tasks["after"]["dueDate"])
            await page.get_by_label("筛选结束日期", exact=True).fill(tasks["after"]["dueDate"])
            await page.get_by_label("按状态筛选", exact=True).select_option("all")
            if set(await download("task-outside-milestone-range.ics")) != {(alpha_id, tasks["after"]["id"])}:
                raise AssertionError("项目里程碑不在范围内时，范围内到期任务仍须独立导出。")

            detail = await context.new_page()
            for key, task_id in (((alpha_id, tasks["start"]["id"]), tasks["start"]["id"]), ((beta_id, ""), "")):
                await detail.goto(str(events[key]["URL"]), wait_until="domcontentloaded")
                if task_id:
                    await expect(detail.locator(f"#project-task-{task_id}")).to_be_visible()
                    await expect(detail.locator(f"#task-discussion-{task_id}")).to_be_visible()
                    await expect(detail.get_by_label("筛选项目", exact=True)).to_have_value(alpha_id)
                    await expect(detail.locator(f"#project-task-{task_id} .meeting-task-title")).to_have_text(tasks["start"]["title"])
                    detail_path = output_dir / "task-deep-link.png"
                else:
                    await expect(detail.get_by_label("纪要标题", exact=True)).to_have_value(projects["timed"]["title"])
                    await expect(detail.get_by_label("会议日期", exact=True)).to_have_value(projects["timed"]["meetingDate"])
                    detail_path = output_dir / "project-deep-link.png"
                await detail.screenshot(path=str(detail_path), full_page=True)
                report["artifacts"][detail_path.name] = str(detail_path)
            smoke.ensure_reference_date(today)
            if any(errors.values()):
                raise AssertionError(f"浏览器错误：{errors}")
            report["checks"] = ["真实 UI 创建项目与任务", "真实按钮下载 ICS", "独立 icalendar 解析", "默认七天及近 7 天/近 30 天快捷范围", "含起止日范围", "排除已完成/无日期/无效日期", "项目/负责人/状态筛选", "范围外里程碑不影响到期任务", "全天 DATE 与次日 DTEND", "UTC 明确时刻", "中文转义与 UTF-8 折行", "跨范围及筛选稳定唯一 UID", "项目/任务 URL 真实定位", "空导出提示与逆向范围禁用"]
            report["event_count"] = len(events)
        except BaseException:
            try:
                report["failure_url"] = page.url
                diagnostic = output_dir / "failure.txt"
                diagnostic.write_text(f"URL：{page.url}\n\n{await page.locator('body').inner_text(timeout=5000)}\n", encoding="utf-8")
                report["artifacts"][diagnostic.name] = str(diagnostic)
                failure = output_dir / "failure.png"
                await page.screenshot(path=str(failure), full_page=True)
                report["artifacts"][failure.name] = str(failure)
            except (OSError, PlaywrightError) as diagnostic_error:
                report["failure_diagnostic_error"] = str(diagnostic_error)
            raise
        finally:
            write_json(output_dir / "browser-errors.json", errors)
            await context.close()
            await browser.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser-executable", type=Path, help="复用已缓存 Chromium，绝不下载浏览器")
    parser.add_argument("--output-dir", type=Path, default=os.environ.get("ORGFLOW_CALENDAR_EXPORT_OUTPUT_DIR"), help="持久证据目录；也可设置 ORGFLOW_CALENDAR_EXPORT_OUTPUT_DIR，默认保留在 TMPDIR")
    args = parser.parse_args()
    temporary_root = Path(os.environ.get("TMPDIR", tempfile.gettempdir())).resolve()
    temporary_root.mkdir(parents=True, exist_ok=True)
    output_dir = args.output_dir.expanduser().resolve() if args.output_dir else Path(tempfile.mkdtemp(prefix="orgflow-calendar-export-evidence-", dir=temporary_root))
    output_dir.mkdir(parents=True, exist_ok=True)
    run_dir = Path(tempfile.mkdtemp(prefix="orgflow-calendar-export-runtime-", dir=temporary_root))
    report: dict[str, Any] = {"status": "failed", "output_dir": str(output_dir), "started_at": datetime.now(UTC).isoformat()}
    processes: list[subprocess.Popen[bytes]] = []
    print(f"证据保留目录：{output_dir}", flush=True)
    try:
        import icalendar

        api_port, web_port = smoke.free_port(), smoke.free_port()
        while api_port == web_port:
            web_port = smoke.free_port()
        api_url, frontend_url = f"http://127.0.0.1:{api_port}", f"http://127.0.0.1:{web_port}"
        report.update(api_url=api_url, frontend_url=frontend_url, parser=f"icalendar {icalendar.__version__}")
        database_path = run_dir / "orgflow.sqlite3"
        env = {
            **os.environ, "TMPDIR": str(run_dir), "PYTHONDONTWRITEBYTECODE": "1",
            "NODE_COMPILE_CACHE": str(run_dir / "node-cache"), "ORGFLOW_DB_PATH": str(database_path),
            "ORGFLOW_API_TARGET": api_url,
            "PYTHONPATH": os.pathsep.join(filter(None, [str(smoke.ROOT), os.environ.get("PYTHONPATH")])),
        }
        vite_script = "import {createServer} from 'vite'; const server = await createServer(" + json.dumps({"configLoader": "runner", "cacheDir": str(run_dir / "vite-cache"), "server": {"host": "127.0.0.1", "port": web_port, "strictPort": True}}) + "); await server.listen(); server.printUrls();"
        for command, cwd, url, log_name in (
            ([sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(api_port)], smoke.ROOT / "backend", f"{api_url}/api/health", "backend.log"),
            (["node", "--input-type=module", "-e", vite_script], smoke.ROOT, frontend_url, "vite.log"),
        ):
            log_path = output_dir / log_name
            with log_path.open("wb") as handle:
                process = subprocess.Popen(command, cwd=cwd, env=env, stdout=handle, stderr=subprocess.STDOUT, start_new_session=True)
            processes.append(process)
            smoke.wait_for_server(url, process, log_path)
        with browser_tempdir(run_dir):
            asyncio.run(run_browser_flow(frontend_url, api_url, database_path, output_dir, args.browser_executable, report))
        report["status"] = "passed"
        print(f"项目日历导出 smoke 通过：默认 {report['event_count']} 个事件，{len(report['downloads'])} 次真实下载，默认/7天/30天/自定义范围、筛选、转义、跨筛选稳定 UID、深链接全部通过。", flush=True)
        print("console.error=0，pageerror=0，HTTP 5xx=0。", flush=True)
        return 0
    except Exception as error:
        report["error"] = str(error)
        report["traceback"] = traceback.format_exc()
        raise
    finally:
        for process in reversed(processes):
            smoke.stop(process)
        report["services_stopped"] = all(process.poll() is not None for process in processes)
        report["service_processes"] = [{"pid": process.pid, "returncode": process.returncode} for process in processes]
        shutil.rmtree(run_dir)
        report["finished_at"] = datetime.now(UTC).isoformat()
        report["runtime_cleaned"] = not run_dir.exists()
        write_json(output_dir / "report.json", report)
        print(f"证据报告：{output_dir / 'report.json'}", flush=True)


if __name__ == "__main__":
    raise SystemExit(main())
