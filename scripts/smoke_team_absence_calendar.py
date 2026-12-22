"""通过现有 Chromium 验证员工申请、主管批准及团队日历筛选和详情。"""

from __future__ import annotations

import argparse
import asyncio
import os
import signal
import socket
import subprocess
import sys
import tempfile
import time
from contextlib import AsyncExitStack
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any
from urllib.error import URLError
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
WORKSPACE_ID = "ws_nebula"
EMPLOYEE_ID = "mem_xu"
MANAGER_ID = "mem_zhou"
TEAM_ID = "dept_nb_rd"
LEAVE_PATH = f"/api/workspaces/{WORKSPACE_ID}/leave-requests"


def free_port() -> int:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return int(listener.getsockname()[1])


def wait_for_server(url: str, process: subprocess.Popen[bytes], log_path: Path) -> None:
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        if process.poll() is not None:
            break
        try:
            with urlopen(url, timeout=1):
                return
        except (OSError, URLError):
            time.sleep(0.2)
    raise RuntimeError(f"服务启动失败：{url}\n{log_path.read_text(errors='replace')}")


def stop(process: subprocess.Popen[bytes]) -> None:
    try:
        os.killpg(process.pid, signal.SIGTERM)
    except ProcessLookupError:
        pass
    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        process.wait(timeout=5)


def next_month_day(day: int) -> str:
    today = datetime.now(UTC).date()
    year = today.year + (today.month == 12)
    month = 1 if today.month == 12 else today.month + 1
    return date(year, month, day).isoformat()


async def select_member(page: Any, member_id: str) -> None:
    expected_responses = [
        lambda response: response.url.endswith(f"{LEAVE_PATH}?employeeId={member_id}")
        and response.request.method == "GET"
        and response.status == 200
    ]
    if member_id == MANAGER_ID:
        expected_responses.append(
            lambda response: response.url.endswith(
                f"{LEAVE_PATH}/pending?managerId={member_id}"
            )
            and response.request.method == "GET"
            and response.status == 200
        )

    async with AsyncExitStack() as expectations:
        for expected_response in expected_responses:
            await expectations.enter_async_context(page.expect_response(expected_response))
        await page.get_by_label("当前成员").select_option(member_id)


async def create_request(page: Any, request_date: str, note: str) -> dict[str, Any]:
    from playwright.async_api import expect

    await page.get_by_role("button", name="New request", exact=True).click()
    await page.get_by_label("Start date", exact=True).fill(request_date)
    await page.get_by_label("End date", exact=True).fill(request_date)
    await page.get_by_label("Leave duration").select_option("full")
    await page.get_by_label("Note", exact=True).fill(note)
    async with page.expect_response(
        lambda response: response.url.endswith(LEAVE_PATH)
        and response.request.method == "POST"
    ) as submitted:
        await page.get_by_role("button", name="提交申请", exact=True).click()
    response = await submitted.value
    if response.status != 201:
        raise RuntimeError(f"申请创建失败：HTTP {response.status}，{await response.text()}")
    request = await response.json()
    expected = {
        "workspaceId": WORKSPACE_ID,
        "employeeId": EMPLOYEE_ID,
        "departmentId": TEAM_ID,
        "startDate": request_date,
        "endDate": request_date,
        "status": "pending",
        "note": note,
    }
    if not request.get("id") or any(request.get(key) != value for key, value in expected.items()):
        raise RuntimeError(f"新建申请内容不正确：{request}")
    row = page.locator(".leave-request-row").filter(has_text=note)
    await expect(row.get_by_text("待审批", exact=True)).to_be_visible()
    print(f"员工通过 UI 提交申请：{request['id']}，{request_date}，待审批。")
    return request


async def verify_record(page: Any, request: dict[str, Any], status: str, decision_note: str = "") -> None:
    from playwright.async_api import expect

    event = page.get_by_role(
        "button",
        name=f"打开休假记录：许星河，{status}，{request['startDate']} 至 {request['endDate']}",
        exact=True,
    )
    await expect(event).to_have_count(1)
    await event.click()
    dialog = page.get_by_role("dialog", name="许星河", exact=True)
    await expect(dialog).to_be_visible()
    for text in (request["id"], "平台研发中心", status, "全天"):
        await expect(dialog.get_by_text(text, exact=True)).to_be_visible()
    if status == "已批准":
        await expect(dialog.get_by_text(request["note"], exact=True)).to_have_count(0)
    else:
        await expect(dialog.get_by_text(request["note"], exact=True)).to_be_visible()
        await expect(dialog.locator("dt").filter(has_text="审批说明")).to_have_count(0)
    request_date = date.fromisoformat(request["startDate"])
    formatted_date = f"{request_date.month}月{request_date.day}日"
    await expect(dialog).to_contain_text(formatted_date)
    if decision_note:
        if status == "已批准":
            await expect(dialog.get_by_text(decision_note, exact=True)).to_have_count(0)
        else:
            await expect(dialog.get_by_text(decision_note, exact=True)).to_be_visible()
    await dialog.get_by_role("button", name="关闭休假记录", exact=True).click()
    await expect(dialog).to_have_count(0)
    print(f"打开日历记录并核对编号、团队、日期、状态及备注脱敏：{request['id']}，{status}。")


