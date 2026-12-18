"""在隔离服务和真实 Chromium 中验证会议会后摘要预览与复制。"""

from __future__ import annotations

import asyncio
import json
import os
import re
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
OWNER_ID = "mem_xu"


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


async def create_meeting(page: Any, *, title: str, notes: str) -> None:
    await page.get_by_role("button", name="会议纪要行动项").click()
    await page.get_by_role("button", name="新建项目").click()
    await page.get_by_label("新项目名称").fill(title)
    await page.get_by_label("项目开始日").fill(date.today().isoformat())
    await page.get_by_role("button", name="创建项目").click()
    await page.get_by_label("新项目名称").wait_for(state="detached")
    await page.get_by_label("纪要标题", exact=True).wait_for()
    await page.get_by_label("纪要标题", exact=True).fill(title)
    await page.get_by_label("会议日期", exact=True).fill(date.today().isoformat())
    if notes:
        await page.get_by_label("会议纪要正文").fill(notes)
        await page.get_by_role("button", name="保存纪要").click()
        await page.get_by_role("status").filter(has_text="会议纪要已保存").wait_for()


def find_meeting(api_base: str, title: str) -> dict[str, Any]:
    meetings = api_request(f"{api_base}/workspaces/{WORKSPACE_ID}/meetings")
    meeting = next((item for item in meetings if item["title"] == title), None)
    if meeting is None:
        raise RuntimeError(f"会议列表中找不到新建会议 {title!r}")
    return meeting


