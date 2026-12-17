"""在隔离服务和真实 Chromium 中验证会议议题编辑、排序与 Markdown 导出。"""

from __future__ import annotations

import asyncio
import json
import os
import signal
import socket
import subprocess
import sys
import tempfile
import time
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.error import URLError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
WORKSPACE_ID = "ws_nebula"
FIRST_OWNER_ID = "mem_zhou"
SECOND_OWNER_ID = "mem_xu"


def free_port() -> int:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return int(listener.getsockname()[1])


def wait_for_url(url: str, process: subprocess.Popen[bytes], log_path: Path) -> None:
    deadline = time.monotonic() + 60
    last_error: OSError | URLError | None = None
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"服务提前退出，日志：{log_path.read_text(errors='replace')}")
        try:
            with urlopen(url, timeout=5):
                return
        except (OSError, URLError) as exc:
            last_error = exc
            time.sleep(0.25)
    raise RuntimeError(
        f"服务未能启动，最后一次请求错误：{last_error!r}，日志：{log_path.read_text(errors='replace')}"
    )


def start_process(
    command: list[str], *, cwd: Path, env: dict[str, str], log_path: Path
) -> subprocess.Popen[bytes]:
    log_file = log_path.open("wb")
    return subprocess.Popen(
        command,
        cwd=cwd,
        env=env,
        stdout=log_file,
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )


def stop_process(process: subprocess.Popen[bytes] | None) -> None:
    if process is None or process.poll() is not None:
        return
    os.killpg(process.pid, signal.SIGTERM)
    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        os.killpg(process.pid, signal.SIGKILL)
        process.wait(timeout=5)


def api_request(url: str, method: str = "GET", payload: dict[str, Any] | None = None) -> Any:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
    headers = {"Content-Type": "application/json"} if body is not None else {}
    request = Request(url, data=body, headers=headers, method=method)
    with urlopen(request, timeout=20) as response:
        raw = response.read().decode("utf-8")
        return json.loads(raw) if response.headers.get_content_type() == "application/json" else raw


def start_backend(api_port: int, db_path: Path, log_path: Path) -> subprocess.Popen[bytes]:
    env = os.environ.copy()
    env["ORGFLOW_DB_PATH"] = str(db_path)
    python_paths = [str(ROOT)]
    if env.get("PYTHONPATH"):
        python_paths.append(env["PYTHONPATH"])
    env["PYTHONPATH"] = os.pathsep.join(python_paths)
    for key in ("ORGFLOW_LLM_BASE_URL", "ORGFLOW_LLM_API_KEY", "ORGFLOW_LLM_MODEL"):
        env.pop(key, None)
    return start_process(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(api_port)],
        cwd=ROOT / "backend",
        env=env,
        log_path=log_path,
    )


async def connect_frontend(page: Any) -> None:
    gateway = page.locator(".gateway-switch select")
    if await gateway.input_value() != "fastapi":
        await gateway.select_option("fastapi")
        await page.wait_for_function(
            "() => document.querySelector('.gateway-switch select')?.value === 'fastapi'"
        )
    await page.get_by_role("button", name="会议纪要行动项").click()


async def create_meeting(page: Any, *, title: str) -> None:
    await page.get_by_role("button", name="会议纪要行动项").click()
    await page.get_by_role("button", name="新建项目").click()
    await page.get_by_label("新项目名称").fill(title)
    await page.get_by_label("项目开始日").fill(date.today().isoformat())
    await page.get_by_role("button", name="创建项目").click()
    await page.get_by_label("新项目名称").wait_for(state="detached")
    await page.get_by_label("纪要标题", exact=True).wait_for()
    await page.get_by_label("纪要标题", exact=True).fill(title)
    await page.get_by_label("会议日期", exact=True).fill(date.today().isoformat())
    await page.get_by_label("会议纪要正文").fill("议题 smoke 使用的会议纪要。")
    await page.get_by_role("button", name="保存纪要").click()
    await page.get_by_role("status").filter(has_text="会议纪要已保存").wait_for()