async def run_browser_flow(frontend_url: str, run_dir: Path, browser_executable: Path | None) -> None:
    try:
        from playwright.async_api import Error as PlaywrightError
        from playwright.async_api import async_playwright, expect
    except ImportError as exc:
        raise RuntimeError("请在 Python 虚拟环境安装 examples/team_time_off/requirements.txt。") from exc

    browser_cache = Path(os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(Path.home() / ".cache/ms-playwright"))).expanduser()
    console_errors: list[str] = []
    page_errors: list[str] = []
    http_errors: list[str] = []
    expect.set_options(timeout=30_000)

    async with async_playwright() as playwright:
        executable = browser_executable or Path(playwright.chromium.executable_path)
        if not executable.is_file() and browser_executable is None:
            candidates = sorted(browser_cache.glob("chromium-*/chrome-linux*/chrome"), reverse=True)
            candidates += sorted(browser_cache.glob("chromium_headless_shell-*/chrome-headless-shell-linux*/chrome-headless-shell"), reverse=True)
            if candidates:
                executable = candidates[0]
        if not executable.is_file():
            raise RuntimeError(f"找不到已安装的 Chromium；请复用 {browser_cache}，或通过 --browser-executable 指定现有浏览器。")
        print(f"复用现有 Chromium：{executable}")
        browser = await playwright.chromium.launch(executable_path=str(executable), headless=True, args=["--no-sandbox"])
        context = None
        page = None
        try:
            context = await browser.new_context(timezone_id="UTC", viewport={"width": 1440, "height": 1100})
            context.on("response", lambda response: http_errors.append(f"HTTP {response.status}: {response.url}") if response.status >= 500 else None)
            page = await context.new_page()
            page.on("pageerror", lambda error: page_errors.append(str(error)))
            page.on("console", lambda message: console_errors.append(f"{message.text} ({message.location.get('url', '')})") if message.type == "error" else None)
            page.set_default_timeout(30_000)
            await page.goto(frontend_url, wait_until="domcontentloaded")
            await expect(page.locator(".app-shell")).to_be_visible()
            async with page.expect_response(
                lambda response: LEAVE_PATH in response.url
                and response.request.method == "GET"
                and response.status == 200
            ):
                await page.locator(".gateway-switch select").select_option("fastapi")
            await select_member(page, EMPLOYEE_ID)
            await page.get_by_role("button", name="休假与团队日历", exact=True).click()
            approved = await create_request(page, next_month_day(10), f"Smoke approved absence {run_dir.name}")
            pending = await create_request(page, next_month_day(12), f"Smoke pending absence {run_dir.name}")

            await select_member(page, MANAGER_ID)
            await page.get_by_role("button", name="Manager inbox", exact=True).click()
            inbox_card = page.locator(".leave-inbox-card").filter(has_text=approved["note"])
            decision_note = "Coverage confirmed by the team absence calendar smoke."
            await inbox_card.get_by_label("Decision note").fill(decision_note)
            async with page.expect_response(
                lambda response: response.url.endswith(f"{LEAVE_PATH}/{approved['id']}/decision")
                and response.request.method == "POST"
            ) as decided:
                await inbox_card.get_by_role("button", name="批准", exact=True).click()
            response = await decided.value
            if response.status != 200:
                raise RuntimeError(f"批准申请失败：HTTP {response.status}，{await response.text()}")
            result = await response.json()
            if result.get("status") != "approved" or result.get("decisionNote") != decision_note:
                raise RuntimeError(f"审批结果不正确：{result}")
            await expect(inbox_card).to_have_count(0)
            await expect(page.locator(".leave-inbox-card").filter(has_text=pending["note"])).to_be_visible()
            print(f"主管通过 UI 批准：{approved['id']}；{pending['id']} 仍待审批。")

            await page.get_by_role("button", name="Team calendar", exact=True).click()
            await page.get_by_role("button", name="下个月", exact=True).click()
            calendar = page.get_by_role("grid", name="团队日历", exact=True)
            events = calendar.locator(".leave-calendar-event")
            await expect(events).to_have_count(2)
            await expect(events.filter(has_text="已批准")).to_have_count(1)
            await expect(calendar.locator(".leave-calendar-event-pending")).to_have_count(1)
            await page.get_by_label("Filter team calendar").select_option("dept_nb_fin")
            await expect(events).to_have_count(0)
            await page.get_by_label("Filter team calendar").select_option(TEAM_ID)
            await expect(events).to_have_count(2)
            print("团队与状态区分通过：其他团队无事件，平台研发中心各显示 1 条已批准和待审批。")

            start_filter = page.get_by_label("日历开始日期", exact=True)
            end_filter = page.get_by_label("日历结束日期", exact=True)
            await start_filter.fill(approved["startDate"])
            await end_filter.fill(approved["endDate"])
            await expect(events).to_have_count(1)
            await expect(events.filter(has_text="已批准")).to_have_count(1)
            await expect(calendar.locator(".leave-calendar-event-pending")).to_have_count(0)
            await verify_record(page, approved, "已批准", decision_note)
            await end_filter.fill(pending["endDate"])
            await start_filter.fill(pending["startDate"])
            await expect(events).to_have_count(1)
            await expect(events.filter(has_text="已批准")).to_have_count(0)
            await expect(calendar.locator(".leave-calendar-event-pending")).to_have_count(1)
            await verify_record(page, pending, "待审批")
            await page.get_by_role("button", name="清除日期范围", exact=True).click()
            await expect(start_filter).to_have_value("")
            await expect(end_filter).to_have_value("")
            await expect(events).to_have_count(2)
            await page.get_by_label("Filter team calendar").select_option("all")
            await expect(events).to_have_count(2)
            await page.wait_for_load_state("networkidle")
            print("日期筛选及清除通过：10 日只显示已批准，12 日只显示待审批，清除后恢复两条。")
            errors = console_errors + page_errors + http_errors
            if errors:
                raise RuntimeError("浏览器出现错误：\n" + "\n".join(errors))
        except Exception as exc:
            diagnostics = [str(exc)]
            if page is not None:
                diagnostics.append(f"页面 URL：{page.url}")
                try:
                    diagnostics.append(f"页面内容：{(await page.locator('body').inner_text(timeout=5_000))[:6_000]}")
                except PlaywrightError as diagnostic_error:
                    diagnostics.append(f"无法读取页面内容：{diagnostic_error}")
            diagnostics.append(f"console.error={len(console_errors)}，pageerror={len(page_errors)}，HTTP 5xx={len(http_errors)}")
            diagnostics.extend(console_errors + page_errors + http_errors)
            raise RuntimeError("\n".join(diagnostics)) from exc
        finally:
            try:
                if context is not None:
                    await context.close()
            finally:
                await browser.close()
    print("console.error=0，pageerror=0，HTTP 5xx=0。")


