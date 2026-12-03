"""Run the time-off employee and manager workflow in a real Chromium browser."""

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
from urllib.error import URLError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from orgflow_studio.team_time_off import (
    DEMO_EMPLOYEE_ID,
    DEMO_MANAGER_ID,
    DEMO_WORKSPACE_ID,
)


def free_port() -> int:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return int(listener.getsockname()[1])


def api_request(url: str, method: str = "GET", payload: dict[str, Any] | None = None) -> Any:
    body = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Content-Type": "application/json"} if body is not None else {}
    request = Request(url, data=body, headers=headers, method=method)
    with urlopen(request, timeout=10) as response:
        content = response.read()
        if response.headers.get_content_type() == "application/json":
            return json.loads(content)
        return content


def wait_for_server(url: str, process: subprocess.Popen[bytes], log_path: Path) -> None:
    deadline = time.monotonic() + 40
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"Server exited early. Log: {log_path.read_text(errors='replace')}")
        try:
            with urlopen(url, timeout=1):
                return
        except (OSError, URLError):
            time.sleep(0.25)
    raise RuntimeError(f"Server did not start. Log: {log_path.read_text(errors='replace')}")


def next_month_day(day: int) -> date:
    today = date.today()
    year = today.year + (today.month == 12)
    month = 1 if today.month == 12 else today.month + 1
    return date(year, month, day)


async def select_member(page: Any, member_id: str) -> None:
    async with page.expect_response("**/api/workspaces/ws_nebula/snapshot"):
        await page.get_by_label("当前成员").select_option(member_id)


async def connect_as(page: Any, member_id: str) -> None:
    if await page.locator(".gateway-switch select").input_value() != "fastapi":
        async with page.expect_response("**/api/workspaces/ws_nebula/snapshot"):
            await page.locator(".gateway-switch select").select_option("fastapi")
    await select_member(page, member_id)