async def add_agenda_item(page: Any, *, title: str, owner_id: str, minutes: int) -> None:
    await page.get_by_test_id("agenda-add").click()
    await page.get_by_test_id("agenda-item-title").fill(title)
    await page.get_by_test_id("agenda-owner").select_option(owner_id)
    await page.get_by_test_id("agenda-minutes").fill(str(minutes))
    await page.get_by_test_id("agenda-save").click()
    await page.get_by_test_id("agenda-save").wait_for(state="detached")


async def edit_agenda_item(
    page: Any, *, row_index: int, title: str, owner_id: str, minutes: int
) -> None:
    row = page.get_by_test_id("agenda-item").nth(row_index)
    await row.get_by_test_id("agenda-edit").click()
    await page.get_by_test_id("agenda-item-title").fill(title)
    await page.get_by_test_id("agenda-owner").select_option(owner_id)
    await page.get_by_test_id("agenda-minutes").fill(str(minutes))
    await page.get_by_test_id("agenda-save").click()
    await page.get_by_test_id("agenda-save").wait_for(state="detached")


async def download_agenda_markdown(page: Any, destination: Path) -> str:
    async with page.expect_download() as download_info:
        await page.get_by_test_id("agenda-export").click()
    download = await download_info.value
    await download.save_as(destination)
    return destination.read_text(encoding="utf-8")


def ordered_agenda_items(meeting: dict[str, Any]) -> list[dict[str, Any]]:
    items = meeting.get("agendaItems")
    if not isinstance(items, list):
        raise RuntimeError("会议详情没有返回 agendaItems 列表")
    return sorted(items, key=lambda item: item["position"])


