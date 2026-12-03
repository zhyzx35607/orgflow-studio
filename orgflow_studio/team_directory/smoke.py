"""Verify directory search, profile sharing, and org-chart navigation in Chromium."""

from __future__ import annotations

import asyncio
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.error import URLError
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[2]


def free_port() -> int:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return int(listener.getsockname()[1])


def wait_for_server(url: str, process: subprocess.Popen[bytes], log_path: Path) -> None:
    deadline = time.monotonic() + 40
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"Vite exited early. Log: {log_path.read_text(errors='replace')}")
        try:
            with urlopen(url, timeout=1):
                return
        except (OSError, URLError):
            time.sleep(0.25)
    raise RuntimeError(f"Vite did not start. Log: {log_path.read_text(errors='replace')}")


async def run_browser_flow(frontend_url: str) -> None:
    try:
        from playwright.async_api import async_playwright
    except ImportError as exc:
        raise RuntimeError(
            "Install examples/team_time_off/requirements.txt in the active Python environment"
        ) from exc

    browser_path = Path(
        os.environ.get("PLAYWRIGHT_BROWSERS_PATH", ROOT / ".tmp" / "playwright-browsers")
    ).resolve()
    if not browser_path.is_relative_to(ROOT.resolve()):
        raise RuntimeError(f"Keep the Playwright browser installation inside the workspace: {browser_path}")
    os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(browser_path)

    async with async_playwright() as playwright:
        try:
            browser = await playwright.chromium.launch(headless=True, args=["--no-sandbox"])
        except Exception as exc:
            raise RuntimeError(
                "Chromium is missing. Install it with PLAYWRIGHT_BROWSERS_PATH set to "
                f"{browser_path}: python -m playwright install chromium"
            ) from exc

        page = await browser.new_page()
        try:
            await page.goto(frontend_url, wait_until="domcontentloaded")
            await page.get_by_role("button", name="Team Directory").click()
            results = page.get_by_role("complementary", name="Search directory")
            await page.get_by_role("textbox", name="Search teammates").fill("TypeScript")
            await results.get_by_role("button", name=re.compile("林知夏")).click()
            await page.get_by_role("region", name="林知夏 profile").wait_for()
            profile_url = page.url

            team_link = page.get_by_role("link", name=re.compile("Share 平台研发中心"))
            if "#directory/ws_nebula/team/" not in (await team_link.get_attribute("href") or ""):
                raise RuntimeError("The profile does not expose a workspace-scoped team link")

            await page.get_by_role("button", name=re.compile("周牧野")).click()
            await page.get_by_role("heading", name="周牧野", level=3).wait_for()
            await results.get_by_role("button", name=re.compile("林知夏")).click()
            await page.get_by_role("button", name=re.compile("韩雨辰")).click()
            await page.get_by_role("heading", name="韩雨辰", level=3).wait_for()

            await page.get_by_role("link", name=re.compile("Share 平台研发中心")).click()
            await page.get_by_label("Filter by team").select_option("平台研发中心")
            await results.get_by_role("button", name=re.compile("林知夏")).wait_for()
            await page.goto(profile_url, wait_until="domcontentloaded")
            await page.get_by_role("region", name="林知夏 profile").wait_for()
        finally:
            await page.close()
            await browser.close()


def stop(process: subprocess.Popen[bytes] | None) -> None:
    if process is None or process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=5)


def main() -> int:
    if not (ROOT / "node_modules" / "vite").is_dir():
        print("Run npm ci before the browser smoke test", file=sys.stderr)
        return 1

    temp_root = ROOT / ".tmp"
    temp_root.mkdir(exist_ok=True)
    run_dir = Path(tempfile.mkdtemp(prefix="team-directory-", dir=temp_root))
    old_tempdir = tempfile.tempdir
    tempfile.tempdir = str(run_dir)
    os.environ["TMPDIR"] = str(run_dir)
    web_process: subprocess.Popen[bytes] | None = None
    try:
        web_port = free_port()
        web_log = run_dir / "vite.log"
        with web_log.open("wb") as log_handle:
            web_process = subprocess.Popen(
                ["npm", "run", "dev", "--", "--host", "127.0.0.1", "--port", str(web_port), "--strictPort"],
                cwd=ROOT,
                stdout=log_handle,
                stderr=subprocess.STDOUT,
            )
        web_url = f"http://127.0.0.1:{web_port}"
        wait_for_server(web_url, web_process, web_log)
        asyncio.run(run_browser_flow(web_url))
        print("Verified TypeScript search, profile, manager, direct-report, and team-link navigation.")
        return 0
    except Exception as exc:  # noqa: BLE001 - report browser and startup failures as a smoke-test result
        print(f"Team directory browser smoke failed: {exc}", file=sys.stderr)
        return 1
    finally:
        stop(web_process)
        tempfile.tempdir = old_tempdir
        shutil.rmtree(run_dir, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
