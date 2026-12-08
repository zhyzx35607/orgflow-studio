"""Run task time tracking and reporting through the real OrgFlow browser app."""

from __future__ import annotations

import asyncio
import csv
import io
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from datetime import date, timedelta
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from orgflow_studio.time_entries import (
    DEMO_PROJECT_ID,
    DEMO_PROJECT_NAME,
    DEMO_TASK_ID,
    DEMO_TASK_TITLE,
    DEMO_WORKSPACE_ID,
)


def free_port() -> int:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return int(listener.getsockname()[1])


def api_request(url: str) -> Any:
    with urlopen(url, timeout=10) as response:
        return response.read()


def wait_for_server(url: str, process: subprocess.Popen[bytes], log_path: Path) -> None:
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"服务提前退出，日志位于 {log_path}")
        try:
            with urlopen(url, timeout=1):
                return
        except (OSError, URLError):
            time.sleep(0.25)
    raise RuntimeError(f"服务未能启动，日志位于 {log_path}")


def stop(process: subprocess.Popen[bytes] | None) -> None:
    if process is None or process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=5)


def assert_seed_data(api_base: str) -> None:
    query = urlencode({"actorId": "mem_lin"})
    entries = api_request(
        f"{api_base}/workspaces/{DEMO_WORKSPACE_ID}/time-entries?{query}"
    )
    records = {entry["id"]: entry for entry in json.loads(entries)}
    expected = {
        "time_entry_seed_lin": ("mem_lin", "2026-12-07", 55, "核对试点上线清单"),
        "time_entry_seed_zhou": ("mem_zhou", "2026-12-08", 40, "复查发布检查项"),
    }
    for entry_id, values in expected.items():
        entry = records.get(entry_id)
        if entry is None:
            raise RuntimeError(f"缺少演示工时记录 {entry_id}")
        actual = (entry["memberId"], entry["date"], entry["durationMinutes"], entry["description"])
        if actual != values:
            raise RuntimeError(f"演示记录 {entry_id} 内容不匹配：{actual}")
        if entry["projectId"] != DEMO_PROJECT_ID or entry["taskId"] != DEMO_TASK_ID:
            raise RuntimeError(f"演示记录 {entry_id} 未关联到预期项目任务")
        if entry["projectName"] != DEMO_PROJECT_NAME or entry["taskTitle"] != DEMO_TASK_TITLE:
            raise RuntimeError(f"演示记录 {entry_id} 项目或任务标题不匹配")


async def select_fastapi(page: Any) -> None:
    gateway = page.locator(".gateway-switch select")
    if await gateway.input_value() != "fastapi":
        async with page.expect_response(
            lambda response: response.url.endswith("/workspaces/ws_nebula/snapshot"),
            timeout=60_000,
        ) as snapshot_response:
            await gateway.select_option("fastapi")
        response = await snapshot_response.value
        if response.status != 200:
            raise RuntimeError(f"切换 FastAPI 网关时加载工作区失败：HTTP {response.status}")


async def select_member_filter(page: Any, member_id: str) -> None:
    await page.get_by_label("按成员筛选").select_option(member_id)


async def download_csv_rows(page: Any, target: Path) -> list[dict[str, str]]:
    async with page.expect_download() as download_info:
        await page.get_by_role("button", name="下载 CSV").click()
    download = await download_info.value
    await download.save_as(target)
    return list(csv.DictReader(io.StringIO(target.read_text(encoding="utf-8-sig"))))


def assert_csv_rows(
    rows: list[dict[str, str]],
    expected: list[tuple[str, str, str, int]],
) -> None:
    data_rows = [row for row in rows if row.get("项目") != "合计"]
    if len(data_rows) != len(expected):
        raise RuntimeError(f"CSV 明细行数量错误：{data_rows}")
    actual = [
        (row["项目"], row["成员"], row["任务"], int(row["实际用时（分钟）"]))
        for row in data_rows
    ]
    if actual != expected:
        raise RuntimeError(f"CSV 汇总明细不匹配，预期 {expected}，实际 {actual}")
    totals = [row for row in rows if row.get("项目") == "合计"]
    expected_total = sum(minutes for _, _, _, minutes in expected)
    if len(totals) != 1 or int(totals[0]["实际用时（分钟）"]) != expected_total:
        raise RuntimeError(f"CSV 汇总合计错误：{totals}")
    if totals[0]["实际用时"] != f"{expected_total} 分":
        hours, minutes = divmod(expected_total, 60)
        expected_label = f"{hours} 小时 {minutes} 分" if hours else f"{minutes} 分"
        if totals[0]["实际用时"] != expected_label:
            raise RuntimeError(f"CSV 汇总时长文字错误：{totals[0]['实际用时']}")


