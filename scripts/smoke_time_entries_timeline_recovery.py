"""使用隔离的真实服务验证工时记录与两个日历的恢复流程。

复用已安装的 Chromium，将 SQLite 数据库、服务日志、HTTP 响应、截图和验证记录
保存在调用者的 TMPDIR 目录内。
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import subprocess
import sys
import tempfile
import traceback
from datetime import UTC, datetime, timedelta
from importlib import import_module
from pathlib import Path
from typing import Any
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
_smoke = import_module("orgflow_studio.time_entries.smoke")
WORKSPACE = "/api/workspaces/ws_nebula"
ACTOR = "mem_lin"
MINUTES = 45


class Evidence:
    def __init__(self, directory: Path) -> None:
        self.directory = directory
        self.verifications: list[dict[str, Any]] = []
        self.diagnostics: dict[str, list[Any]] = {
            "consoleErrors": [],
            "pageErrors": [],
            "requestFailures": [],
            "http5xx": [],
            "captureErrors": [],
        }

    def write_json(self, name: str, value: Any) -> None:
        (self.directory / name).write_text(
            json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )

    def http(self, record: dict[str, Any]) -> None:
        with (self.directory / "http.jsonl").open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")

    def verify(self, name: str, condition: bool, details: Any) -> None:
        self.verifications.append({"name": name, "passed": condition, "details": details})
        self.write_json("verification.json", self.verifications)
        if not condition:
            raise RuntimeError(f"验证失败（{name}）。详情 {details}")

    def api(
        self, base: str, path: str, method: str = "GET",
        payload: dict[str, Any] | None = None, expected: int = 200,
    ) -> Any:
        url = base + WORKSPACE + path
        request = Request(
            url,
            data=json.dumps(payload, ensure_ascii=False).encode() if payload is not None else None,
            headers={"Content-Type": "application/json"},
            method=method,
        )
        try:
            with urlopen(request, timeout=30) as response:
                status, body = response.status, response.read().decode("utf-8")
        except HTTPError as error:
            status, body = error.code, error.read().decode("utf-8", errors="replace")
        except OSError as error:
            self.http({"source": "python", "method": method, "url": url,
                       "payload": payload, "error": str(error)})
            raise
        try:
            result = json.loads(body)
        except json.JSONDecodeError:
            result = body
        self.http({"source": "python", "method": method, "url": url,
                   "payload": payload, "status": status, "response": result})
        if status != expected:
            raise RuntimeError(f"请求 {method} {url} 预期返回 HTTP {expected}，实际返回 {status}。响应 {result}")
        return result


def create_fixture(api: str, evidence: Evidence) -> dict[str, Any]:
    today = datetime.now(UTC).date()
    suffix = evidence.directory.name
    passage = "林知夏核对工时与排期恢复。"
    project = evidence.api(api, "/meetings", "POST", {
        "title": f"工时与日历恢复 {suffix}", "meetingDate": today.isoformat(),
        "notes": passage, "createdBy": ACTOR,
    }, expected=201)
    result = evidence.api(api, f"/meetings/{project['id']}/tasks", "POST", {
        "actorId": ACTOR,
        "tasks": [{"title": f"核对实际用时 {suffix}", "assigneeId": ACTOR,
                   "dueDate": today.isoformat(), "sourcePassage": passage}],
    }, expected=201)
    evidence.verify("创建单个项目任务", len(result.get("created", [])) == 1, result)
    task = result["created"][0]
    scheduled = evidence.api(api, f"/tasks/{task['id']}", "PATCH", {
        "actorId": ACTOR, "startDate": today.isoformat(), "endDate": today.isoformat(),
    })
    tasks = evidence.api(api, "/tasks?" + urlencode({"actorId": ACTOR}))
    listed = next((item for item in tasks if item["id"] == task["id"]), None)
    evidence.verify("项目任务与排期已持久保存", bool(listed) and all(
        listed[key] == value for key, value in {
            "meetingId": project["id"], "startDate": today.isoformat(),
            "endDate": today.isoformat(), "dueDate": today.isoformat(),
        }.items()
    ), {"scheduled": scheduled, "listed": listed})
    fixture = {"project": project, "task": task, "today": today.isoformat(),
               "historyDate": (today - timedelta(days=7)).isoformat()}
    evidence.write_json("fixture.json", fixture)
    return fixture


async def open_task(page: Any, fixture: dict[str, Any]) -> Any:
    await page.get_by_role("button", name="会议纪要行动项", exact=True).click()
    await page.get_by_role("button", name="项目任务列表", exact=True).click()
    await page.get_by_label("筛选项目", exact=True).select_option(fixture["project"]["id"])
    task = page.locator(f"#project-task-{fixture['task']['id']}")
    await task.wait_for()
    if not await task.locator(".task-time-panel").count():
        await task.get_by_role("button", name="记录实际用时", exact=True).click()
    await task.locator(".task-time-panel").wait_for()
    return task.locator(".task-time-panel")


async def mutation(page: Any, action: Any, path: str, expected: int) -> dict[str, Any]:
    async with page.expect_response(
        lambda response: urlsplit(response.url).path == WORKSPACE + path
        and response.request.method == "POST"
    ) as pending:
        await action.click()
    response = await pending.value
    body = await response.json()
    if response.status != expected:
        raise RuntimeError(f"页面请求 POST {path} 返回 HTTP {response.status}。响应 {body}")
    return body


def chromium_executable(playwright: Any, override: Path | None) -> Path:
    if override is not None:
        executable = override.expanduser().resolve()
    else:
        executable = Path(playwright.chromium.executable_path)
        if not executable.is_file():
            cache = Path(os.environ.get("PLAYWRIGHT_BROWSERS_PATH", Path.home() / ".cache/ms-playwright"))
            candidates = sorted(cache.glob("chromium-*/chrome-linux*/chrome"))
            if candidates:
                executable = candidates[-1]
    if not executable.is_file():
        raise RuntimeError("未找到已安装的 Chromium，请设置 PLAYWRIGHT_BROWSERS_PATH 或 --browser-executable。")
    return executable


async def run_browser(
    frontend: str, api: str, fixture: dict[str, Any], evidence: Evidence,
    browser_executable: Path | None,
) -> None:
    from playwright.async_api import Error as PlaywrightError
    from playwright.async_api import async_playwright, expect

    project, task = fixture["project"], fixture["task"]
    query = urlencode({"actorId": ACTOR, "projectId": project["id"]})
    entries_path = "/time-entries?" + query
    stop_note = "浏览器恢复验收：停止并持久保存计时"
    manual_note = "浏览器恢复验收：补录历史核对工时"
    captures: list[asyncio.Task[None]] = []

    async def capture_response(response: Any) -> None:
        request = response.request
        record = {"source": "browser", "method": request.method, "url": response.url,
                  "status": response.status, "payload": request.post_data}
        if response.status >= 500:
            evidence.diagnostics["http5xx"].append(record.copy())
        if "/api/" in response.url:
            try:
                body = await response.text()
                try:
                    record["response"] = json.loads(body)
                except json.JSONDecodeError:
                    record["response"] = body
            except PlaywrightError as error:
                record["captureError"] = str(error)
                evidence.diagnostics["captureErrors"].append(str(error))
            evidence.http(record)

    def on_response(response: Any) -> None:
        if "/api/" in response.url or response.status >= 500:
            captures.append(asyncio.create_task(capture_response(response)))

    async with async_playwright() as playwright:
        executable = chromium_executable(playwright, browser_executable)
        browser_env = os.environ.copy()
        # Chromium 的 Unix 套接字使用较短的临时根目录。
        browser_env["TMPDIR"] = str(evidence.directory.parent)
        context = await playwright.chromium.launch_persistent_context(
            user_data_dir=str(evidence.directory / "pw"),
            executable_path=str(executable),
            headless=True,
            args=["--no-sandbox"],
            env=browser_env,
            timezone_id="UTC",
            accept_downloads=True,
            viewport={"width": 1440, "height": 1100},
        )
        page = await context.new_page()
        page.set_default_timeout(30_000)
        page.set_default_navigation_timeout(60_000)
        context.on("response", on_response)
        context.on("requestfailed", lambda request: evidence.diagnostics["requestFailures"].append(
            {"method": request.method, "url": request.url, "failure": request.failure}
        ))
        page.on("pageerror", lambda error: evidence.diagnostics["pageErrors"].append(str(error)))
        page.on("console", lambda message: evidence.diagnostics["consoleErrors"].append(
            {"text": message.text, "location": message.location}
        ) if message.type == "error" else None)
        try:
            await page.goto(frontend, wait_until="domcontentloaded")
            await page.locator(".app-shell").wait_for()
            await _smoke.select_fastapi(page)
            panel = await open_task(page, fixture)
            running = await mutation(page, panel.get_by_role("button", name="开始计时", exact=True),
                                     "/time-entries/start", 201)
            await expect(panel.locator(".task-time-running-card")).to_be_visible()
            evidence.verify("通过任务页面开始计时", running["status"] == "running"
                            and running["taskId"] == task["id"]
                            and running["projectId"] == project["id"], running)

            await page.reload(wait_until="domcontentloaded")
            await page.locator(".app-shell").wait_for()
            await _smoke.select_fastapi(page)
            panel = await open_task(page, fixture)
            await expect(panel.locator(".task-time-running-card")).to_be_visible()
            restored = evidence.api(api, entries_path)
            active = [entry for entry in restored if entry["status"] == "running"]
            evidence.verify("刷新后恢复同一计时器", len(active) == 1
                            and active[0]["id"] == running["id"]
                            and active[0]["startedAt"] == running["startedAt"], active)
            await panel.get_by_label("停止计时工作说明", exact=True).fill(stop_note)
            stopped = await mutation(page, panel.get_by_role("button", name="停止并保存", exact=True),
                                     f"/time-entries/{running['id']}/stop", 200)
            await expect(panel.get_by_role("status")).to_have_text("计时已停止并保存。")
            elapsed = (datetime.fromisoformat(stopped["endedAt"]) -
                       datetime.fromisoformat(stopped["startedAt"])).total_seconds()
            stopped_minutes = max(1, int(elapsed / 60 + 0.5))
            evidence.verify("停止计时并正确四舍五入", stopped["id"] == running["id"]
                            and stopped["status"] == "completed"
                            and stopped["durationMinutes"] == stopped_minutes
                            and stopped["description"] == stop_note, stopped)

            await panel.get_by_label("补录日期", exact=True).fill(fixture["historyDate"])
            await panel.get_by_label("补录时长（分钟）", exact=True).fill(str(MINUTES))
            await panel.get_by_label("补录工作说明", exact=True).fill(manual_note)
            manual = await mutation(page, panel.get_by_role("button", name="保存补录", exact=True),
                                    "/time-entries", 201)
            await expect(panel.get_by_role("status")).to_have_text("补录记录已保存。")
            evidence.verify("通过任务页面补录历史工时", all(
                manual[key] == value for key, value in {
                    "taskId": task["id"], "projectId": project["id"], "memberId": ACTOR,
                    "date": fixture["historyDate"], "durationMinutes": MINUTES,
                    "description": manual_note, "status": "completed",
                }.items()
            ), manual)

            await page.reload(wait_until="domcontentloaded")
            await page.locator(".app-shell").wait_for()
            await _smoke.select_fastapi(page)
            panel = await open_task(page, fixture)
            await expect(panel.locator(".task-time-running-card")).to_have_count(0)
            await expect(panel.locator(".task-time-entry")).to_have_count(2)
            await expect(panel.get_by_text(stop_note, exact=True)).to_be_visible()
            await expect(panel.get_by_text(manual_note, exact=True)).to_be_visible()
            persisted = evidence.api(api, entries_path)
            evidence.verify("刷新后已完成工时记录持久保存", len(persisted) == 2
                            and {entry["id"] for entry in persisted} == {stopped["id"], manual["id"]}
                            and all(entry["status"] == "completed"
                                    and entry["projectId"] == project["id"]
                                    and entry["taskId"] == task["id"] for entry in persisted)
                            and next(entry for entry in persisted if entry["id"] == manual["id"])["durationMinutes"] == MINUTES
                            and next(entry for entry in persisted if entry["id"] == stopped["id"])["durationMinutes"] == stopped_minutes,
                            persisted)

            report_query = urlencode({"actorId": ACTOR, "projectId": project["id"],
                                      "memberId": ACTOR, "startDate": fixture["historyDate"],
                                      "endDate": fixture["historyDate"]})
            report = evidence.api(api, "/time-entries/report?" + report_query)
            evidence.verify("真实服务周报保留关联与分钟数",
                            report["projectId"] == project["id"]
                            and report["totalMinutes"] == MINUTES and report["totalRecords"] == 1
                            and len(report["groups"]) == 1 and all(
                                report["groups"][0][key] == value for key, value in {
                                    "projectId": project["id"], "projectName": project["title"],
                                    "taskId": task["id"], "taskTitle": task["title"],
                                    "memberId": ACTOR, "durationMinutes": MINUTES, "recordCount": 1,
                                }.items()
                            ), report)
            await page.get_by_role("button", name="项目工时与周报", exact=True).click()
            report_view = page.locator(".time-entries-page")
            await report_view.get_by_label("选择周次日期", exact=True).fill(fixture["historyDate"])
            await report_view.get_by_label("按项目筛选", exact=True).select_option(project["id"])
            await report_view.get_by_label("按成员筛选", exact=True).select_option(ACTOR)
            rows = report_view.locator(".time-report-table tbody tr")
            await expect(rows).to_have_count(1)
            await expect(rows).to_contain_text([task["title"]])
            await expect(rows).to_contain_text([project["title"]])
            await expect(rows).to_contain_text([f"{MINUTES} 分"])
            await expect(report_view.locator(".time-report-header")).to_contain_text(f"合计 {MINUTES} 分")
            await page.screenshot(path=str(evidence.directory / "time-report.png"), full_page=True)
            evidence.verify("工时周报应用入口", True, await rows.all_text_contents())

            await page.get_by_role("button", name="项目日历", exact=True).click()
            timeline = page.locator(".project-timeline-view")
            await timeline.get_by_label("按项目筛选", exact=True).select_option(project["id"])
            await timeline.get_by_label("按负责人筛选", exact=True).select_option(ACTOR)
            await timeline.get_by_role("button", name="周", exact=True).click()
            await timeline.get_by_role("button", name="今天", exact=True).click()
            await expect(timeline.locator(".timeline-day-heading")).to_have_count(7)
            bar = timeline.locator(".timeline-task-bar")
            await expect(bar).to_have_count(1)
            await expect(bar).to_have_attribute("aria-label", f"{task['title']}，林知夏，截止 {fixture['today']}，排期 {fixture['today']} 至 {fixture['today']}，进行中")
            await bar.click()
            details = timeline.get_by_role("region", name="任务详情", exact=True)
            await expect(details.get_by_label("任务截止日期", exact=True)).to_have_value(fixture["today"])
            await expect(details.get_by_label("排期开始日期", exact=True)).to_have_value(fixture["today"])
            await expect(details.get_by_label("排期结束日期", exact=True)).to_have_value(fixture["today"])
            await timeline.get_by_role("button", name="月", exact=True).click()
            await expect(bar).to_have_count(1)
            await page.screenshot(path=str(evidence.directory / "project-calendar.png"), full_page=True)
            evidence.verify("项目日历应用入口与排期", True,
                            {"projectId": project["id"], "taskId": task["id"], "date": fixture["today"]})

            await page.get_by_role("button", name="任务日历", exact=True).click()
            calendar = page.get_by_test_id("task-due-calendar")
            await calendar.get_by_role("button", name="周视图", exact=True).click()
            await calendar.get_by_role("button", name="本周", exact=True).click()
            await expect(calendar.get_by_role("gridcell")).to_have_count(7)
            event = calendar.locator(f'.task-calendar-event[data-task-id="{task["id"]}"]')
            await expect(event).to_be_visible()
            cell_label = await event.evaluate("element => element.closest('[role=gridcell]').getAttribute('aria-label')")
            today = datetime.fromisoformat(fixture["today"])
            evidence.verify("任务日历按截止日期展示任务",
                            cell_label == f"{today.year}年{today.month}月{today.day}日，今天", cell_label)
            await calendar.get_by_role("button", name="月视图", exact=True).click()
            await expect(event).to_be_visible()
            await page.screenshot(path=str(evidence.directory / "task-calendar.png"), full_page=True)
            await event.click()
            original = page.locator(f"#project-task-{task['id']}")
            await expect(original).to_be_visible()
            await expect(original.locator(".task-time-entry")).to_have_count(2)
            evidence.verify("任务日历打开原任务", True, {"taskId": task["id"]})
        finally:
            try:
                if sys.exc_info()[0] is not None:
                    try:
                        await page.screenshot(path=str(evidence.directory / "failure.png"), full_page=True)
                    except (OSError, PlaywrightError) as error:
                        evidence.diagnostics["captureErrors"].append(str(error))
                context.remove_listener("response", on_response)
                results = await asyncio.gather(*captures, return_exceptions=True)
                for result in results:
                    if isinstance(result, BaseException):
                        evidence.diagnostics["captureErrors"].append("".join(
                            traceback.format_exception(type(result), result, result.__traceback__)
                        ))
            finally:
                try:
                    await context.close()
                finally:
                    evidence.write_json("browser_diagnostics.json", evidence.diagnostics)
        evidence.verify("浏览器诊断无错误", not any(evidence.diagnostics.values()), evidence.diagnostics)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser-executable", type=Path, help="已安装的 Chromium 可执行文件路径")
    args = parser.parse_args()
    previous_tmpdir = os.environ.get("TMPDIR")
    previous_tempdir = tempfile.tempdir
    run_dir = Path(tempfile.mkdtemp(prefix="orgflow-time-entries-timeline-"))
    evidence = Evidence(run_dir)
    processes: list[subprocess.Popen[bytes]] = []
    print(f"冒烟验证证据目录 {run_dir}", flush=True)
    try:
        os.environ["TMPDIR"] = str(run_dir)
        tempfile.tempdir = str(run_dir)
        env = os.environ.copy()
        api_port, web_port = _smoke.free_port(), _smoke.free_port()
        while api_port == web_port:
            web_port = _smoke.free_port()
        api = f"http://127.0.0.1:{api_port}"
        frontend = f"http://127.0.0.1:{web_port}"
        env.update({"ORGFLOW_DB_PATH": str(run_dir / "orgflow.sqlite3"),
                    "ORGFLOW_API_TARGET": api, "PYTHONPATH": str(ROOT)})
        services = [
            ([sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(api_port)],
             ROOT / "backend", api + "/api/health", "backend.log"),
            (["npm", "run", "dev", "--", "--host", "127.0.0.1", "--port", str(web_port), "--strictPort"],
             ROOT, frontend, "vite.log"),
        ]
        for command, cwd, health_url, log_name in services:
            log_path = run_dir / log_name
            with log_path.open("wb") as output:
                process = subprocess.Popen(command, cwd=cwd, env=env, stdout=output,
                                           stderr=subprocess.STDOUT, start_new_session=True)
            processes.append(process)
            _smoke.wait_for_server(health_url, process, log_path)
        fixture = create_fixture(api, evidence)
        asyncio.run(run_browser(frontend, api, fixture, evidence, args.browser_executable))
        print(f"工时与日历恢复冒烟验证通过。证据目录 {run_dir}", flush=True)
        return 0
    finally:
        try:
            if sys.exc_info()[0] is not None:
                (run_dir / "failure.txt").write_text(traceback.format_exc(), encoding="utf-8")
                for log_name in ("backend.log", "vite.log"):
                    log_path = run_dir / log_name
                    if log_path.is_file():
                        print(f"{log_name}\n{log_path.read_text(errors='replace')}", file=sys.stderr)
                print(f"冒烟验证失败。证据目录 {run_dir}", file=sys.stderr)
        finally:
            try:
                for process in reversed(processes):
                    _smoke.stop(process)
            finally:
                if previous_tmpdir is None:
                    os.environ.pop("TMPDIR", None)
                else:
                    os.environ["TMPDIR"] = previous_tmpdir
                tempfile.tempdir = previous_tempdir


if __name__ == "__main__":
    raise SystemExit(main())