def meeting_and_action_snapshot(api_base: str, meeting_id: str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    meeting = api_request(f"{api_base}/workspaces/{WORKSPACE_ID}/meetings/{meeting_id}")
    actions = sorted(meeting.get("actions", []), key=lambda action: action["id"])
    return meeting, actions


async def preview_textbox(page: Any) -> Any:
    preview = page.get_by_role("textbox", name="分享摘要预览")
    if not await preview.is_visible():
        await page.get_by_role("button", name=re.compile("(?:预览.*摘要|摘要.*预览)")).click()
    await preview.wait_for()
    return preview


async def copy_and_verify(page: Any, preview: Any) -> None:
    expected = await preview.input_value()
    await page.get_by_role("button", name=re.compile("复制.*摘要")).click()
    copied = await page.evaluate("navigator.clipboard.readText()")
    if copied != expected:
        raise RuntimeError("剪贴板内容与摘要预览不一致")


async def verify_manual_copy_fallback(page: Any, preview: Any, artifact_dir: Path) -> None:
    expected = await preview.input_value()
    await page.evaluate(
        """() => Object.defineProperty(navigator, 'clipboard', {
            configurable: true,
            value: undefined,
        })"""
    )
    if await page.evaluate("navigator.clipboard !== undefined"):
        raise RuntimeError("未能模拟浏览器不提供剪贴板 API")

    await page.get_by_role("button", name=re.compile("复制.*摘要")).click()
    await page.get_by_text(
        "当前浏览器无法直接复制，请手动选择下方摘要并复制。", exact=True
    ).wait_for()
    if not await preview.is_visible() or not await preview.evaluate("element => element.readOnly"):
        raise RuntimeError("剪贴板不可用时摘要预览未保留为可手动复制的只读文本框")
    await preview.evaluate("element => element.select()")
    selected = await preview.evaluate(
        "element => element.value.slice(element.selectionStart, element.selectionEnd)"
    )
    if selected != expected:
        raise RuntimeError("剪贴板不可用时无法选中完整的摘要预览文本")
    await page.screenshot(
        path=str(artifact_dir / "meeting-share-summary-manual-copy.png"),
        full_page=True,
    )


async def run_browser_flow(
    frontend_url: str,
    api_base: str,
    populated_title: str,
    empty_title: str,
    artifact_dir: Path,
) -> None:
    try:
        from playwright.async_api import async_playwright
    except ImportError as exc:
        raise RuntimeError("请先安装 examples/team_time_off/requirements.txt 中的浏览器验证依赖。") from exc

    async with async_playwright() as playwright:
        try:
            browser = await playwright.chromium.launch(headless=True, args=["--no-sandbox"])
        except Exception as exc:
            browser_path = os.environ.get(
                "PLAYWRIGHT_BROWSERS_PATH", str(Path.home() / ".cache" / "ms-playwright")
            )
            raise RuntimeError(f"找不到 Chromium，请检查浏览器缓存路径：{browser_path}") from exc

        try:
            context = await browser.new_context()
            await context.grant_permissions(
                ["clipboard-read", "clipboard-write"], origin=frontend_url
            )
            page = await context.new_page()
            page.set_default_timeout(15_000)
            page.set_default_navigation_timeout(60_000)
            page_errors: list[str] = []
            console_errors: list[str] = []
            server_errors: list[str] = []
            page.on("pageerror", lambda error: page_errors.append(str(error)))
            page.on(
                "console",
                lambda message: console_errors.append(message.text)
                if message.type == "error"
                else None,
            )
            page.on(
                "response",
                lambda response: server_errors.append(
                    f"{response.status} {response.request.method} {response.url}"
                )
                if response.status >= 500
                else None,
            )
            await page.goto(frontend_url, wait_until="domcontentloaded")
            await page.locator(".app-shell").wait_for()
            await connect_frontend(page)

            notes = "会后摘要 smoke 验证纪要：确认客户反馈，并跟进下周交付安排。"
            await create_meeting(page, title=populated_title, notes=notes)
            await create_meeting(page, title=empty_title, notes="")

            populated_meeting = find_meeting(api_base, populated_title)
            empty_meeting = find_meeting(api_base, empty_title)
            due_date = (date.today() + timedelta(days=3)).isoformat()
            expected_action = api_request(
                f"{api_base}/workspaces/{WORKSPACE_ID}/meetings/{populated_meeting['id']}/actions",
                method="POST",
                payload={
                    "actorId": "mem_lin",
                    "title": "整理客户反馈清单",
                    "assigneeId": OWNER_ID,
                    "dueDate": due_date,
                    "sourcePassage": "确认客户反馈",
                },
            )
            if expected_action["meetingId"] != populated_meeting["id"]:
                raise RuntimeError("已保存行动项未关联到非空会议")
            if expected_action["assigneeName"] == "":
                raise RuntimeError("已保存行动项没有负责人名称")

            before_populated = meeting_and_action_snapshot(api_base, populated_meeting["id"])
            before_empty = meeting_and_action_snapshot(api_base, empty_meeting["id"])
            await page.reload(wait_until="domcontentloaded")
            await page.locator(".app-shell").wait_for()
            await connect_frontend(page)

            await page.locator(".meeting-list-item").filter(
                has=page.get_by_text(populated_title, exact=True)
            ).click()
            preview = await preview_textbox(page)
            preview_value = await preview.input_value()
            for expected in (
                populated_title,
                date.today().isoformat(),
                notes,
                expected_action["title"],
                expected_action["assigneeName"],
                due_date,
            ):
                if expected not in preview_value:
                    raise RuntimeError(f"会后摘要预览缺少 {expected!r}：{preview_value!r}")
            if not await preview.evaluate("element => element.readOnly"):
                raise RuntimeError("会后摘要预览文本框不是只读的")
            await page.screenshot(
                path=str(artifact_dir / "meeting-share-summary-populated.png"),
                full_page=True,
            )
            await copy_and_verify(page, preview)
            if meeting_and_action_snapshot(api_base, populated_meeting["id"]) != before_populated:
                raise RuntimeError("预览或复制会后摘要修改了会议或行动项数据")

            await page.locator(".meeting-list-item").filter(
                has=page.get_by_text(empty_title, exact=True)
            ).click()
            empty_preview = await preview_textbox(page)
            empty_value = await empty_preview.input_value()
            if not empty_value.strip() or not re.search(r"(暂无|尚无|没有).*(纪要|内容|行动项)", empty_value):
                raise RuntimeError(f"空会议摘要缺少明确的中文空状态提示：{empty_value!r}")
            await page.screenshot(
                path=str(artifact_dir / "meeting-share-summary-empty.png"),
                full_page=True,
            )
            await copy_and_verify(page, empty_preview)
            if meeting_and_action_snapshot(api_base, empty_meeting["id"]) != before_empty:
                raise RuntimeError("预览或复制空会议摘要修改了会议或行动项数据")

            await page.locator(".meeting-list-item").filter(
                has=page.get_by_text(populated_title, exact=True)
            ).click()
            populated_preview = await preview_textbox(page)
            await verify_manual_copy_fallback(page, populated_preview, artifact_dir)
            if meeting_and_action_snapshot(api_base, populated_meeting["id"]) != before_populated:
                raise RuntimeError("手动复制会后摘要修改了会议或行动项数据")

            if console_errors:
                raise RuntimeError(f"浏览器出现 console.error：{console_errors[0]}")
            if page_errors:
                raise RuntimeError(f"浏览器发生脚本错误：{page_errors[0]}")
            if server_errors:
                raise RuntimeError(f"浏览器请求返回 HTTP 5xx：{server_errors[0]}")
        finally:
            await browser.close()


def main() -> int:
    api_port = free_port()
    frontend_port = free_port()
    api_base = f"http://127.0.0.1:{api_port}/api"
    frontend_url = f"http://127.0.0.1:{frontend_port}"
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    populated_title = f"会后摘要 smoke {stamp}"
    empty_title = f"空会后摘要 smoke {stamp}"
    artifact_setting = os.environ.get("ORGFLOW_SMOKE_ARTIFACTS_DIR")

    with tempfile.TemporaryDirectory(prefix="meeting-share-summary-") as temp_dir:
        temp_path = Path(temp_dir)
        artifact_dir = Path(artifact_setting) if artifact_setting else Path(
            os.environ.get("TMPDIR", tempfile.gettempdir())
        ) / f"orgflow-meeting-share-summary-{stamp}"
        artifact_dir.mkdir(parents=True, exist_ok=True)
        db_path = temp_path / "meeting-share-summary.sqlite3"
        backend_log = artifact_dir / "backend.log"
        frontend_log = artifact_dir / "frontend.log"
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
            asyncio.run(run_browser_flow(
                frontend_url, api_base, populated_title, empty_title, artifact_dir
            ))
            print(
                "会议会后摘要 smoke 通过：预览、剪贴板复制、空状态、数据不变性、"
                "浏览器不可复制时的手动选择、浏览器错误与 HTTP 5xx 均已验证。截图："
                f"{artifact_dir / 'meeting-share-summary-populated.png'}、"
                f"{artifact_dir / 'meeting-share-summary-manual-copy.png'}、"
                f"{artifact_dir / 'meeting-share-summary-empty.png'}"
            )
            return 0
        except Exception as exc:  # noqa: BLE001 - include the service logs for any browser failure.
            details = ""
            for path in (backend_log, frontend_log):
                if path.exists():
                    content = path.read_text(errors="replace").strip()
                    if content:
                        details += f"\n{path.name}:\n{content[-4000:]}"
            print(f"会议会后摘要 smoke 失败：{exc}{details}", file=sys.stderr)
            return 1
        finally:
            stop_process(frontend_process)
            stop_process(api_process)


if __name__ == "__main__":
    raise SystemExit(main())
