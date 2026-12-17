"""Verify meeting-time suggestions, timezone display, exclusions, and exports in Chromium."""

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
from datetime import date, timedelta
from pathlib import Path
from typing import Any
from urllib.error import URLError
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from orgflow_studio.meeting_finder import (
    DEMO_ATTENDEES,
    DEMO_WORKSPACE_ID,
    DST_PRE_TRANSITION_END,
    DST_PRE_TRANSITION_START,
    DST_TRANSITION_DATE,
)


def chromium_executable(playwright: Any, browser_path: Path) -> Path:
    executable = Path(playwright.chromium.executable_path)
    if executable.is_file():
        return executable
    candidates = sorted(
        [
            *browser_path.glob("chromium-*/chrome-linux*/chrome"),
            *browser_path.glob("chromium-*/chrome-mac*/Chromium.app/Contents/MacOS/Chromium"),
            *browser_path.glob("chromium-*/chrome-win*/chrome.exe"),
            *browser_path.glob(
                "chromium_headless_shell-*/chrome-headless-shell-linux*/chrome-headless-shell"
            ),
        ],
        reverse=True,
    )
    return candidates[0] if candidates else executable


def free_port() -> int:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return int(listener.getsockname()[1])


def wait_for_server(url: str, process: subprocess.Popen[bytes], log_path: Path) -> None:
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"Vite exited early. Log: {log_path.read_text(errors='replace')}")
        try:
            with urlopen(url, timeout=1):
                return
        except (OSError, URLError):
            time.sleep(0.25)
    raise RuntimeError(f"Vite did not start. Log: {log_path.read_text(errors='replace')}")


async def set_profile_timezone(page: object, frontend_url: str, member_id: str, name: str, timezone: str) -> None:
    await page.goto(
        f"{frontend_url}/#directory/{DEMO_WORKSPACE_ID}/profile/{member_id}",
        wait_until="domcontentloaded",
    )
    profile = page.get_by_role("region", name=f"{name} profile")
    await profile.wait_for()
    await profile.get_by_label("Timezone").fill(timezone)
    await profile.get_by_label("Saturday working day").check()
    await profile.get_by_label("Sunday working day").check()
    await profile.get_by_role("button", name="Save scheduling preferences").click()
    await profile.get_by_role("status").wait_for()

    await page.reload(wait_until="domcontentloaded")
    profile = page.get_by_role("region", name=f"{name} profile")
    await profile.wait_for()
    saved_timezone = await profile.get_by_label("Timezone").input_value()
    saved_weekend_days = [
        await profile.get_by_label("Saturday working day").is_checked(),
        await profile.get_by_label("Sunday working day").is_checked(),
    ]
    if saved_timezone != timezone or saved_weekend_days != [True, True]:
        raise RuntimeError(f"{name}'s scheduling preferences did not persist after reload")


async def fill_duration(page: object, minutes: int) -> None:
    duration = page.get_by_label("Meeting duration")
    if await duration.evaluate("element => element.tagName") == "SELECT":
        options = await duration.locator("option").evaluate_all(
            "elements => elements.map(option => ({value: option.value, label: option.textContent}))"
        )
        match = next(
            option for option in options
            if str(minutes) == option["value"] or str(minutes) in (option["label"] or "")
        )
        await duration.select_option(match["value"])
    else:
        await duration.fill(str(minutes))