async def run_browser_flow(frontend_url: str, api_base: str, run_dir: Path) -> None:
    try:
        from playwright.async_api import async_playwright
    except ImportError as exc:
        raise RuntimeError(
            "请在当前 Python 环境安装 examples/team_time_off/requirements.txt"
        ) from exc

    browser_path = Path(
        os.environ.get("PLAYWRIGHT_BROWSERS_PATH", ROOT / ".tmp" / "playwright-browsers")
    ).resolve()
    if not browser_path.is_relative_to(ROOT.resolve()):
        raise RuntimeError(f"Playwright 浏览器目录须位于工作区内：{browser_path}")
    os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(browser_path)
    history_date = (date.today() - timedelta(days=1)).isoformat()
    stop_note = "浏览器验收：核对发布清单并完成启动计时"
    manual_note = "浏览器验收：补录前一日的检查记录"
    api_workspace = f"{api_base}/workspaces/{DEMO_WORKSPACE_ID}"

    async with async_playwright() as playwright:
        try:
            browser = await playwright.chromium.launch(headless=True, args=["--no-sandbox"])
        except Exception as exc:
            raise RuntimeError(
                "未找到 Chromium，请在工作区 .tmp/playwright-browsers 下运行 "
                "python -m playwright install chromium"
            ) from exc
        context = await browser.new_context(accept_downloads=True)
        page = await context.new_page()
        page.set_default_timeout(60_000)
        page.set_default_navigation_timeout(60_000)
        try:
            await page.goto(frontend_url, wait_until="domcontentloaded")
            await page.locator(".app-shell").wait_for()
            await select_fastapi(page)
            await page.get_by_role("button", name="项目工时与周报").click()
            await page.locator(".time-report-table").wait_for()

            week_input = page.get_by_label("周次")
            await week_input.fill("2026-12-08")
            report_rows = page.locator(".time-report-table tbody tr")
            await report_rows.nth(1).wait_for()
            if await report_rows.count() != 2:
                raise RuntimeError("演示周报应显示林知夏和周牧野两条汇总")
            await page.get_by_role("button", name="上一周").click()
            await page.get_by_text("所选周次和成员暂无工时记录。", exact=True).wait_for()
            await page.get_by_role("button", name="下一周").click()
            await report_rows.nth(1).wait_for()
            if await report_rows.count() != 2:
                raise RuntimeError("切回演示周次后没有恢复两条汇总")

            await select_member_filter(page, "mem_lin")
            lin_rows = page.locator(".time-report-table tbody tr")
            if await lin_rows.count() != 1 or "林知夏" not in await lin_rows.first.inner_text():
                raise RuntimeError("林知夏筛选没有只显示她的演示工时")
            assert_csv_rows(
                await download_csv_rows(page, run_dir / "lin-report.csv"),
                [(DEMO_PROJECT_NAME, "林知夏", DEMO_TASK_TITLE, 55)],
            )

            await select_member_filter(page, "mem_zhou")
            zhou_rows = page.locator(".time-report-table tbody tr")
            if await zhou_rows.count() != 1 or "周牧野" not in await zhou_rows.first.inner_text():
                raise RuntimeError("周牧野筛选没有只显示他的演示工时")
            assert_csv_rows(
                await download_csv_rows(page, run_dir / "zhou-report.csv"),
                [(DEMO_PROJECT_NAME, "周牧野", DEMO_TASK_TITLE, 40)],
            )

            await select_member_filter(page, "all")
            all_rows = page.locator(".time-report-table tbody tr")
            if await all_rows.count() != 2:
                raise RuntimeError("清除成员筛选后应恢复两条演示汇总")
            assert_csv_rows(
                await download_csv_rows(page, run_dir / "team-report.csv"),
                [
                    (DEMO_PROJECT_NAME, "林知夏", DEMO_TASK_TITLE, 55),
                    (DEMO_PROJECT_NAME, "周牧野", DEMO_TASK_TITLE, 40),
                ],
            )
            if await page.get_by_text("合计 1 小时 35 分", exact=False).count() == 0:
                raise RuntimeError("页面未显示 95 分钟的周报合计")
            await page.get_by_role("button", name="打开任务").first.click()
            await page.get_by_text(DEMO_TASK_TITLE, exact=True).first.wait_for()
            if await page.get_by_text(DEMO_PROJECT_NAME, exact=True).count() == 0:
                raise RuntimeError("汇总行没有导航到对应项目任务")

            async with page.expect_response(
                lambda response: response.url.endswith("/time-entries/start")
                and response.request.method == "POST"
                and response.status == 201,
                timeout=60_000,
            ):
                await page.get_by_role("button", name="开始计时").click()
            await page.get_by_text("正在计时", exact=False).wait_for()

            await page.reload(wait_until="domcontentloaded")
            await page.locator(".app-shell").wait_for()
            await select_fastapi(page)
            await page.get_by_role("button", name="项目工时与周报").click()
            await page.locator(".time-running-card").wait_for()
            if await page.locator(".time-running-card").get_by_text("正在计时", exact=False).count() != 1:
                raise RuntimeError("刷新页面并重新连接后没有找到正在计时的任务")
            if await page.get_by_text(DEMO_TASK_TITLE, exact=True).count() == 0:
                raise RuntimeError("正在计时的记录未保留原任务")

            await page.get_by_label("停止计时的工作说明").fill(stop_note)
            async with page.expect_response(
                lambda response: "/time-entries/" in response.url
                and response.url.endswith("/stop")
                and response.request.method == "POST"
                and response.status == 200,
                timeout=60_000,
            ):
                await page.get_by_role("button", name="停止计时").click()
            await page.get_by_text(stop_note, exact=True).wait_for()
            entries_url = f"{api_workspace}/time-entries?{urlencode({'actorId': 'mem_lin'})}"
            records = json.loads(api_request(entries_url))
            stopped = next((entry for entry in records if entry["description"] == stop_note), None)
            if not stopped or stopped["status"] != "completed" or stopped["durationMinutes"] < 1:
                raise RuntimeError(f"停止后的记录没有保存有效时长和说明：{stopped}")

            await page.get_by_label("工作日期").fill(history_date)
            await page.get_by_label("时长（分钟）").fill("37")
            await page.get_by_placeholder("例如：完成接口联调并记录问题").fill(manual_note)
            async with page.expect_response(
                lambda response: response.url.endswith("/time-entries")
                and response.request.method == "POST"
                and response.status == 201,
                timeout=60_000,
            ):
                await page.get_by_role("button", name="保存补录").click()
            await page.get_by_text(manual_note, exact=True).wait_for()
            manual = next((entry for entry in json.loads(api_request(entries_url)) if entry["description"] == manual_note), None)
            if not manual or manual["date"] != history_date or manual["durationMinutes"] != 37:
                raise RuntimeError(f"历史补录的日期、时长或说明有误：{manual}")

            await page.reload(wait_until="domcontentloaded")
            await page.locator(".app-shell").wait_for()
            await select_fastapi(page)
            await page.get_by_role("button", name="项目工时与周报").click()
            await page.get_by_text(stop_note, exact=True).wait_for()
            await page.get_by_text(manual_note, exact=True).wait_for()
            refreshed_records = json.loads(api_request(entries_url))
            persisted_manual = next((entry for entry in refreshed_records if entry["id"] == manual["id"]), None)
            if not persisted_manual or persisted_manual["durationMinutes"] != 37:
                raise RuntimeError("页面刷新后历史工时的时长没有保留")

            await page.get_by_label("空间:").select_option("ws_harbor")
            await page.get_by_label("当前成员").locator("option[value='mem_tang']").wait_for(state="attached")
            await page.get_by_label("当前成员").select_option("mem_tang")
            await page.get_by_role("button", name="项目工时与周报").click()
            await page.get_by_text("当前项目暂无可记录工时的任务。", exact=True).wait_for()
            await page.get_by_text("所选周次和成员暂无工时记录。", exact=True).wait_for()
            if await page.get_by_text("核对试点上线清单", exact=True).count():
                raise RuntimeError("海港空间成员看到了星云空间的工时说明")

            denied_url = (
                f"{api_base}/workspaces/ws_nebula/time-entries?"
                f"{urlencode({'actorId': 'mem_tang'})}"
            )
            try:
                api_request(denied_url)
            except HTTPError as exc:
                if exc.code != 403:
                    raise RuntimeError(f"跨空间查询应返回 403，实际为 HTTP {exc.code}") from exc
            else:
                raise RuntimeError("海港空间成员可以访问星云空间工时")

            print(
                "已通过真实浏览器核对演示数据、周次与成员筛选、CSV 汇总、任务导航、"
                "计时刷新恢复、停止、历史补录和跨空间访问限制。"
            )
            print(f"计时记录 {stopped['id']}：{stopped['durationMinutes']} 分钟，说明“{stop_note}”。")
            print(f"历史记录 {manual['id']}：{manual['date']}，37 分钟，说明“{manual_note}”。")
        finally:
            await context.close()
            await browser.close()


