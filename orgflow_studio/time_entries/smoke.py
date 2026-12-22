"""Run task time tracking and reporting through the real OrgFlow browser app."""

from __future__ import annotations

import asyncio
import csv
import io
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
from datetime import UTC, datetime, timedelta
from importlib import import_module
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

_time_entries = import_module("orgflow_studio.time_entries")
DEMO_PROJECT_ID = _time_entries.DEMO_PROJECT_ID
DEMO_PROJECT_NAME = _time_entries.DEMO_PROJECT_NAME
DEMO_TASK_ID = _time_entries.DEMO_TASK_ID
DEMO_TASK_TITLE = _time_entries.DEMO_TASK_TITLE
DEMO_WORKSPACE_ID = _time_entries.DEMO_WORKSPACE_ID


def free_port() -> int:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return int(listener.getsockname()[1])


def api_request(url: str) -> Any:
    with urlopen(url, timeout=10) as response:
        return response.read()


def api_post_json(url: str, payload: dict[str, Any]) -> Any:
    request = Request(
        url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urlopen(request, timeout=10) as response:
        return response.read()


def create_project_filter_fixture(api_base: str) -> str:
    workspace = f"{api_base}/workspaces/{DEMO_WORKSPACE_ID}"
    passage = "项目筛选冒烟创建独立的空记录项目。"
    meeting = json.loads(api_post_json(
        f"{workspace}/meetings",
        {
            "title": "项目筛选验收样例",
            "meetingDate": "2026-12-08",
            "notes": passage,
            "createdBy": "mem_lin",
        },
    ))
    result = json.loads(api_post_json(
        f"{workspace}/meetings/{meeting['id']}/tasks",
        {
            "actorId": "mem_lin",
            "tasks": [{
                "title": "检查项目筛选",
                "assigneeId": "mem_lin",
                "dueDate": "2026-12-11",
                "sourcePassage": passage,
            }],
        },
    ))
    created = result.get("created", [])
    if len(created) != 1 or created[0]["meetingId"] != meeting["id"]:
        raise RuntimeError(f"未能创建项目筛选用的独立临时项目：{result}")
    listed_tasks = json.loads(api_request(f"{workspace}/tasks"))
    if not any(task["id"] == created[0]["id"] for task in listed_tasks):
        raise RuntimeError("项目筛选用任务未出现在工作空间任务列表中")
    return meeting["id"]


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
    if process is None:
        return
    try:
        os.killpg(process.pid, signal.SIGTERM)
    except ProcessLookupError:
        return
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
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


async def run_browser_flow(
    frontend_url: str,
    api_base: str,
    run_dir: Path,
    empty_project_id: str,
) -> None:
    try:
        from playwright.async_api import async_playwright, expect
    except ImportError as exc:
        raise RuntimeError(
            "请在当前 Python 环境安装 examples/team_time_off/requirements.txt"
        ) from exc

    browser_path = Path(
        os.environ.get("PLAYWRIGHT_BROWSERS_PATH", ROOT / ".tmp" / "playwright-browsers")
    )
    os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(browser_path)
    history_date = (datetime.now(UTC).date() - timedelta(days=1)).isoformat()
    stop_note = "浏览器验收：核对发布清单并完成启动计时"
    manual_note = "浏览器验收：补录前一日的检查记录"
    edited_note = "浏览器验收：修正补录的复查说明"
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
        stage = "打开项目工时页面"
        try:
            await page.goto(frontend_url, wait_until="commit")
            await page.locator(".app-shell").wait_for()
            stage = "切换 FastAPI 网关"
            await select_fastapi(page)
            stage = "加载项目周报"
            await page.get_by_role("button", name="项目工时与周报").click()
            await page.locator(".time-report-table").wait_for()

            week_input = page.get_by_label("周次")
            await week_input.fill("2026-12-08")
            report_rows = page.locator(".time-report-table tbody tr")
            await report_rows.nth(1).wait_for()
            await expect(report_rows).to_have_count(2, timeout=60_000)
            await page.get_by_role("button", name="上一周").click()
            await page.get_by_text("所选周次和成员暂无工时记录。", exact=True).wait_for()
            await page.get_by_role("button", name="下一周").click()
            await expect(report_rows).to_have_count(2, timeout=60_000)

            await select_member_filter(page, "mem_lin")
            lin_rows = page.locator(".time-report-table tbody tr")
            await expect(lin_rows).to_have_count(1, timeout=60_000)
            await expect(lin_rows.first).to_contain_text("林知夏", timeout=60_000)
            assert_csv_rows(
                await download_csv_rows(page, run_dir / "lin-report.csv"),
                [(DEMO_PROJECT_NAME, "林知夏", DEMO_TASK_TITLE, 55)],
            )

            await select_member_filter(page, "mem_zhou")
            zhou_rows = page.locator(".time-report-table tbody tr")
            await expect(zhou_rows).to_have_count(1, timeout=60_000)
            await expect(zhou_rows.first).to_contain_text("周牧野", timeout=60_000)
            assert_csv_rows(
                await download_csv_rows(page, run_dir / "zhou-report.csv"),
                [(DEMO_PROJECT_NAME, "周牧野", DEMO_TASK_TITLE, 40)],
            )

            await select_member_filter(page, "all")
            all_rows = page.locator(".time-report-table tbody tr")
            await expect(all_rows).to_have_count(2, timeout=60_000)
            assert_csv_rows(
                await download_csv_rows(page, run_dir / "team-report.csv"),
                [
                    (DEMO_PROJECT_NAME, "林知夏", DEMO_TASK_TITLE, 55),
                    (DEMO_PROJECT_NAME, "周牧野", DEMO_TASK_TITLE, 40),
                ],
            )
            await expect(page.get_by_text("合计 1 小时 35 分", exact=False)).to_be_visible(timeout=60_000)

            stage = "筛选并导出不同项目的周报"
            project_filter = page.get_by_label("按项目筛选")
            await project_filter.locator(f'option[value="{empty_project_id}"]').wait_for(
                state="attached", timeout=15_000
            )
            await project_filter.select_option(empty_project_id)
            if await project_filter.input_value() != empty_project_id:
                raise RuntimeError("没有选中临时创建的空记录项目")
            await page.get_by_text("所选周次和成员暂无工时记录。", exact=True).wait_for()
            assert_csv_rows(await download_csv_rows(page, run_dir / "empty-project-report.csv"), [])
            await project_filter.select_option(DEMO_PROJECT_ID)
            project_rows = page.locator(".time-report-table tbody tr")
            await expect(project_filter).to_have_value(DEMO_PROJECT_ID, timeout=60_000)
            await expect(project_rows).to_have_count(2, timeout=60_000)
            assert_csv_rows(
                await download_csv_rows(page, run_dir / "project-report.csv"),
                [
                    (DEMO_PROJECT_NAME, "林知夏", DEMO_TASK_TITLE, 55),
                    (DEMO_PROJECT_NAME, "周牧野", DEMO_TASK_TITLE, 40),
                ],
            )
            await page.get_by_role("button", name="打开任务").first.click()
            original_task = page.locator(f"#project-task-{DEMO_TASK_ID}")
            await original_task.wait_for()
            await original_task.locator(".task-time-panel").wait_for()
            original_task_text = await original_task.inner_text()
            if DEMO_TASK_TITLE not in original_task_text or DEMO_PROJECT_NAME not in original_task_text:
                raise RuntimeError("汇总行没有导航到并展开对应项目任务的实际用时")

            stage = "开始任务计时"
            async with page.expect_response(
                lambda response: response.url.endswith("/time-entries/start")
                and response.request.method == "POST",
                timeout=60_000,
            ) as start_response:
                await page.get_by_role("button", name="开始计时").click()
            response = await start_response.value
            if response.status != 201:
                raise RuntimeError(f"开始计时接口返回 HTTP {response.status}")
            await page.get_by_text("正在计时", exact=False).wait_for()

            stage = "重载后恢复正在计时任务"
            await page.reload(wait_until="domcontentloaded")
            await page.locator(".app-shell").wait_for()
            await select_fastapi(page)
            await page.get_by_role("button", name="会议纪要行动项").click()
            await page.get_by_role("button", name="项目任务列表").click()
            await page.get_by_label("筛选项目").select_option(DEMO_PROJECT_ID)
            refreshed_running_task = page.locator(f"#project-task-{DEMO_TASK_ID}")
            await refreshed_running_task.wait_for()
            time_toggle = refreshed_running_task.locator(
                f'button[aria-controls="task-time-{DEMO_TASK_ID}"]'
            )
            await time_toggle.evaluate("""button => {
                if (button.getAttribute('aria-expanded') === 'false') button.click();
            }""")
            await expect(time_toggle).to_have_attribute("aria-expanded", "true", timeout=60_000)
            time_panel = refreshed_running_task.locator(".task-time-panel")
            await time_panel.wait_for()
            running_card = refreshed_running_task.locator(".task-time-running-card")
            await running_card.wait_for()
            await expect(time_panel.get_by_text("正在计时", exact=True)).to_be_visible(timeout=60_000)
            await expect(running_card.get_by_text("当前计时", exact=True)).to_be_visible(timeout=60_000)
            await expect(
                page.locator(f"#project-task-{DEMO_TASK_ID}").get_by_text(DEMO_TASK_TITLE, exact=True)
            ).to_be_visible(timeout=60_000)

            await page.get_by_label("停止计时工作说明").fill(stop_note)
            stage = "停止任务计时"
            async with page.expect_response(
                lambda response: "/time-entries/" in response.url
                and response.url.endswith("/stop")
                and response.request.method == "POST",
                timeout=60_000,
            ) as stop_response:
                await page.get_by_role("button", name="停止并保存").click()
            response = await stop_response.value
            if response.status != 200:
                raise RuntimeError(f"停止计时接口返回 HTTP {response.status}")
            await page.get_by_text(stop_note, exact=True).wait_for()
            entries_url = f"{api_workspace}/time-entries?{urlencode({'actorId': 'mem_lin'})}"
            records = json.loads(api_request(entries_url))
            stopped = next((entry for entry in records if entry["description"] == stop_note), None)
            if not stopped or stopped["status"] != "completed" or stopped["durationMinutes"] < 1:
                raise RuntimeError(f"停止后的记录没有保存有效时长和说明：{stopped}")

            await page.get_by_label("补录日期").fill(history_date)
            await page.get_by_label("补录时长（分钟）").fill("37")
            await page.get_by_label("补录工作说明").fill(manual_note)
            stage = "手工补录历史用时"
            async with page.expect_response(
                lambda response: response.url.endswith("/time-entries")
                and response.request.method == "POST",
                timeout=60_000,
            ) as manual_response:
                await page.get_by_role("button", name="保存补录").click()
            response = await manual_response.value
            if response.status != 201:
                raise RuntimeError(f"手工补录接口返回 HTTP {response.status}")
            await page.get_by_text(manual_note, exact=True).wait_for()
            manual = next((entry for entry in json.loads(api_request(entries_url)) if entry["description"] == manual_note), None)
            if not manual or manual["date"] != history_date or manual["durationMinutes"] != 37:
                raise RuntimeError(f"历史补录的日期、时长或说明有误：{manual}")

            await page.reload(wait_until="domcontentloaded")
            await page.locator(".app-shell").wait_for()
            await select_fastapi(page)
            await page.get_by_role("button", name="会议纪要行动项").click()
            await page.get_by_role("button", name="项目任务列表").click()
            await page.get_by_label("筛选项目").select_option(DEMO_PROJECT_ID)
            refreshed_task = page.locator(f"#project-task-{DEMO_TASK_ID}")
            await refreshed_task.wait_for()
            if await refreshed_task.locator(".task-time-panel").count() == 0:
                await refreshed_task.get_by_role("button", name="记录实际用时").click()
            await refreshed_task.locator(".task-time-panel").wait_for()
            await page.get_by_text(stop_note, exact=True).wait_for()
            await page.get_by_text(manual_note, exact=True).wait_for()
            refreshed_records = json.loads(api_request(entries_url))
            persisted_manual = next((entry for entry in refreshed_records if entry["id"] == manual["id"]), None)
            if not persisted_manual or persisted_manual["durationMinutes"] != 37:
                raise RuntimeError("页面刷新后历史工时的时长没有保留")

            manual_card = page.locator(".task-time-entry").filter(has_text=manual_note)
            await manual_card.get_by_role("button", name="修改").click()
            edit_form = page.locator(".task-time-edit-form")
            await edit_form.get_by_label("修改记录日期").fill(history_date)
            await edit_form.get_by_label("修改记录时长（分钟）").fill("41")
            await edit_form.get_by_label("修改记录工作说明").fill(edited_note)
            stage = "编辑本人补录记录"
            async with page.expect_response(
                lambda response: response.url.endswith(f"/time-entries/{manual['id']}")
                and response.request.method == "PUT",
                timeout=60_000,
            ) as edit_response:
                await edit_form.get_by_role("button", name="保存修改", exact=True).click()
            response = await edit_response.value
            if response.status != 200:
                raise RuntimeError(f"编辑工时接口返回 HTTP {response.status}")
            await page.get_by_text(edited_note, exact=True).wait_for()
            edited = next(
                (entry for entry in json.loads(api_request(entries_url)) if entry["id"] == manual["id"]),
                None,
            )
            if not edited or edited["date"] != history_date or edited["durationMinutes"] != 41:
                raise RuntimeError(f"本人修改后的日期、时长或说明有误：{edited}")
            if edited["description"] != edited_note:
                raise RuntimeError(f"本人修改后的工作说明未保存：{edited}")

            edited_card = page.locator(".task-time-entry").filter(has_text=edited_note)
            stage = "删除本人补录记录"

            async def accept_delete_confirmation(dialog: Any) -> None:
                await dialog.accept()

            page.once("dialog", accept_delete_confirmation)
            async with page.expect_response(
                lambda response: response.url.split("?", 1)[0].endswith(
                    f"/time-entries/{manual['id']}"
                )
                and response.request.method == "DELETE",
                timeout=60_000,
            ) as delete_response:
                await edited_card.get_by_role("button", name="删除").click()
            response = await delete_response.value
            if response.status not in (200, 204):
                raise RuntimeError(f"删除工时接口返回 HTTP {response.status}")
            await page.get_by_text(edited_note, exact=True).wait_for(state="detached")
            remaining_records = json.loads(api_request(entries_url))
            if any(entry["id"] == manual["id"] for entry in remaining_records):
                raise RuntimeError("本人删除的工时记录仍存在于后端")

            stage = "验证跨空间工时隔离"
            await page.get_by_label("空间:").select_option("ws_harbor")
            await page.get_by_label("当前成员").locator("option[value='mem_tang']").wait_for(state="attached")
            await page.get_by_label("当前成员").select_option("mem_tang")
            await page.get_by_role("button", name="项目工时与周报").click()
            await page.get_by_text("所选周次和成员暂无工时记录。", exact=True).wait_for()
            await expect(page.get_by_text("核对试点上线清单", exact=True)).to_have_count(0, timeout=60_000)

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
                "项目筛选及 CSV 汇总、计时刷新恢复、停止、历史补录、本人编辑删除和跨空间访问限制。"
            )
            print(f"计时记录 {stopped['id']}：{stopped['durationMinutes']} 分钟，说明“{stop_note}”。")
            print(
                f"手工记录 {manual['id']}：{manual['date']}，37 分钟；"
                f"本人修改为 41 分钟后已删除，后端已确认记录不存在。"
            )
        except Exception as exc:
            raise RuntimeError(f"步骤“{stage}”失败：{exc}") from exc
        finally:
            await context.close()
            await browser.close()


