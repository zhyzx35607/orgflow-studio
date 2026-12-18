"""在隔离 FastAPI、Vite 和现有 Chromium 中验证会议纪要读取展示。"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import subprocess
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from smoke_meeting_share_summary import (
    ROOT,
    WORKSPACE_ID,
    api_request,
    connect_frontend,
    free_port,
    start_backend,
    start_process,
    stop_process,
    wait_for_url,
)


def browser_executable(playwright: Any, requested: Path | None) -> Path:
    if requested is not None:
        executable = requested.expanduser()
    else:
        executable = Path(playwright.chromium.executable_path)
        if not executable.is_file():
            cache = Path(
                os.environ.get("PLAYWRIGHT_BROWSERS_PATH", Path.home() / ".cache/ms-playwright")
            )
            candidates = sorted(cache.glob("chromium-*/chrome-linux*/chrome"), reverse=True)
            candidates += sorted(
                cache.glob(
                    "chromium_headless_shell-*/chrome-headless-shell-linux*/chrome-headless-shell"
                ),
                reverse=True,
            )
            if candidates:
                executable = candidates[0]
    if not executable.is_file():
        raise RuntimeError(
            "找不到现有 Chromium，请设置 PLAYWRIGHT_BROWSERS_PATH 或传入 --browser-executable。"
        )
    return executable


def seed_meeting(api_base: str, stamp: str) -> dict[str, Any]:
    meeting = api_request(
        f"{api_base}/workspaces/{WORKSPACE_ID}/meetings",
        method="POST",
        payload={
            "title": f"Ruff 恢复冒烟会议 {stamp}",
            "meetingDate": datetime.now(UTC).date().isoformat(),
            "notes": "Ruff 恢复冒烟纪要正文：确认后端会议读取正常，记录日期与交付计划。\n"
            "请在正式会议纪要页面核对标题、日期和完整正文。",
            "createdBy": "mem_lin",
        },
    )
    return api_request(
        f"{api_base}/workspaces/{WORKSPACE_ID}/meetings/{meeting['id']}"
    )


async def run_browser_flow(
    frontend_url: str,
    meeting: dict[str, Any],
    screenshot_path: Path,
    requested_browser: Path | None,
    review: dict[str, Any],
) -> None:
    try:
        from playwright.async_api import async_playwright
    except ImportError as exc:
        raise RuntimeError(
            "请先安装 examples/team_time_off/requirements.txt 中的浏览器验证依赖。"
        ) from exc

    async with async_playwright() as playwright:
        executable = browser_executable(playwright, requested_browser)
        review["browser"] = "Chromium"
        review["browserExecutable"] = str(executable)
        browser = await playwright.chromium.launch(
            executable_path=str(executable),
            headless=True,
            args=["--no-sandbox"],
        )
        page = None
        try:
            context = await browser.new_context(viewport={"width": 1440, "height": 1100})
            page = await context.new_page()
            page.set_default_timeout(20_000)
            page.set_default_navigation_timeout(60_000)
            page.on("pageerror", lambda error: review["pageErrors"].append(str(error)))
            page.on(
                "console",
                lambda message: review["consoleErrors"].append(message.text)
                if message.type == "error"
                else None,
            )
            page.on(
                "response",
                lambda response: review["http5xx"].append(
                    f"{response.status} {response.request.method} {response.url}"
                )
                if response.status >= 500
                else None,
            )
            page.on(
                "request",
                lambda request: review["browserWriteRequests"].append(
                    f"{request.method} {request.url}"
                )
                if "/api/" in request.url
                and request.method not in {"GET", "HEAD", "OPTIONS"}
                else None,
            )

            await page.goto(frontend_url, wait_until="domcontentloaded")
            await page.locator(".app-shell").wait_for()
            await connect_frontend(page)
            meeting_button = page.locator(".meeting-list-item").filter(
                has=page.get_by_text(meeting["title"], exact=True)
            )
            await meeting_button.wait_for(state="visible")
            if await meeting_button.locator(".muted").inner_text() != meeting["meetingDate"]:
                raise RuntimeError("会议列表显示的日期与真实 API 返回值不一致")
            await meeting_button.click()

            title_field = page.get_by_label("纪要标题", exact=True)
            date_field = page.get_by_label("会议日期", exact=True)
            notes_field = page.get_by_label("会议纪要正文", exact=True)
            await title_field.wait_for(state="visible")
            visible_meeting = {
                "title": await title_field.input_value(),
                "meetingDate": await date_field.input_value(),
                "notes": await notes_field.input_value(),
            }
            review["apiMeeting"] = {
                "id": meeting["id"],
                "title": meeting["title"],
                "meetingDate": meeting["meetingDate"],
                "notes": meeting["notes"],
            }
            review["pageMeeting"] = visible_meeting
            expected = {
                "title": meeting["title"],
                "meetingDate": meeting["meetingDate"],
                "notes": meeting["notes"],
            }
            if visible_meeting != expected:
                mismatches = {
                    field: {"api": expected[field], "page": visible_meeting[field]}
                    for field in expected
                    if visible_meeting[field] != expected[field]
                }
                raise RuntimeError(f"真实 API 与会议页面内容不一致：{mismatches!r}")

            review["assertions"]["apiTitleMatchesPage"] = True
            review["assertions"]["apiDateMatchesPage"] = True
            review["assertions"]["apiNotesMatchPage"] = True
            review["assertions"]["meetingListDateMatchesApi"] = True
            await page.screenshot(path=str(screenshot_path), full_page=True)
            await page.wait_for_timeout(250)

            for key in ("pageErrors", "consoleErrors", "http5xx", "browserWriteRequests"):
                if review[key]:
                    raise RuntimeError(f"浏览器只读冒烟验证出现 {key}：{review[key]!r}")
            review["assertions"]["noPageErrorsConsoleErrorsHttp5xxOrWrites"] = True
        finally:
            if page is not None and not screenshot_path.exists():
                try:
                    await page.screenshot(path=str(screenshot_path), full_page=True)
                except Exception as exc:  # noqa: BLE001 - retain the original browser failure.
                    review["screenshotError"] = str(exc)
            await browser.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, help="截图、服务日志和 review.json 的输出目录")
    parser.add_argument("--browser-executable", type=Path, help="复用指定的现有 Chromium 可执行文件")
    args = parser.parse_args()

    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    configured_output = args.output_dir or os.environ.get("ORGFLOW_SMOKE_ARTIFACTS_DIR")
    output_dir = Path(configured_output).expanduser() if configured_output else Path(
        os.environ.get("TMPDIR", tempfile.gettempdir())
    ) / f"orgflow-backend-ruff-recovery-{stamp}"
    output_dir = output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)

    requested_browser = args.browser_executable
    if requested_browser is None and os.environ.get("PLAYWRIGHT_EXECUTABLE_PATH"):
        requested_browser = Path(os.environ["PLAYWRIGHT_EXECUTABLE_PATH"])

    review: dict[str, Any] = {
        "result": "running",
        "exitCode": 1,
        "fixtureDescription": "使用隔离 SQLite 中的一条合成会议验证正式会议纪要页面读取展示。",
        "assertions": {
            "apiTitleMatchesPage": False,
            "apiDateMatchesPage": False,
            "apiNotesMatchPage": False,
            "meetingListDateMatchesApi": False,
            "noPageErrorsConsoleErrorsHttp5xxOrWrites": False,
        },
        "pageErrors": [],
        "consoleErrors": [],
        "http5xx": [],
        "browserWriteRequests": [],
    }
    backend_log = output_dir / "backend.log"
    frontend_log = output_dir / "frontend.log"
    screenshot_path = output_dir / "meeting-summary.png"
    backend_process: subprocess.Popen[bytes] | None = None
    frontend_process: subprocess.Popen[bytes] | None = None
    exit_code = 1

    try:
        with tempfile.TemporaryDirectory(prefix="backend-ruff-recovery-") as temp_dir:
            api_port = free_port()
            frontend_port = free_port()
            while frontend_port == api_port:
                frontend_port = free_port()
            api_base = f"http://127.0.0.1:{api_port}/api"
            frontend_url = f"http://127.0.0.1:{frontend_port}"

            backend_process = start_backend(
                api_port, Path(temp_dir) / "isolated.sqlite3", backend_log
            )
            wait_for_url(f"{api_base}/health", backend_process, backend_log)
            meeting = seed_meeting(api_base, stamp)

            frontend_env = os.environ.copy()
            frontend_env["ORGFLOW_API_TARGET"] = f"http://127.0.0.1:{api_port}"
            frontend_process = start_process(
                [
                    "npm",
                    "run",
                    "dev",
                    "--",
                    "--host",
                    "127.0.0.1",
                    "--port",
                    str(frontend_port),
                    "--strictPort",
                ],
                cwd=ROOT,
                env=frontend_env,
                log_path=frontend_log,
            )
            wait_for_url(frontend_url, frontend_process, frontend_log)
            asyncio.run(
                run_browser_flow(
                    frontend_url,
                    meeting,
                    screenshot_path,
                    requested_browser,
                    review,
                )
            )
        exit_code = 0
        review["result"] = "passed"
    except Exception as exc:  # noqa: BLE001 - preserve logs and the failing assertion.
        review["result"] = "failed"
        review["error"] = str(exc)
        print(f"后端 Ruff 恢复冒烟失败：{exc}", file=sys.stderr)
        for log_path in (backend_log, frontend_log):
            if log_path.is_file():
                content = log_path.read_text(errors="replace").strip()
                if content:
                    print(f"{log_path.name}:\n{content[-4000:]}", file=sys.stderr)
    finally:
        stop_process(frontend_process)
        stop_process(backend_process)
        review["exitCode"] = exit_code
        review["artifacts"] = {
            "screenshot": str(screenshot_path) if screenshot_path.is_file() else None,
            "backendLog": str(backend_log),
            "frontendLog": str(frontend_log),
        }
        (output_dir / "review.json").write_text(
            json.dumps(review, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    if exit_code == 0:
        print(
            "后端 Ruff 恢复冒烟通过：真实 API 与会议页面的标题、日期、纪要一致，"
            "无 pageerror、console.error、HTTP 5xx 或浏览器 API 写入。"
        )
    print(
        f"退出码：{exit_code}。截图：{screenshot_path}。服务日志："
        f"{backend_log}、{frontend_log}。review：{output_dir / 'review.json'}"
    )
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