async def run_browser_flow(frontend_url: str, api_base: str, title: str, download_dir: Path) -> str:
    try:
        from playwright.async_api import async_playwright
    except ImportError as exc:
        raise RuntimeError("请先安装 examples/meeting_finder/requirements.txt 中的浏览器验证依赖。") from exc

    async with async_playwright() as playwright:
        try:
            browser = await playwright.chromium.launch(headless=True, args=["--no-sandbox"])
        except Exception as exc:
            browser_path = os.environ.get(
                "PLAYWRIGHT_BROWSERS_PATH", str(Path.home() / ".cache" / "ms-playwright")
            )
            raise RuntimeError(f"找不到 Chromium，请检查浏览器缓存路径：{browser_path}") from exc

        try:
            page = await browser.new_page()
            page.set_default_timeout(15_000)
            page.set_default_navigation_timeout(60_000)
            page_errors: list[str] = []
            page.on("pageerror", lambda error: page_errors.append(str(error)))
            await page.goto(frontend_url, wait_until="domcontentloaded")
            await page.locator(".app-shell").wait_for()
            await connect_frontend(page)
            await create_meeting(page, title=title)
            await page.get_by_test_id("agenda-items").wait_for()
            await page.get_by_text("暂无议题", exact=True).wait_for()

            meetings = api_request(f"{api_base}/workspaces/{WORKSPACE_ID}/meetings")
            meeting = next((item for item in meetings if item["title"] == title), None)
            if meeting is None:
                raise RuntimeError(f"会议列表中找不到新建会议 {title!r}")
            meeting_id = meeting["id"]
            detail_url = f"{api_base}/workspaces/{WORKSPACE_ID}/meetings/{meeting_id}"
            items_url = f"{detail_url}/agenda-items"
            export_url = f"{detail_url}/export/agenda.md"

            if ordered_agenda_items(api_request(detail_url)):
                raise RuntimeError("新建会议的议题列表应为空")
            if api_request(items_url) != []:
                raise RuntimeError("新建会议的议题集合应为空")
            empty_markdown = api_request(export_url)
            if "## Agenda" not in empty_markdown or "暂无议题" not in empty_markdown:
                raise RuntimeError(f"空议题 Markdown 没有包含空状态：{empty_markdown!r}")
            downloaded_empty = await download_agenda_markdown(page, download_dir / "empty-agenda.md")
            if downloaded_empty != empty_markdown:
                raise RuntimeError("页面导出的空议题 Markdown 与导出 API 响应不一致")

            first_title = "发布准备与风险评审"
            second_title = "跨团队接口确认"
            edited_title = "最终版议题：发布风险评审"
            await add_agenda_item(page, title=first_title, owner_id=FIRST_OWNER_ID, minutes=30)
            await add_agenda_item(page, title=second_title, owner_id=SECOND_OWNER_ID, minutes=20)
            await edit_agenda_item(
                page,
                row_index=0,
                title=edited_title,
                owner_id=SECOND_OWNER_ID,
                minutes=50,
            )

            row_items = page.get_by_test_id("agenda-items").get_by_test_id("agenda-item")
            await row_items.nth(0).get_by_test_id("agenda-item-heading").get_by_text(edited_title, exact=True).wait_for()
            await row_items.nth(1).get_by_test_id("agenda-item-heading").get_by_text(second_title, exact=True).wait_for()
            await row_items.nth(0).get_by_test_id("agenda-down").click()

            await page.wait_for_function(
                """titles => {
                  const rows = [...document.querySelectorAll('[data-testid="agenda-items"] [data-testid="agenda-item"]')];
                  return rows.length === titles.length && rows.every((row, index) =>
                    row.querySelector('[data-testid="agenda-item-heading"]')?.textContent === titles[index]);
                }""",
                arg=[second_title, edited_title],
            )
            saved_items = api_request(items_url)
            if [item["title"] for item in sorted(saved_items, key=lambda item: item["position"])] != [
                second_title,
                edited_title,
            ]:
                raise RuntimeError("议题下移后后端顺序与页面顺序不一致")
            saved_meeting = api_request(detail_url)
            detail_items = ordered_agenda_items(saved_meeting)
            if [item["title"] for item in detail_items] != [second_title, edited_title]:
                raise RuntimeError("会议详情没有按议题 position 返回排序结果")
            edited_item = next(item for item in saved_items if item["title"] == edited_title)
            if edited_item["ownerId"] != SECOND_OWNER_ID or edited_item["estimatedMinutes"] != 50:
                raise RuntimeError("议题编辑后的负责人或预计时长没有保存")

            invitation_date = date.today() + timedelta(days=1)
            invitation_start = datetime(
                invitation_date.year,
                invitation_date.month,
                invitation_date.day,
                10,
                tzinfo=UTC,
            )
            api_request(
                detail_url,
                method="PUT",
                payload={
                    "title": title,
                    "meetingDate": invitation_date.isoformat(),
                    "notes": "议题 smoke 使用的会议纪要。",
                    "startUtc": invitation_start.isoformat(),
                    "endUtc": (invitation_start + timedelta(hours=1)).isoformat(),
                    "organizerTimeZone": "UTC",
                    "attendees": [{"id": FIRST_OWNER_ID, "timeZone": "Europe/London"}],
                    "location": "Meeting agenda smoke",
                    "description": "Invitation export regression check.",
                },
            )

            populated_markdown = api_request(export_url)
            for expected in ("## Agenda", second_title, edited_title, "50 min"):
                if expected not in populated_markdown:
                    raise RuntimeError(f"议题 Markdown 导出缺少 {expected!r}：{populated_markdown!r}")
            downloaded_markdown = await download_agenda_markdown(page, download_dir / "agenda.md")
            if downloaded_markdown != populated_markdown:
                raise RuntimeError("页面导出的 Markdown 与导出 API 响应不一致")

            invitation_url = f"{detail_url}/export.ics"
            invitation = api_request(invitation_url)
            invitation_again = api_request(invitation_url)
            invitation_lines = invitation.split("\r\n")
            invitation_uid = f"UID:{WORKSPACE_ID}.{meeting_id}@orgflow-studio"
            for expected in (
                "BEGIN:VCALENDAR",
                "METHOD:REQUEST",
                "STATUS:CONFIRMED",
                invitation_uid,
                f"DTSTART:{invitation_start:%Y%m%dT%H%M%SZ}",
                f"DTEND:{(invitation_start + timedelta(hours=1)):%Y%m%dT%H%M%SZ}",
                "SUMMARY:" + title,
                "LOCATION:Meeting agenda smoke",
            ):
                if expected not in invitation_lines:
                    raise RuntimeError(f"会议邀请 ICS 导出缺少 {expected!r}")
            if not invitation.endswith("END:VCALENDAR\r\n"):
                raise RuntimeError("会议邀请 ICS 导出没有以 CRLF 和 END:VCALENDAR 结束")
            if invitation_uid not in invitation_again.split("\r\n"):
                raise RuntimeError("重复导出的会议邀请 UID 不稳定")

            await page.reload(wait_until="domcontentloaded")
            await page.locator(".app-shell").wait_for()
            await connect_frontend(page)
            await page.locator(".meeting-list-item").filter(has_text=title).click()
            await page.get_by_test_id("agenda-items").wait_for()
            refreshed_rows = page.get_by_test_id("agenda-items").get_by_test_id("agenda-item")
            if await refreshed_rows.count() != 2:
                raise RuntimeError("刷新后页面没有保留两条议题")
            for index, expected_title in enumerate((second_title, edited_title)):
                row = refreshed_rows.nth(index)
                await row.get_by_test_id("agenda-item-heading").get_by_text(expected_title, exact=True).wait_for()
            if page_errors:
                raise RuntimeError(f"浏览器发生脚本错误：{page_errors[0]}")
            return meeting_id
        finally:
            await browser.close()


