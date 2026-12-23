"""通过真实 FastAPI 与浏览器验证经理待审批收件箱筛选和审批。"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any
from urllib.error import URLError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
WORKSPACE_ID = "ws_nebula"
EMPLOYEE_ID = "mem_chen"
OTHER_EMPLOYEE_ID = "mem_su"
MANAGER_ID = "mem_lin"
TEAM_ID = "dept_nb_sc"
OTHER_TEAM_ID = "dept_nb_fin"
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


def create_request(
    api_url: str,
    request_date: str,
    note: str,
    employee_id: str,
    department_id: str,
) -> dict[str, Any]:
    payload = json.dumps(
        {
            "employeeId": employee_id,
            "startDate": request_date,
            "endDate": request_date,
            "dayPart": "full",
            "note": note,
        }
    ).encode()
    request = Request(
        f"{api_url}{LEAVE_PATH}",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urlopen(request, timeout=10) as response:
        if response.status != 201:
            raise RuntimeError(f"创建待审批申请失败：HTTP {response.status}")
        created = json.load(response)
    expected = {
        "workspaceId": WORKSPACE_ID,
        "employeeId": employee_id,
        "departmentId": department_id,
        "startDate": request_date,
        "endDate": request_date,
        "status": "pending",
        "note": note,
    }
    if not created.get("id") or any(created.get(key) != value for key, value in expected.items()):
        raise RuntimeError(f"新建待审批申请内容不正确：{created}")
    print(f"通过真实 API 创建待审批申请：{created['id']}，{request_date}。")
    return created


async def select_member(page: Any, member_id: str) -> None:
    member_select = page.get_by_label("当前成员")
    if await member_select.input_value() == member_id:
        return
    async with page.expect_response(
        lambda response: f"{LEAVE_PATH}/pending?managerId={member_id}" in response.url
        and response.request.method == "GET"
        and response.status == 200
    ):
        await member_select.select_option(member_id)


async def run_browser_flow(
    frontend_url: str,
    requests: list[dict[str, Any]],
    run_dir: Path,
    browser_executable: Path | None,
) -> None:
    try:
        from playwright.async_api import Error as PlaywrightError
        from playwright.async_api import async_playwright, expect
    except ImportError as exc:
        raise RuntimeError("请在 Python 虚拟环境安装 examples/team_time_off/requirements.txt。") from exc

    browser_cache = Path(
        os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(Path.home() / ".cache/ms-playwright"))
    ).expanduser()
    console_errors: list[str] = []
    page_errors: list[str] = []
    http_errors: list[str] = []
    expect.set_options(timeout=30_000)

    async with async_playwright() as playwright:
        executable = browser_executable or Path(playwright.chromium.executable_path)
        if not executable.is_file() and browser_executable is None:
            candidates = sorted(browser_cache.glob("chromium-*/chrome-linux*/chrome"), reverse=True)
            candidates += sorted(
                browser_cache.glob("chromium_headless_shell-*/chrome-headless-shell-linux*/chrome-headless-shell"),
                reverse=True,
            )
            if candidates:
                executable = candidates[0]
        if not executable.is_file():
            raise RuntimeError(
                f"找不到已安装的 Chromium；请复用 {browser_cache}，或通过 --browser-executable 指定现有浏览器。"
            )
        print(f"复用现有 Chromium：{executable}")
        # Playwright creates Chromium's profile and singleton socket beneath the
        # process temporary directory.  The workspace path used by CI can be
        # long enough for Chromium's Unix socket limit, so keep this directory
        # under /tmp even when the smoke artifacts use a workspace-local path.
        browser_temp_dir = Path(tempfile.mkdtemp(prefix="orgflow-browser-", dir="/tmp"))
        previous_tmpdir = os.environ.get("TMPDIR")
        previous_tempfile_dir = tempfile.tempdir
        browser = None
        context = None
        page = None
        try:
            os.environ["TMPDIR"] = str(browser_temp_dir)
            tempfile.tempdir = str(browser_temp_dir)
            browser = await playwright.chromium.launch(
                executable_path=str(executable),
                headless=True,
                args=["--no-sandbox"],
                env={**os.environ, "TMPDIR": str(browser_temp_dir)},
            )
            context = await browser.new_context(timezone_id="UTC", viewport={"width": 1440, "height": 1100})
            context.on(
                "response",
                lambda response: http_errors.append(f"HTTP {response.status}: {response.url}")
                if response.status >= 500
                else None,
            )
            page = await context.new_page()
            page.on("pageerror", lambda error: page_errors.append(str(error)))
            page.on(
                "console",
                lambda message: console_errors.append(f"{message.text} ({message.location.get('url', '')})")
                if message.type == "error"
                else None,
            )
            page.set_default_timeout(30_000)
            await page.goto(frontend_url, wait_until="domcontentloaded")
            await expect(page.locator(".app-shell")).to_be_visible()
            async with page.expect_response(
                lambda response: LEAVE_PATH in response.url
                and response.request.method == "GET"
                and response.status == 200
            ):
                await page.locator(".gateway-switch select").select_option("fastapi")
            actor_select = page.get_by_label("当前成员")
            if await actor_select.input_value() == MANAGER_ID:
                await select_member(page, "mem_chen")
            await select_member(page, MANAGER_ID)
            await page.get_by_role("button", name="休假与团队日历").click()
            await page.get_by_role("button", name="Manager inbox", exact=True).click()

            cards = page.locator(".leave-inbox-card")
            await expect(cards).to_have_count(2)
            for request in requests:
                await expect(cards.filter(has_text=request["note"])).to_have_count(1)
            print("经理收件箱加载两条真实待审批申请。")

            employee_filter = page.get_by_label("Filter inbox employee")
            await employee_filter.select_option(OTHER_EMPLOYEE_ID)
            await expect(cards).to_have_count(1)
            await expect(cards.filter(has_text=requests[1]["note"])).to_have_count(1)
            await employee_filter.select_option(EMPLOYEE_ID)
            await expect(cards).to_have_count(1)
            await expect(cards.filter(has_text=requests[0]["note"])).to_have_count(1)
            print("员工筛选通过：陈予安和苏瑾言各匹配一条申请。")

            await employee_filter.select_option("all")
            team_filter = page.get_by_label("Filter inbox team")
            await team_filter.select_option(OTHER_TEAM_ID)
            await expect(cards).to_have_count(1)
            await expect(cards.filter(has_text=requests[1]["note"])).to_have_count(1)
            await team_filter.select_option(TEAM_ID)
            await expect(cards).to_have_count(1)
            await expect(cards.filter(has_text=requests[0]["note"])).to_have_count(1)
            print("团队筛选通过：供应链与财经风控团队各匹配一条申请。")

            await team_filter.select_option("all")
            start_filter = page.get_by_label("收件箱开始日期", exact=True)
            end_filter = page.get_by_label("收件箱结束日期", exact=True)
            await start_filter.fill(requests[0]["startDate"])
            await end_filter.fill(requests[0]["endDate"])
            await expect(cards).to_have_count(1)
            await expect(cards.filter(has_text=requests[0]["note"])).to_have_count(1)
            await start_filter.fill(requests[1]["startDate"])
            await end_filter.fill(requests[1]["endDate"])
            await expect(cards).to_have_count(1)
            await expect(cards.filter(has_text=requests[1]["note"])).to_have_count(1)
            clear_button = page.get_by_role("button", name="清除收件箱筛选", exact=True)
            await clear_button.click()
            await expect(start_filter).to_have_value("")
            await expect(end_filter).to_have_value("")
            await expect(employee_filter).to_have_value("all")
            await expect(team_filter).to_have_value("all")
            await expect(cards).to_have_count(2)
            print("日期筛选及清除通过：各日期仅显示对应申请，清除后恢复两条。")

            approved = requests[0]
            decision_note = "Coverage confirmed by the manager pending-leave smoke."
            card = cards.filter(has_text=approved["note"])
            await card.get_by_label("Decision note").fill(decision_note)
            async with page.expect_response(
                lambda response: response.url.endswith(f"{LEAVE_PATH}/{approved['id']}/decision")
                and response.request.method == "POST"
                and response.status == 200
            ) as decided:
                await card.get_by_role("button", name="批准", exact=True).click()
            result = await (await decided.value).json()
            if result.get("status") != "approved" or result.get("decisionNote") != decision_note:
                raise RuntimeError(f"审批结果不正确：{result}")
            await expect(page.get_by_role("status")).to_have_text("申请已批准。")
            await expect(cards.filter(has_text=approved["note"])).to_have_count(0)
            await expect(cards.filter(has_text=requests[1]["note"])).to_have_count(1)
            print(f"经理已批准 {approved['id']}；另一条申请仍待审批。")

            await page.wait_for_load_state("networkidle")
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
            diagnostics.append(
                f"console.error={len(console_errors)}，pageerror={len(page_errors)}，HTTP 5xx={len(http_errors)}"
            )
            diagnostics.extend(console_errors + page_errors + http_errors)
            raise RuntimeError("\n".join(diagnostics)) from exc
        finally:
            try:
                if context is not None:
                    await context.close()
            finally:
                try:
                    if browser is not None:
                        await browser.close()
                finally:
                    shutil.rmtree(browser_temp_dir, ignore_errors=True)
                    if previous_tmpdir is None:
                        os.environ.pop("TMPDIR", None)
                    else:
                        os.environ["TMPDIR"] = previous_tmpdir
                    tempfile.tempdir = previous_tempfile_dir
    print("console.error=0，pageerror=0，HTTP 5xx=0。")


def main() -> int:
    parser = argparse.ArgumentParser(description="启动真实应用并验证经理待审批收件箱筛选和审批；不安装浏览器。")
    parser.add_argument("--browser-executable", type=Path, help="复用现有 Chromium；默认自动查找 Playwright 缓存")
    args = parser.parse_args()
    os.chdir(ROOT)
    if not (ROOT / "node_modules/vite").is_dir():
        print("请先运行 npm ci，再执行待审批收件箱 smoke。", file=sys.stderr)
        return 1

    tmp_root = Path(os.environ.get("TMPDIR", ROOT / ".tmp/runtime")).resolve()
    tmp_root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="orgflow-pending-leave-", dir=tmp_root) as temporary_dir:
        run_dir = Path(temporary_dir)
        processes: list[subprocess.Popen[bytes]] = []
        try:
            api_port = free_port()
            web_port = free_port()
            while web_port == api_port:
                web_port = free_port()
            api_url = f"http://127.0.0.1:{api_port}"
            env = {
                **os.environ,
                "TMPDIR": str(run_dir),
                "PYTHONDONTWRITEBYTECODE": "1",
            }
            env["PYTHONPATH"] = os.pathsep.join(filter(None, [str(ROOT), env.get("PYTHONPATH")]))
            env["ORGFLOW_DB_PATH"] = str(run_dir / "orgflow.sqlite3")
            env["ORGFLOW_API_TARGET"] = api_url
            commands = [
                (
                    [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(api_port)],
                    ROOT / "backend",
                    f"{api_url}/api/health",
                    "backend.log",
                ),
                (
                    ["npm", "run", "dev", "--", "--host", "127.0.0.1", "--port", str(web_port), "--strictPort"],
                    ROOT,
                    f"http://127.0.0.1:{web_port}",
                    "vite.log",
                ),
            ]
            for command, cwd, url, log_name in commands:
                log_path = run_dir / log_name
                with log_path.open("wb") as log_handle:
                    process = subprocess.Popen(
                        command,
                        cwd=cwd,
                        env=env,
                        stdout=log_handle,
                        stderr=subprocess.STDOUT,
                        start_new_session=True,
                    )
                processes.append(process)
                wait_for_server(url, process, log_path)
            requests = [
                create_request(
                    api_url,
                    next_month_day(10),
                    f"Smoke pending leave A {run_dir.name}",
                    EMPLOYEE_ID,
                    TEAM_ID,
                ),
                create_request(
                    api_url,
                    next_month_day(12),
                    f"Smoke pending leave B {run_dir.name}",
                    OTHER_EMPLOYEE_ID,
                    OTHER_TEAM_ID,
                ),
            ]
            asyncio.run(
                run_browser_flow(f"http://127.0.0.1:{web_port}", requests, run_dir, args.browser_executable)
            )
        except (OSError, RuntimeError, subprocess.SubprocessError, TimeoutError) as exc:
            print(f"待审批收件箱 smoke 失败：{exc}", file=sys.stderr)
            for log_name in ("backend.log", "vite.log"):
                log_path = run_dir / log_name
                if log_path.is_file():
                    print(f"{log_name}：\n{log_path.read_text(errors='replace')[-6_000:]}", file=sys.stderr)
            return 1
        finally:
            for process in reversed(processes):
                stop(process)
    print("待审批收件箱 smoke 通过；浏览器、临时数据库、日志和服务已清理。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
