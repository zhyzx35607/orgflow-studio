"""通过真实 OrgFlow UI、FastAPI 和 Chromium 验证工时补录即时反馈。"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import shutil
import sqlite3
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlencode, urlsplit
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
WORKSPACE_ID = "ws_nebula"
PROJECT_ID = "meeting_seed_nebula"
TASK_ID = "project_task_seed_nebula"
ACTOR_ID = "mem_lin"
WORKSPACE_PATH = f"/workspaces/{WORKSPACE_ID}"

sys.path.insert(0, str(ROOT))

from orgflow_studio.time_entries.smoke import assert_seed_data, select_fastapi  # noqa: E402
from smoke_orgflow_task_calendar_recovery import browser_tempdir, services  # noqa: E402
from smoke_task_calendar import find_browser  # noqa: E402


def get_entries(api_url: str) -> list[dict[str, Any]]:
    query = urlencode({"actorId": ACTOR_ID})
    with urlopen(f"{api_url}{WORKSPACE_PATH}/time-entries?{query}", timeout=15) as response:
        return json.load(response)


def format_duration(minutes: int) -> str:
    hours, remainder = divmod(minutes, 60)
    return f"{hours} 小时 {remainder} 分" if hours else f"{remainder} 分"


def entry_totals(entries: list[dict[str, Any]]) -> tuple[int, int]:
    task_entries = [entry for entry in entries if entry["taskId"] == TASK_ID]
    completed_minutes = sum(
        entry["durationMinutes"] for entry in task_entries if entry["status"] == "completed"
    )
    return len(task_entries), completed_minutes


def database_totals(database_path: Path) -> tuple[int, int]:
    with sqlite3.connect(f"{database_path.as_uri()}?mode=ro", uri=True) as connection:
        row = connection.execute(
            "SELECT COUNT(*), COALESCE(SUM(CASE WHEN status = 'completed' "
            "THEN duration_minutes ELSE 0 END), 0) FROM time_entries "
            "WHERE workspace_id = ? AND project_id = ? AND task_id = ?",
            (WORKSPACE_ID, PROJECT_ID, TASK_ID),
        ).fetchone()
    if row is None:
        raise RuntimeError("无法读取工时 SQLite 汇总。")
    return int(row[0]), int(row[1])


def assert_entry_totals(
    entries: list[dict[str, Any]], database_path: Path, expected_count: int, expected_minutes: int,
) -> tuple[int, int]:
    api_totals = entry_totals(entries)
    sqlite_totals = database_totals(database_path)
    expected = (expected_count, expected_minutes)
    if api_totals != expected:
        raise RuntimeError(f"工时 API 汇总错误：{api_totals} != {expected}")
    if sqlite_totals != expected:
        raise RuntimeError(f"工时 SQLite 汇总错误：{sqlite_totals} != {expected}")
    if api_totals != sqlite_totals:
        raise RuntimeError(f"工时 API 与 SQLite 汇总不一致：{api_totals} != {sqlite_totals}")
    return expected


def assert_database_entry(database_path: Path, entry: dict[str, Any]) -> None:
    with sqlite3.connect(f"{database_path.as_uri()}?mode=ro", uri=True) as connection:
        connection.row_factory = sqlite3.Row
        row = connection.execute(
            "SELECT workspace_id, project_id, task_id, member_id, work_date, "
            "duration_minutes, description, status FROM time_entries WHERE id = ?",
            (entry["id"],),
        ).fetchone()
    if row is None:
        raise RuntimeError(f"保存后的工时记录未写入 SQLite：{entry['id']}")
    actual = dict(row)
    expected = {
        "workspace_id": WORKSPACE_ID,
        "project_id": PROJECT_ID,
        "task_id": TASK_ID,
        "member_id": ACTOR_ID,
        "work_date": entry["date"],
        "duration_minutes": entry["durationMinutes"],
        "description": entry["description"],
        "status": "completed",
    }
    if actual != expected:
        raise RuntimeError(f"工时 API 与 SQLite 内容不匹配：{actual} != {expected}")


async def run_browser_flow(
    frontend_url: str,
    api_url: str,
    database_path: Path,
    run_dir: Path,
    browser_executable: Path | None,
    reference_date: datetime,
) -> None:
    from playwright.async_api import Error as PlaywrightError
    from playwright.async_api import async_playwright, expect

    today = reference_date.date().isoformat()
    description = f"浏览器验收：检查补录即时反馈 {run_dir.name}"
    expected_minutes = 37
    errors: dict[str, list[str]] = {"console.error": [], "pageerror": [], "http5xx": []}
    writes: list[dict[str, str]] = []
    expected_http5xx: list[str] = []
    expect.set_options(timeout=30_000)

    async with async_playwright() as playwright:
        executable = find_browser(playwright, browser_executable)
        print(f"复用现有 Chromium：{executable}", flush=True)
        browser = await playwright.chromium.launch(
            executable_path=str(executable), headless=True, args=["--no-sandbox"],
        )
        context = None
        page = None
        try:
            context = await browser.new_context(
                timezone_id="UTC", viewport={"width": 1440, "height": 1100},
            )
            page = await context.new_page()
            page.set_default_timeout(30_000)
            page.on(
                "console",
                lambda message: errors["console.error"].append(message.text)
                if message.type == "error" else None,
            )
            page.on("pageerror", lambda error: errors["pageerror"].append(str(error)))
            context.on(
                "response",
                lambda response: errors["http5xx"].append(
                    f"HTTP {response.status}: {urlsplit(response.url).path}"
                ) if response.status >= 500 else None,
            )

            def record_write(request: Any) -> None:
                path = urlsplit(request.url).path
                if path.startswith("/api/") and request.method in {"POST", "PUT", "PATCH", "DELETE"}:
                    writes.append({"method": request.method, "path": path})

            context.on("request", record_write)

            await page.goto(frontend_url, wait_until="domcontentloaded", timeout=120_000)
            await expect(page.locator(".app-shell")).to_be_visible()
            await select_fastapi(page)
            await page.get_by_role("button", name="会议纪要行动项", exact=True).click()
            await page.get_by_role("button", name="项目任务列表", exact=True).click()
            await page.get_by_label("筛选项目", exact=True).select_option(PROJECT_ID)

            task_row = page.locator(f"#project-task-{TASK_ID}")
            await expect(task_row.locator(".meeting-task-title")).to_have_text("确认上线清单")
            await task_row.get_by_role("button", name="记录实际用时", exact=True).click()
            panel = task_row.locator(".task-time-panel")
            await expect(panel.locator(".task-time-entry")).to_have_count(2)
            await page.get_by_label("补录日期", exact=True).fill(today)
            await page.get_by_label("补录时长（分钟）", exact=True).fill(str(expected_minutes))
            await page.get_by_label("补录工作说明", exact=True).fill(description)

            entry_path = f"/api{WORKSPACE_PATH}/time-entries"
            async with page.expect_response(
                lambda response: urlsplit(response.url).path == entry_path
                and response.request.method == "POST",
                timeout=60_000,
            ) as save_response:
                await page.get_by_role("button", name="保存补录", exact=True).click()
            response = await save_response.value
            if response.status != 201:
                raise RuntimeError(f"真实 UI 工时补录接口返回 HTTP {response.status}")
            saved_entry = await response.json()
            expected_entry = {
                "workspaceId": WORKSPACE_ID,
                "projectId": PROJECT_ID,
                "taskId": TASK_ID,
                "memberId": ACTOR_ID,
                "date": today,
                "durationMinutes": expected_minutes,
                "description": description,
                "status": "completed",
            }
            actual_entry = {key: saved_entry.get(key) for key in expected_entry}
            if actual_entry != expected_entry:
                raise RuntimeError(f"补录 API 返回内容错误：{actual_entry} != {expected_entry}")

            await expect(panel.get_by_role("status")).to_have_text("补录记录已保存。")
            saved_card = panel.locator(".task-time-entry").filter(has_text=description)
            await expect(saved_card).to_have_count(1)
            await expect(saved_card).to_contain_text(f"{today} · {expected_minutes} 分")
            await expect(panel.locator(".task-time-entry")).to_have_count(3)

            api_entries = get_entries(api_url)
            api_saved = next((entry for entry in api_entries if entry["id"] == saved_entry["id"]), None)
            if api_saved != saved_entry:
                raise RuntimeError(f"API 查询未立即返回刚保存的记录：{api_saved}")
            assert_database_entry(database_path, saved_entry)
            record_count, total_minutes = assert_entry_totals(
                api_entries, database_path, expected_count=3, expected_minutes=55 + 40 + expected_minutes,
            )
            expected_summary = f"{record_count} 条记录 · 累计 {format_duration(total_minutes)}"
            await expect(panel.locator(".task-time-heading span")).to_have_text(expected_summary)

            screenshot_path = run_dir / "time-entry-feedback.png"
            await page.screenshot(path=str(screenshot_path), full_page=True, animations="disabled")
            if not screenshot_path.is_file() or screenshot_path.stat().st_size == 0:
                raise RuntimeError("无法保存补录成功后的页面截图。")
            print("已保存补录成功状态截图。", flush=True)

            await page.reload(wait_until="domcontentloaded", timeout=120_000)
            await expect(page.locator(".app-shell")).to_be_visible()
            await select_fastapi(page)
            await page.get_by_role("button", name="会议纪要行动项", exact=True).click()
            await page.get_by_role("button", name="项目任务列表", exact=True).click()
            await page.get_by_label("筛选项目", exact=True).select_option(PROJECT_ID)
            refreshed_task = page.locator(f"#project-task-{TASK_ID}")
            await expect(refreshed_task.locator(".meeting-task-title")).to_have_text("确认上线清单")
            await refreshed_task.get_by_role("button", name="记录实际用时", exact=True).click()
            refreshed_panel = refreshed_task.locator(".task-time-panel")
            await expect(refreshed_panel.locator(".task-time-entry")).to_have_count(3)
            await expect(
                refreshed_panel.locator(".task-time-entry").filter(has_text=description)
            ).to_have_count(1)
            refreshed_api_entries = get_entries(api_url)
            if next((entry for entry in refreshed_api_entries if entry["id"] == saved_entry["id"]), None) != saved_entry:
                raise RuntimeError("刷新后 API 中的工时记录没有保留。")
            refreshed_count, refreshed_minutes = assert_entry_totals(
                refreshed_api_entries, database_path, expected_count=record_count, expected_minutes=total_minutes,
            )
            refreshed_summary = f"{refreshed_count} 条记录 · 累计 {format_duration(refreshed_minutes)}"
            await expect(refreshed_panel.locator(".task-time-heading span")).to_have_text(refreshed_summary)

            failure_date = today
            failure_minutes = 29
            failure_description = f"浏览器验收：模拟后端失败 {run_dir.name}"
            await page.get_by_label("补录日期", exact=True).fill(failure_date)
            await page.get_by_label("补录时长（分钟）", exact=True).fill(str(failure_minutes))
            await page.get_by_label("补录工作说明", exact=True).fill(failure_description)

            async def fail_manual_save(route: Any, request: Any) -> None:
                if request.method != "POST" or urlsplit(request.url).path != entry_path:
                    await route.continue_()
                    return
                await route.fulfill(
                    status=500,
                    content_type="application/json",
                    body=json.dumps({"detail": "模拟后端保存失败"}, ensure_ascii=False),
                )

            route_pattern = f"**{entry_path}"
            await page.route(route_pattern, fail_manual_save)
            try:
                async with page.expect_response(
                    lambda response: urlsplit(response.url).path == entry_path
                    and response.request.method == "POST",
                    timeout=60_000,
                ) as failed_save_response:
                    await page.get_by_role("button", name="保存补录", exact=True).click()
                failure_response = await failed_save_response.value
                if failure_response.status != 500:
                    raise RuntimeError(f"模拟后端失败接口返回 HTTP {failure_response.status}")
            finally:
                await page.unroute(route_pattern, fail_manual_save)

            expected_failure_http = f"HTTP 500: {entry_path}"
            expected_http5xx.append(expected_failure_http)
            await expect(page.get_by_role("alert")).to_have_text("模拟后端保存失败")
            await expect(page.get_by_role("status")).to_have_count(0)
            await expect(page.get_by_label("补录日期", exact=True)).to_have_value(failure_date)
            await expect(page.get_by_label("补录时长（分钟）", exact=True)).to_have_value(str(failure_minutes))
            await expect(page.get_by_label("补录工作说明", exact=True)).to_have_value(failure_description)
            failed_api_entries = get_entries(api_url)
            assert_entry_totals(
                failed_api_entries, database_path,
                expected_count=record_count, expected_minutes=total_minutes,
            )
            failure_screenshot_path = run_dir / "time-entry-feedback-failure.png"
            await page.screenshot(
                path=str(failure_screenshot_path), full_page=True, animations="disabled",
            )
            if not failure_screenshot_path.is_file() or failure_screenshot_path.stat().st_size == 0:
                raise RuntimeError("无法保存后端失败状态页面截图。")
            print("已保存后端失败状态截图；输入保留且未显示成功提示。", flush=True)

            expected_writes = [
                {"method": "POST", "path": entry_path},
                {"method": "POST", "path": entry_path},
            ]
            if writes != expected_writes:
                raise RuntimeError(f"浏览器发出的写请求超出预期：{writes}")
            unexpected_http5xx = list(errors["http5xx"])
            for expected_failure in expected_http5xx:
                try:
                    unexpected_http5xx.remove(expected_failure)
                except ValueError as exc:
                    raise RuntimeError(
                        f"未观察到预期的后端失败响应：{expected_failure}；实际 {errors['http5xx']}"
                    ) from exc
            expected_network_failure_console_error = (
                "Failed to load resource: the server responded with a status of 500 (Internal Server Error)"
            )
            unexpected_console_errors = [
                message for message in errors["console.error"]
                if message != expected_network_failure_console_error
            ]
            if unexpected_console_errors or errors["pageerror"] or unexpected_http5xx:
                raise RuntimeError(
                    f"浏览器出现非预期错误：console.error={unexpected_console_errors}，"
                    f"pageerror={errors['pageerror']}，http5xx={unexpected_http5xx}"
                )
            if datetime.now(UTC).date() != reference_date.date():
                raise RuntimeError("smoke 执行期间跨越 UTC 日期，请重新运行。")
            print(
                "真实补录立即反馈、API/SQLite 保存、刷新后持久化和后端失败保护验证通过。",
                flush=True,
            )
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
            diagnostics.append(f"浏览器错误：{errors}；API 写请求：{writes}")
            raise RuntimeError("\n".join(diagnostics)) from exc
        finally:
            if context is not None:
                await context.close()
            await browser.close()


def main() -> int:
    parser = argparse.ArgumentParser(
        description="使用隔离 SQLite、真实 FastAPI/Vite 和 Chromium 验证工时补录反馈。",
    )
    parser.add_argument(
        "--browser-executable", type=Path,
        help="复用指定的 Chromium；默认查找现有 Playwright 缓存。",
    )
    args = parser.parse_args()
    if not (ROOT / "node_modules/vite").is_dir():
        print("缺少已安装的 Vite；请先运行 npm ci，本脚本不会安装依赖。", file=sys.stderr)
        return 1

    tmp_root = Path(os.environ.get("TMPDIR", tempfile.gettempdir())).expanduser().resolve()
    if tmp_root.is_relative_to(ROOT):
        print("TMPDIR 必须位于仓库外，以避免在工作区留下运行产物。", file=sys.stderr)
        return 1
    tmp_root.mkdir(parents=True, exist_ok=True)
    output_setting = os.environ.get("ORGFLOW_TIME_ENTRY_SMOKE_OUTPUT_DIR")
    output_dir = Path(output_setting).expanduser().resolve() if output_setting else tmp_root / "orgflow-time-entry-feedback"
    output_dir.mkdir(parents=True, exist_ok=True)
    artifact_names = (
        "time-entry-feedback.png", "time-entry-feedback-failure.png", "backend.log", "vite.log",
    )
    for artifact_name in artifact_names:
        (output_dir / artifact_name).unlink(missing_ok=True)

    try:
        with tempfile.TemporaryDirectory(prefix="orgflow-time-entry-feedback-", dir=tmp_root) as temporary_dir:
            run_dir = Path(temporary_dir)
            try:
                reference_date = datetime.now(UTC)
                with services(run_dir) as (api_url, frontend_url, database_path):
                    assert_seed_data(f"{api_url}/api")
                    baseline = get_entries(f"{api_url}/api")
                    if len(baseline) != 2:
                        raise RuntimeError(f"隔离数据库应包含两条初始工时记录，实际 {len(baseline)} 条。")
                    with browser_tempdir(run_dir):
                        asyncio.run(run_browser_flow(
                            frontend_url, f"{api_url}/api", database_path, run_dir,
                            args.browser_executable, reference_date,
                        ))
            finally:
                for artifact_name in artifact_names:
                    source = run_dir / artifact_name
                    if source.is_file():
                        shutil.copy2(source, output_dir / artifact_name)
    except Exception as exc:
        print(f"工时补录即时反馈 smoke 失败：{exc}", file=sys.stderr)
        print(f"截图和服务日志：{output_dir}", file=sys.stderr)
        return 1
    print(f"工时补录即时反馈 smoke 通过；截图和服务日志保留在 {output_dir}。")
    print("临时数据库、浏览器和其他运行时产物已清理。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