def main() -> int:
    api_port = free_port()
    frontend_port = free_port()
    api_base = f"http://127.0.0.1:{api_port}/api"
    frontend_url = f"http://127.0.0.1:{frontend_port}"
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    meeting_title = f"会议议题 smoke {stamp}"

    with tempfile.TemporaryDirectory(prefix="meeting-agenda-") as temp_dir:
        temp_path = Path(temp_dir)
        db_path = temp_path / "meeting-agenda.sqlite3"
        backend_log = temp_path / "backend.log"
        frontend_log = temp_path / "frontend.log"
        api_process: subprocess.Popen[bytes] | None = None
        frontend_process: subprocess.Popen[bytes] | None = None
        try:
            api_process = start_backend(api_port, db_path, backend_log)
            wait_for_url(f"{api_base}/health", api_process, backend_log)
            frontend_env = os.environ.copy()
            frontend_env["ORGFLOW_API_TARGET"] = f"http://127.0.0.1:{api_port}"
            frontend_process = start_process(
                ["npm", "run", "dev", "--", "--host", "127.0.0.1", "--port", str(frontend_port), "--strictPort"],
                cwd=ROOT,
                env=frontend_env,
                log_path=frontend_log,
            )
            wait_for_url(frontend_url, frontend_process, frontend_log)
            asyncio.run(run_browser_flow(frontend_url, api_base, meeting_title, temp_path))
            print("会议议题 smoke 通过：编辑、排序、刷新后页面展示及空/非空 Markdown 导出均已验证。")
            return 0
        except Exception as exc:  # noqa: BLE001 - include the service logs for any browser failure.
            details = ""
            for path in (backend_log, frontend_log):
                if path.exists():
                    content = path.read_text(errors="replace").strip()
                    if content:
                        details += f"\n{path.name}:\n{content[-4000:]}"
            print(f"会议议题 smoke 失败：{exc}{details}", file=sys.stderr)
            return 1
        finally:
            stop_process(frontend_process)
            stop_process(api_process)


if __name__ == "__main__":
    raise SystemExit(main())