async def run_browser_flow(frontend_url: str, api_port: int) -> tuple[str, dict[str, str]]:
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
    start_date = next_month_day(10)
    end_date = start_date
    api_base = f"http://127.0.0.1:{api_port}/api"
    workspace_path = f"/workspaces/{DEMO_WORKSPACE_ID}"
    seed = api_request(
        f"{api_base}{workspace_path}/leave-requests",
        "POST",
        {
            "employeeId": DEMO_EMPLOYEE_ID,
            "startDate": start_date.isoformat(),
            "endDate": end_date.isoformat(),
            "dayPart": "am",
            "note": "Existing approved overlap for manager review.",
        },
    )
    seed = api_request(
        f"{api_base}{workspace_path}/leave-requests/{seed['id']}/decision",
        "POST",
        {
            "managerId": DEMO_MANAGER_ID,
            "decision": "approved",
            "decisionNote": "Approved seeded availability.",
        },
    )

    async with async_playwright() as playwright:
        try:
            browser = await playwright.chromium.launch(headless=True, args=["--no-sandbox"])
        except Exception as exc:
            raise RuntimeError(
                "Chromium is missing. Install it with PLAYWRIGHT_BROWSERS_PATH set to "
                f"{browser_path}: python -m playwright install chromium"
            ) from exc

        employee_context = await browser.new_context(accept_downloads=True)
        manager_context = await browser.new_context(accept_downloads=True)
        employee_page = await employee_context.new_page()
        manager_page = await manager_context.new_page()
        try:
            for page in (employee_page, manager_page):
                await page.goto(frontend_url, wait_until="networkidle")
                await page.locator(".app-shell").wait_for()
            await connect_as(employee_page, DEMO_EMPLOYEE_ID)
            await connect_as(manager_page, DEMO_MANAGER_ID)

            await employee_page.get_by_role("button", name="休假与团队日历").click()
            await employee_page.get_by_role("button", name="New request").click()
            await employee_page.get_by_label("Start date").fill(start_date.isoformat())
            await employee_page.get_by_label("End date").fill(end_date.isoformat())
            await employee_page.get_by_label("Leave duration").select_option("am")
            await employee_page.get_by_label("Note").fill("Smoke half-day request.")
            async with employee_page.expect_response(
                lambda response: response.url.endswith(f"{workspace_path}/leave-requests")
                and response.request.method == "POST"
                and response.status == 201
            ):
                await employee_page.get_by_role("button", name="提交申请").click()

            requests_url = f"{api_base}{workspace_path}/leave-requests?employeeId={DEMO_EMPLOYEE_ID}"
            employee_requests = api_request(requests_url)
            request = next(
                row for row in employee_requests
                if row["startDate"] == start_date.isoformat()
                and row["endDate"] == end_date.isoformat()
                and row["status"] == "pending"
            )
            assert request["dayPart"] == "am" and request["durationDays"] == 0.5, request
            assert request["note"] == "Smoke half-day request.", request
            await employee_page.get_by_text("待审批", exact=True).wait_for()

            await select_member(manager_page, DEMO_EMPLOYEE_ID)
            await select_member(manager_page, DEMO_MANAGER_ID)
            await manager_page.get_by_role("button", name="休假与团队日历").click()
            await manager_page.get_by_role("button", name="Manager inbox").click()
            overlap_preview = manager_page.locator(".leave-inbox-card").filter(has_text="Smoke half-day request.")
            overlap_preview = overlap_preview.get_by_label("Approved overlapping absences")
            await overlap_preview.get_by_text("同团队已批准的重叠休假", exact=True).wait_for()
            await overlap_preview.get_by_text("上午半天").wait_for()
            await manager_page.get_by_label("Decision note").fill("Coverage confirmed for the demo.")
            async with manager_page.expect_response(
                lambda response: response.url.endswith(f"/leave-requests/{request['id']}/decision")
                and response.request.method == "POST"
                and response.status == 200
            ):
                await manager_page.get_by_role("button", name="批准").click()

            employee_rows = api_request(requests_url)
            approved = next(row for row in employee_rows if row["id"] == request["id"])
            assert approved["status"] == "approved", approved
            await select_member(employee_page, DEMO_MANAGER_ID)
            await select_member(employee_page, DEMO_EMPLOYEE_ID)
            await employee_page.get_by_role("button", name="My requests").click()
            approved_row = employee_page.locator(".leave-request-row").filter(has_text="Smoke half-day request.")
            await approved_row.get_by_text("已批准", exact=True).wait_for()

            await manager_page.get_by_role("button", name="Team calendar", exact=True).click()
            await manager_page.get_by_role("button", name="下个月").click()
            await manager_page.locator(".leave-calendar-event").filter(has_text="许星河").first.wait_for()

            async with manager_page.expect_download() as download_info:
                await manager_page.get_by_role("button", name="Export team calendar").click()
            download = await download_info.value
            ics_path = await download.path()
            if not ics_path:
                raise RuntimeError("The browser did not save the team calendar ICS")
            calendar = Path(ics_path).read_text(encoding="utf-8")
            event = next(
                (block for block in calendar.split("BEGIN:VEVENT") if f"UID:{request['id']}@orgflow-studio" in block),
                "",
            )
            expected_event = [
                f"UID:{request['id']}@orgflow-studio",
                f"DTSTART;VALUE=DATE:{start_date.strftime('%Y%m%d')}",
                f"DTEND;VALUE=DATE:{(start_date + timedelta(days=1)).strftime('%Y%m%d')}",
                "SUMMARY:许星河 - Morning Half-Day",
            ]
            if not event or any(fragment not in event for fragment in expected_event):
                raise RuntimeError(f"Downloaded ICS does not contain the approved half-day event: {calendar}")
            if "x-orgflow-daypart:am" not in event.lower():
                raise RuntimeError(f"Downloaded ICS does not mark the event as morning leave: {event}")

            await manager_page.get_by_role("button", name="Date range availability").click()
            await manager_page.get_by_label("Availability start date").fill(start_date.isoformat())
            await manager_page.get_by_label("Availability end date").fill(end_date.isoformat())
            matching_rows = manager_page.locator(".leave-availability-table tbody tr").filter(has_text="许星河")
            await matching_rows.first.wait_for()
            if await matching_rows.count() < 2:
                raise RuntimeError("The approved overlap and new request should both appear in availability")
            async with manager_page.expect_download() as download_info:
                await manager_page.get_by_role("button", name="Export availability CSV").click()
            download = await download_info.value
            csv_path = await download.path()
            if not csv_path:
                raise RuntimeError("The browser did not save the availability CSV")
            csv_text = Path(csv_path).read_text(encoding="utf-8-sig")
            rows = list(csv.DictReader(io.StringIO(csv_text)))
            matching_rows = [
                row for row in rows
                if row.get("employee") == "许星河"
                and row.get("startDate") == start_date.isoformat()
                and row.get("endDate") == end_date.isoformat()
            ]
            if not matching_rows or matching_rows[0].get("status") != "approved":
                raise RuntimeError(f"Exported availability CSV does not show the approved request: {csv_text}")

            await employee_page.get_by_role("button", name="My requests").click()
            request_row = employee_page.locator(".leave-request-row").filter(has_text="Smoke half-day request.")
            async with employee_page.expect_response(
                lambda response: response.url.endswith(f"/leave-requests/{request['id']}?employeeId={DEMO_EMPLOYEE_ID}")
                and response.request.method == "DELETE"
                and response.status == 200
            ):
                await request_row.get_by_role("button", name="取消休假").click()

            cancelled = next(row for row in api_request(requests_url) if row["id"] == request["id"])
            assert cancelled["status"] == "cancelled", cancelled
            await employee_page.get_by_text("已取消", exact=True).wait_for()

            await select_member(manager_page, DEMO_EMPLOYEE_ID)
            await select_member(manager_page, DEMO_MANAGER_ID)
            await manager_page.get_by_role("button", name="Team calendar", exact=True).click()
            await manager_page.get_by_role("button", name="下个月").click()
            remaining_events = await manager_page.locator(".leave-calendar-event").filter(has_text="许星河").count()
            if remaining_events != 1:
                raise RuntimeError(f"Expected only the previously approved leave after cancellation, found {remaining_events}")

            return calendar, cancelled
        finally:
            await employee_context.close()
            await manager_context.close()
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
    run_dir = Path(tempfile.mkdtemp(prefix="team-time-off-", dir=temp_root))
    old_tempdir = tempfile.tempdir
    tempfile.tempdir = str(run_dir)
    os.environ["TMPDIR"] = str(run_dir)
    api_process: subprocess.Popen[bytes] | None = None
    web_process: subprocess.Popen[bytes] | None = None
    try:
        api_port = free_port()
        db_path = run_dir / "orgflow.sqlite3"
        api_log = run_dir / "api.log"
        web_log = run_dir / "vite.log"
        env = os.environ.copy()
        env["ORGFLOW_DB_PATH"] = str(db_path)
        env["ORGFLOW_API_TARGET"] = f"http://127.0.0.1:{api_port}"
        with api_log.open("wb") as api_log_handle:
            api_process = subprocess.Popen(
                [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(api_port)],
                cwd=ROOT / "backend",
                env=env,
                stdout=api_log_handle,
                stderr=subprocess.STDOUT,
            )
        wait_for_server(f"http://127.0.0.1:{api_port}/api/health", api_process, api_log)

        web_port = free_port()
        with web_log.open("wb") as web_log_handle:
            web_process = subprocess.Popen(
                ["npm", "run", "dev", "--", "--host", "127.0.0.1", "--port", str(web_port), "--strictPort"],
                cwd=ROOT,
                env=env,
                stdout=web_log_handle,
                stderr=subprocess.STDOUT,
            )
        web_url = f"http://127.0.0.1:{web_port}"
        wait_for_server(web_url, web_process, web_log)

        calendar, cancelled = asyncio.run(run_browser_flow(web_url, api_port))
        print(f"Verified browser request {cancelled['id']} ended with status {cancelled['status']}.")
        print("Approved half-day ICS event inspected:")
        print(calendar.rstrip())
        return 0
    except Exception as exc:  # noqa: BLE001 - report browser and startup failures as a smoke-test result
        print(f"Team time-off browser smoke failed: {exc}", file=sys.stderr)
        return 1
    finally:
        stop(web_process)
        stop(api_process)
        tempfile.tempdir = old_tempdir
        shutil.rmtree(run_dir, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