def main() -> int:
    if not (ROOT / "node_modules" / "vite").is_dir():
        print("请先在仓库根目录运行 npm ci", file=sys.stderr)
        return 1

    workspace_tmp = ROOT / ".tmp"
    workspace_tmp.mkdir(exist_ok=True)
    run_dir = Path(tempfile.mkdtemp(prefix="time-entries-", dir=workspace_tmp))
    old_tempdir = tempfile.tempdir
    old_tmpdir = os.environ.get("TMPDIR")
    tempfile.tempdir = str(run_dir)
    os.environ["TMPDIR"] = str(run_dir)
    api_process: subprocess.Popen[bytes] | None = None
    web_process: subprocess.Popen[bytes] | None = None
    try:
        api_port = free_port()
        web_port = free_port()
        api_base = f"http://127.0.0.1:{api_port}/api"
        api_log = run_dir / "api.log"
        web_log = run_dir / "vite.log"
        env = os.environ.copy()
        env["ORGFLOW_DB_PATH"] = str(run_dir / "orgflow.sqlite3")
        env["ORGFLOW_API_TARGET"] = f"http://127.0.0.1:{api_port}"
        with api_log.open("wb") as log_handle:
            api_process = subprocess.Popen(
                [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(api_port)],
                cwd=ROOT / "backend",
                env=env,
                stdout=log_handle,
                stderr=subprocess.STDOUT,
            )
        wait_for_server(f"{api_base}/health", api_process, api_log)
        assert_seed_data(api_base)

        with web_log.open("wb") as log_handle:
            web_process = subprocess.Popen(
                ["npm", "run", "dev", "--", "--host", "127.0.0.1", "--port", str(web_port), "--strictPort"],
                cwd=ROOT,
                env=env,
                stdout=log_handle,
                stderr=subprocess.STDOUT,
            )
        frontend_url = f"http://127.0.0.1:{web_port}"
        wait_for_server(frontend_url, web_process, web_log)
        asyncio.run(run_browser_flow(frontend_url, api_base, run_dir))
        return 0
    except Exception as exc:  # noqa: BLE001 - report all browser and startup failures as smoke failures
        print(f"项目工时浏览器冒烟失败：{exc}", file=sys.stderr)
        if api_process and api_process.poll() is not None:
            log = run_dir / "api.log"
            if log.exists():
                print(log.read_text(encoding="utf-8", errors="replace"), file=sys.stderr)
        if web_process and web_process.poll() is not None:
            log = run_dir / "vite.log"
            if log.exists():
                print(log.read_text(encoding="utf-8", errors="replace"), file=sys.stderr)
        return 1
    finally:
        stop(web_process)
        stop(api_process)
        tempfile.tempdir = old_tempdir
        if old_tmpdir is None:
            os.environ.pop("TMPDIR", None)
        else:
            os.environ["TMPDIR"] = old_tmpdir
        shutil.rmtree(run_dir, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