def main() -> int:
    if not (ROOT / "node_modules" / "vite").is_dir():
        print("请先在仓库根目录运行 npm ci", file=sys.stderr)
        return 1

    workspace_tmp = Path(os.environ.get("TMPDIR") or tempfile.gettempdir()).resolve()
    workspace_tmp.mkdir(parents=True, exist_ok=True)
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
        python_paths = [str(ROOT)]
        if env.get("PYTHONPATH"):
            python_paths.append(env["PYTHONPATH"])
        env["PYTHONPATH"] = os.pathsep.join(python_paths)
        with api_log.open("wb") as log_handle:
            api_process = subprocess.Popen(
                [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(api_port)],
                cwd=ROOT / "backend",
                env=env,
                stdout=log_handle,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )
        wait_for_server(f"{api_base}/health", api_process, api_log)
        assert_seed_data(api_base)
        empty_project_id = create_project_filter_fixture(api_base)

        with web_log.open("wb") as log_handle:
            web_process = subprocess.Popen(
                ["npm", "run", "dev", "--", "--host", "127.0.0.1", "--port", str(web_port), "--strictPort"],
                cwd=ROOT,
                env=env,
                stdout=log_handle,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )
        frontend_url = f"http://127.0.0.1:{web_port}"
        wait_for_server(frontend_url, web_process, web_log)
        asyncio.run(run_browser_flow(frontend_url, api_base, run_dir, empty_project_id))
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
