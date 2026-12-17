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
    ).expanduser().resolve()
    os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(browser_path)

    async with async_playwright() as playwright:
        executable = Path(playwright.chromium.executable_path)
        if not executable.is_file():
            candidates = sorted(browser_path.glob("chromium-*/chrome-linux*/chrome"), reverse=True)
            candidates.extend(sorted(
                browser_path.glob("chromium_headless_shell-*/chrome-headless-shell-linux*/chrome-headless-shell"),
                reverse=True,
            ))
            if candidates:
                executable = candidates[0]
        try:
            browser = await playwright.chromium.launch(
                executable_path=str(executable), headless=True, args=["--no-sandbox"]
            )
        except Exception as exc:
            raise RuntimeError(
                "Unable to launch Chromium from the existing Playwright cache: "
                f"{browser_path}. Set PLAYWRIGHT_BROWSERS_PATH to an installed browser cache. "
                f"Launch details: {exc}"
            ) from exc

        context = await browser.new_context(permissions=["clipboard-read", "clipboard-write"])
        page = await context.new_page()
        page.set_default_navigation_timeout(60_000)
        try:
            await page.goto(frontend_url, wait_until="domcontentloaded")
            await page.get_by_role("button", name="团队目录").click()
            results = page.get_by_role("complementary", name="Search directory")

            await page.get_by_label("Filter by team").select_option("平台研发中心")
            for name in ("林知夏", "周牧野", "许星河"):
                await results.get_by_role("button", name=re.compile(name)).wait_for()
            await page.get_by_label("Filter by location").select_option("苏州")
            await results.get_by_role("button", name=re.compile("许星河")).wait_for()
            if await results.get_by_role("button", name=re.compile("林知夏|周牧野")).count():
                raise RuntimeError("The location filter left non-Suzhou teammates in the results")
            await page.get_by_label("Filter by skill").select_option("C++")
            await results.get_by_role("button", name=re.compile("许星河")).wait_for()

            await page.get_by_label("Filter by location").select_option("")
            await page.get_by_label("Filter by skill").select_option("")
            await page.get_by_role("textbox", name="Search teammates").fill("TypeScript")
            await results.get_by_role("button", name=re.compile("林知夏")).click()
            profile = page.get_by_role("region", name="林知夏 profile")
            await profile.wait_for()

            await profile.get_by_role("button", name="Copy profile link").click()
            share_status = page.get_by_role("status")
            await share_status.wait_for()
            if await share_status.inner_text() == "Link copied":
                profile_url = await page.evaluate("navigator.clipboard.readText()")
            else:
                profile_url = page.url
            if "#directory/ws_nebula/profile/mem_lin" not in profile_url:
                raise RuntimeError("The copied profile link does not identify the selected profile")
            await page.goto(profile_url, wait_until="domcontentloaded")
            await page.get_by_role("region", name="林知夏 profile").wait_for()

            chart = page.get_by_role("region", name="Organization chart")
            team_link = page.get_by_role("region", name="林知夏 profile").get_by_role(
                "link", name=re.compile("Share 平台研发中心")
            )
            if "#directory/ws_nebula/team/" not in (await team_link.get_attribute("href") or ""):
                raise RuntimeError("The profile does not expose a workspace-scoped team link")

            await chart.get_by_text("Top of organization", exact=True).wait_for()
            await chart.locator(".directory-chart-reports").get_by_role(
                "button", name=re.compile("周牧野")
            ).click()
            await page.get_by_role("heading", name="周牧野", level=3).wait_for()
            chart = page.get_by_role("region", name="Organization chart")
            await chart.locator(".directory-chart-manager").get_by_role(
                "button", name=re.compile("林知夏")
            ).click()
            await page.get_by_role("heading", name="林知夏", level=3).wait_for()
            chart = page.get_by_role("region", name="Organization chart")
            await chart.locator(".directory-chart-reports").get_by_role(
                "button", name=re.compile("周牧野")
            ).click()
            await page.get_by_role("heading", name="周牧野", level=3).wait_for()
            chart = page.get_by_role("region", name="Organization chart")
            await chart.get_by_role("button", name=re.compile("陈予安")).click()
            await page.get_by_role("heading", name="陈予安", level=3).wait_for()
            chart = page.get_by_role("region", name="Organization chart")
            await chart.get_by_role("button", name=re.compile("周牧野")).click()
            await page.get_by_role("heading", name="周牧野", level=3).wait_for()
            chart = page.get_by_role("region", name="Organization chart")
            await chart.locator(".directory-chart-reports").get_by_role(
                "button", name=re.compile("许星河")
            ).click()
            await page.get_by_role("heading", name="许星河", level=3).wait_for()
            chart = page.get_by_role("region", name="Organization chart")
            await chart.locator(".directory-chart-manager").get_by_role(
                "button", name=re.compile("周牧野")
            ).click()
            await page.get_by_role("heading", name="周牧野", level=3).wait_for()

            chart = page.get_by_role("region", name="Organization chart")
            await chart.locator(".directory-chart-manager").get_by_role(
                "button", name=re.compile("林知夏")
            ).click()
            await page.get_by_role("heading", name="林知夏", level=3).wait_for()
            await page.get_by_role("region", name="林知夏 profile").get_by_role(
                "link", name=re.compile("Share 平台研发中心")
            ).click()
            team_url = page.url
            if "#directory/ws_nebula/team/" not in team_url:
                raise RuntimeError("Opening the shared team link did not update the directory URL")
            for name in ("林知夏", "周牧野", "许星河"):
                await results.get_by_role("button", name=re.compile(name)).wait_for()
            await page.goto(frontend_url, wait_until="domcontentloaded")
            await page.goto(team_url, wait_until="domcontentloaded")
            for name in ("林知夏", "周牧野", "许星河"):
                await results.get_by_role("button", name=re.compile(name)).wait_for()
            await page.goto(profile_url, wait_until="domcontentloaded")
            await page.get_by_role("region", name="林知夏 profile").wait_for()
        finally:
            await page.close()
            await context.close()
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


def runtime_temp_root() -> Path:
    temp_root = Path(tempfile.gettempdir()).expanduser().resolve()
    if os.name == "posix" and len(str(temp_root)) > 32 and Path("/tmp").is_dir():
        return Path("/tmp")
    return temp_root


def main() -> int:
    if not (ROOT / "node_modules" / "vite").is_dir():
        print("Run npm ci before the browser smoke test", file=sys.stderr)
        return 1

    temp_root = runtime_temp_root()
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
        print("Verified team/location/skill filters, copied profile/team URLs, and manager/peer/report navigation.")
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