async def run_browser_flow(frontend_url: str) -> None:
    try:
        from playwright.async_api import async_playwright
    except ImportError as exc:
        raise RuntimeError(
            "Install examples/meeting_finder/requirements.txt in the active Python environment"
        ) from exc

    browser_path = Path(
        os.environ.get("PLAYWRIGHT_BROWSERS_PATH", ROOT / ".tmp" / "playwright-browsers")
    ).expanduser().resolve()
    os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(browser_path)

    async with async_playwright() as playwright:
        try:
            browser = await playwright.chromium.launch(
                executable_path=str(chromium_executable(playwright, browser_path)),
                headless=True,
                args=["--no-sandbox"],
            )
        except Exception as exc:
            raise RuntimeError(
                "No usable Chromium found. Set PLAYWRIGHT_BROWSERS_PATH to an existing browser "
                f"cache: {browser_path}. This smoke test does not download browsers."
            ) from exc

        context = await browser.new_context(
            accept_downloads=True,
            permissions=["clipboard-read", "clipboard-write"],
        )
        page = await context.new_page()
        page.set_default_timeout(30_000)
        page_errors: list[str] = []
        page.on("pageerror", lambda error: page_errors.append(str(error)))
        try:
            await page.goto(frontend_url, wait_until="domcontentloaded")
            await page.locator(".app-shell").wait_for()

            attendees = DEMO_ATTENDEES
            for member_id, name, timezone, _ in attendees:
                await set_profile_timezone(page, frontend_url, member_id, name, timezone)

            await page.get_by_role("button", name="Meeting Finder").click()
            selected_names = {name for _, name, _, _ in attendees}
            for name in ("林知夏", "周牧野", "陈予安", "苏瑾言", "许星河"):
                checkbox = page.get_by_role("checkbox", name=name, exact=True)
                if (await checkbox.is_checked()) != (name in selected_names):
                    await checkbox.set_checked(name in selected_names)
            for _, name, timezone, _ in attendees:
                attendee = page.locator(".meeting-attendee").filter(has_text=name)
                await attendee.get_by_text(timezone, exact=True).wait_for()
            await fill_duration(page, 30)

            # London and India only touch Shanghai's 09:00 UTC workday boundary before DST.
            await page.get_by_label("Start date").fill(DST_PRE_TRANSITION_START)
            await page.get_by_label("End date").fill(DST_PRE_TRANSITION_END)
            no_overlap = page.get_by_role("status").filter(has_text="No shared working-hours slot")
            await no_overlap.wait_for()
            if await page.get_by_text("Working-hour match", exact=True).count():
                raise RuntimeError("The pre-transition range should not label an off-hours proposal as a match")
            if not await page.get_by_text("Off-hours compromise", exact=True).count():
                raise RuntimeError("The pre-transition range should identify any alternatives as off-hours compromises")

            pre_transition_date = (date.fromisoformat(DST_TRANSITION_DATE) - timedelta(days=1)).isoformat()
            await page.get_by_label("Start date").fill(pre_transition_date)
            await page.get_by_label("End date").fill(pre_transition_date)
            await page.get_by_role("status").filter(has_text="No shared working-hours slot").wait_for()
            saturday_london = page.get_by_role("article").first.locator(
                ".meeting-slot-local-times > div",
            ).filter(has_text="周牧野")
            saturday_label = await saturday_london.inner_text()
            if "GMT" not in saturday_label or "GMT+1" in saturday_label:
                raise RuntimeError(f"London should still be on GMT before the transition: {saturday_label}")

            # UK daylight saving starts on March 28, moving the shared interval to 08:00 UTC.
            await page.get_by_label("Start date").fill(DST_TRANSITION_DATE)
            await page.get_by_label("End date").fill(DST_TRANSITION_DATE)
            await page.get_by_text("Working-hour match", exact=True).first.wait_for()
            proposal_buttons = page.get_by_role("button", name=re.compile(r"^Select proposal"))
            await proposal_buttons.first.wait_for()

            result_card = page.get_by_role("article").first
            for _, name, _, local_time in attendees:
                local_block = await result_card.locator(".meeting-slot-local-times > div").filter(has_text=name).inner_text()
                if DST_TRANSITION_DATE not in local_block or local_time not in local_block:
                    raise RuntimeError(f"{name}'s DST-adjusted local date and time were not shown: {local_block}")
            transition_london = result_card.locator(".meeting-slot-local-times > div").filter(has_text="周牧野")
            if "GMT+1" not in await transition_london.inner_text():
                raise RuntimeError("London's local result did not reflect the March 28 daylight-saving change")

            # Excluding one person recomputes this search without changing their saved profile.
            await page.get_by_role("checkbox", name=f"Exclude {attendees[1][1]}").check()
            await page.get_by_text("Working-hour match", exact=True).first.wait_for()
            excluded_entry = page.get_by_role("article").first.locator(
                ".meeting-slot-local-times > div.is-excluded",
            ).filter(has_text=attendees[1][1])
            await excluded_entry.wait_for()
            if "excluded from match" not in await excluded_entry.inner_text():
                raise RuntimeError("The excluded attendee was not labeled in the proposal")
            await page.get_by_role("checkbox", name=f"Exclude {attendees[1][1]}").uncheck()
            await page.get_by_role("button", name=re.compile(r"^Select proposal")).first.wait_for()

            await page.get_by_role("button", name=re.compile(r"^Select proposal")).first.click()
            async with page.expect_download() as download_info:
                await page.get_by_role("button", name="Download ICS invitation").click()
            download = await download_info.value
            ics_path = await download.path()
            if not ics_path:
                raise RuntimeError("The browser did not save the meeting ICS invitation")
            calendar = Path(ics_path).read_text(encoding="utf-8")
            unfolded = calendar.replace("\r\n ", "").replace("\n ", "")
            event = next((part for part in unfolded.split("BEGIN:VEVENT") if "END:VEVENT" in part), "")
            if not calendar.startswith("BEGIN:VCALENDAR") or not event:
                raise RuntimeError(f"Downloaded ICS is not an invitation calendar: {calendar}")
            if "DTSTART" not in event or "DTEND" not in event or "SUMMARY" not in event:
                raise RuntimeError(f"Downloaded ICS is missing event details: {event}")
            if DST_TRANSITION_DATE.replace("-", "") not in event or "T080000Z" not in event:
                raise RuntimeError(f"Downloaded ICS does not preserve the post-DST proposal time: {event}")
            attendee_lines = [line for line in event.splitlines() if line.startswith("ATTENDEE")]
            if len(attendee_lines) != len(attendees):
                raise RuntimeError(f"Downloaded ICS does not include all invitees: {event}")
            for _, name, _, _ in attendees:
                if name not in event:
                    raise RuntimeError(f"Downloaded ICS does not include attendee {name}: {event}")

            await page.get_by_role("button", name="Copy invitation message").click()
            invitation = await page.evaluate("navigator.clipboard.readText()")
            for _, name, _, local_time in attendees:
                if name not in invitation or DST_TRANSITION_DATE not in invitation or local_time not in invitation:
                    raise RuntimeError(f"Copied invitation is missing {name}'s local date or time: {invitation}")

            if page_errors:
                raise RuntimeError(f"The application raised browser errors: {page_errors}")
        finally:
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


def main() -> int:
    if not (ROOT / "node_modules" / "vite").is_dir():
        print("Run npm ci before the browser smoke test", file=sys.stderr)
        return 1

    temp_root = ROOT / ".tmp"
    temp_root.mkdir(exist_ok=True)
    run_dir = Path(tempfile.mkdtemp(prefix="meeting-finder-", dir=temp_root))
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
                env=os.environ.copy(),
            )
        web_url = f"http://127.0.0.1:{web_port}"
        wait_for_server(web_url, web_process, web_log)
        asyncio.run(run_browser_flow(web_url))
        print("Verified three timezone profiles, DST-aware overlap, exclusions, and invitation exports.")
        return 0
    except Exception as exc:  # noqa: BLE001 - report browser and startup failures as a smoke-test result
        print(f"Meeting finder browser smoke failed: {exc}", file=sys.stderr)
        return 1
    finally:
        stop(web_process)
        tempfile.tempdir = old_tempdir
        shutil.rmtree(run_dir, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