def main() -> int:
    parser = argparse.ArgumentParser(description="启动真实应用并验证员工申请、主管批准、团队日历筛选和记录详情；不安装浏览器。")
    parser.add_argument("--browser-executable", type=Path, help="复用现有 Chromium；默认自动查找 Playwright 缓存")
    args = parser.parse_args()
    if not (ROOT / "node_modules/vite").is_dir():
        print("请先运行 npm ci，再执行团队缺席日历 smoke。", file=sys.stderr)
        return 1

    tmp_root = Path(os.environ.get("TMPDIR", tempfile.gettempdir())).resolve()
    tmp_root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="team-absence-calendar-", dir=tmp_root) as temporary_dir:
        run_dir = Path(temporary_dir)
        processes: list[subprocess.Popen[bytes]] = []
        try:
            api_port = free_port()
            web_port = free_port()
            while web_port == api_port:
                web_port = free_port()
            env = {**os.environ, "TMPDIR": str(run_dir), "PYTHONDONTWRITEBYTECODE": "1", "NODE_COMPILE_CACHE": str(run_dir / "node-cache")}
            env["PYTHONPATH"] = os.pathsep.join(filter(None, [str(ROOT), env.get("PYTHONPATH")]))
            env["ORGFLOW_DB_PATH"] = str(run_dir / "orgflow.sqlite3")
            env["ORGFLOW_API_TARGET"] = f"http://127.0.0.1:{api_port}"
            commands = [
                ([sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(api_port)], ROOT / "backend", f"http://127.0.0.1:{api_port}/api/health", "backend.log"),
                (["npm", "run", "dev", "--", "--host", "127.0.0.1", "--port", str(web_port), "--strictPort"], ROOT, f"http://127.0.0.1:{web_port}", "vite.log"),
            ]
            for command, cwd, url, log_name in commands:
                log_path = run_dir / log_name
                with log_path.open("wb") as log_handle:
                    process = subprocess.Popen(command, cwd=cwd, env=env, stdout=log_handle, stderr=subprocess.STDOUT, start_new_session=True)
                processes.append(process)
                wait_for_server(url, process, log_path)
            asyncio.run(run_browser_flow(f"http://127.0.0.1:{web_port}", run_dir, args.browser_executable))
        except (OSError, RuntimeError, subprocess.SubprocessError, TimeoutError) as exc:
            print(f"团队缺席日历 smoke 失败：{exc}", file=sys.stderr)
            for log_name in ("backend.log", "vite.log"):
                log_path = run_dir / log_name
                if log_path.is_file():
                    print(f"{log_name}：\n{log_path.read_text(errors='replace')[-6_000:]}", file=sys.stderr)
            return 1
        finally:
            for process in reversed(processes):
                stop(process)
    print("团队缺席日历 smoke 通过；浏览器、临时数据库、日志和服务已清理。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
