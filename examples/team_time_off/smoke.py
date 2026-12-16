"""Run the time-off employee and manager workflow in a real Chromium browser."""

from __future__ import annotations

import argparse
import asyncio
import csv
import io
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import traceback
from datetime import date, timedelta
from pathlib import Path
from typing import Any
from urllib.error import URLError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from orgflow_studio.team_time_off import (  # noqa: E402, RUF100 - add the repository root before importing the example package.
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
    deadline = time.monotonic() + 90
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
    request_query = "employeeId" if member_id == DEMO_EMPLOYEE_ID else "managerId"
    async with page.expect_response(
        lambda response: f"/leave-requests?{request_query}={member_id}" in response.url
        and response.status == 200,
        timeout=60_000,
    ):
        await page.get_by_label("当前成员").select_option(member_id)


async def connect_as(page: Any, member_id: str) -> None:
    if await page.locator(".gateway-switch select").input_value() != "fastapi":
        await page.locator(".gateway-switch select").select_option("fastapi")
    await select_member(page, member_id)


async def capture_page(page: Any, artifacts_dir: Path | None, filename: str) -> None:
    if artifacts_dir is not None:
        path = artifacts_dir / filename
        await page.screenshot(path=str(path), full_page=True)
        print(f"Chromium screenshot: {path}", flush=True)


async def capture_failure(page: Any, artifacts_dir: Path | None, filename: str) -> None:
    try:
        await capture_page(page, artifacts_dir, filename)
    except Exception as exc:  # noqa: BLE001 - report a failed screenshot without masking the smoke failure.
        print(f"Could not capture the failed browser state: {exc}", file=sys.stderr)


async def run_browser_flow(
    frontend_url: str, api_port: int, artifacts_dir: Path | None = None,
) -> tuple[str, dict[str, str]]:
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
            "employeeId": DEMO_MANAGER_ID,
            "startDate": start_date.isoformat(),
            "endDate": end_date.isoformat(),
            "dayPart": "am",
            "note": "Seeded approved overlap for manager review.",
        },
    )
    seed = api_request(
        f"{api_base}{workspace_path}/leave-requests/{seed['id']}/decision",
        "POST",
        {
            "managerId": "mem_lin",
            "decision": "approved",
            "decisionNote": "Approved seeded availability.",
        },
    )
    if seed["status"] != "approved":
        raise RuntimeError(f"Could not prepare the approved teammate overlap: {seed}")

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
                page.set_default_timeout(60_000)
                page.set_default_navigation_timeout(60_000)
                await page.goto(frontend_url, wait_until="domcontentloaded")
                await page.locator(".app-shell").wait_for()
            await connect_as(employee_page, DEMO_EMPLOYEE_ID)
            await connect_as(manager_page, DEMO_MANAGER_ID)

            await employee_page.get_by_role("button", name="Team Directory").click()
            directory_results = employee_page.get_by_role("complementary", name="搜索目录成员")
            await directory_results.get_by_role("button", name=re.compile("许星河")).click()
            await employee_page.get_by_role("region", name="许星河的成员资料").wait_for()
            org_chart = employee_page.get_by_role("region", name="组织关系图")
            await org_chart.locator(".directory-chart-manager").get_by_role("button", name=re.compile("周牧野")).click()
            await employee_page.get_by_role("heading", name="周牧野", level=3).wait_for()
            org_chart = employee_page.get_by_role("region", name="组织关系图")
            await org_chart.locator(".directory-chart-reports").get_by_role("button", name=re.compile("许星河")).click()
            await employee_page.get_by_role("heading", name="许星河", level=3).wait_for()

            await employee_page.get_by_role("button", name="申请休假").click()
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
            await capture_page(employee_page, artifacts_dir, "time-off-employee-pending.png")

            await select_member(manager_page, DEMO_EMPLOYEE_ID)
            await select_member(manager_page, DEMO_MANAGER_ID)
            await manager_page.get_by_role("button", name="休假与团队日历").click()
            await manager_page.get_by_role("button", name="Manager inbox").click()
            overlap_preview = manager_page.locator(".leave-inbox-card").filter(has_text="Smoke half-day request.")
            overlap_preview = overlap_preview.get_by_label("Approved overlapping absences")
            await overlap_preview.get_by_text("同团队已批准的重叠休假", exact=True).wait_for()
            await overlap_preview.get_by_text("周牧野", exact=True).wait_for()
            await overlap_preview.get_by_text("上午半天").wait_for()
            await manager_page.get_by_label("Decision note").fill("Coverage confirmed for the demo.")
            await capture_page(manager_page, artifacts_dir, "time-off-manager-overlap.png")
            async with manager_page.expect_response(
                lambda response: response.url.endswith(f"/leave-requests/{request['id']}/decision")
                and response.request.method == "POST"
                and response.status == 200
            ):
                await manager_page.get_by_role("button", name="批准").click()

            employee_rows = api_request(requests_url)
            approved = next(row for row in employee_rows if row["id"] == request["id"])
            assert approved["status"] == "approved", approved
            assert approved["dayPart"] == "am" and approved["durationDays"] == 0.5, approved

            await employee_page.get_by_role("button", name="New request").click()
            await employee_page.get_by_label("Start date").fill(start_date.isoformat())
            await employee_page.get_by_label("Leave duration").select_option("pm")
            await employee_page.get_by_label("Note").fill("Smoke afternoon decline request.")
            async with employee_page.expect_response(
                lambda response: response.url.endswith(f"{workspace_path}/leave-requests")
                and response.request.method == "POST"
                and response.status == 201
            ):
                await employee_page.get_by_role("button", name="提交申请").click()

            afternoon = next(
                row for row in api_request(requests_url)
                if row["startDate"] == start_date.isoformat()
                and row["dayPart"] == "pm"
                and row["status"] == "pending"
            )
            assert afternoon["durationDays"] == 0.5, afternoon

            await select_member(manager_page, DEMO_EMPLOYEE_ID)
            await select_member(manager_page, DEMO_MANAGER_ID)
            await manager_page.get_by_role("button", name="休假与团队日历").click()
            await manager_page.get_by_role("button", name="Manager inbox").click()
            afternoon_card = manager_page.locator(".leave-inbox-card").filter(
                has_text="Smoke afternoon decline request."
            )
            afternoon_overlap = afternoon_card.get_by_label("Approved overlapping absences")
            await afternoon_overlap.get_by_text("所选日期内没有同团队已批准的重叠休假。", exact=True).wait_for()
            await afternoon_card.get_by_label("Decision note").fill("Afternoon coverage is already committed.")
            async with manager_page.expect_response(
                lambda response: response.url.endswith(f"/leave-requests/{afternoon['id']}/decision")
                and response.request.method == "POST"
                and response.status == 200
            ):
                await afternoon_card.get_by_role("button", name="拒绝").click()

            declined = next(row for row in api_request(requests_url) if row["id"] == afternoon["id"])
            assert declined["status"] == "declined", declined
            assert declined["decisionNote"] == "Afternoon coverage is already committed.", declined

            await select_member(employee_page, DEMO_MANAGER_ID)
            await select_member(employee_page, DEMO_EMPLOYEE_ID)
            await employee_page.get_by_role("button", name="My requests").click()
            approved_row = employee_page.locator(".leave-request-row").filter(has_text="Smoke half-day request.")
            await approved_row.get_by_text("已批准", exact=True).wait_for()
            declined_row = employee_page.locator(".leave-request-row").filter(
                has_text="Smoke afternoon decline request."
            )
            await declined_row.get_by_text("已拒绝", exact=True).wait_for()
            await declined_row.get_by_text("Afternoon coverage is already committed.").wait_for()

            await manager_page.get_by_role("button", name="Team calendar", exact=True).click()
            await manager_page.get_by_label("Filter team calendar").select_option(request["departmentId"])
            await manager_page.get_by_role("button", name="下个月").click()
            await manager_page.locator(".leave-calendar-event").filter(has_text="许星河").first.wait_for()
            await manager_page.locator(".leave-calendar-event").filter(has_text="周牧野").first.wait_for()
            await manager_page.get_by_role("button", name="Date range availability").click()
            await manager_page.get_by_label("Availability start date").fill(start_date.isoformat())
            await manager_page.get_by_label("Availability end date").fill(end_date.isoformat())
            availability_rows = manager_page.locator(".leave-availability-table tbody tr")
            await availability_rows.nth(1).wait_for()
            if await availability_rows.count() != 2:
                raise RuntimeError("The filtered availability view should show both approved team absences")
            await capture_page(manager_page, artifacts_dir, "time-off-approved-availability.png")
            await manager_page.get_by_role("button", name="Team calendar", exact=True).click()
            if await manager_page.get_by_label("Filter team calendar").input_value() != request["departmentId"]:
                raise RuntimeError("Reopening the team calendar lost its selected department filter")
            await manager_page.locator(".leave-calendar-event").filter(has_text="许星河").first.wait_for()

            async with manager_page.expect_download() as download_info:
                await manager_page.get_by_role("button", name="Export team calendar").click()
            download = await download_info.value
            ics_path = await download.path()
            if not ics_path:
                raise RuntimeError("The browser did not save the team calendar ICS")
            calendar = Path(ics_path).read_text(encoding="utf-8")
            events = re.findall(r"BEGIN:VEVENT\r?\n(.*?)END:VEVENT", calendar, flags=re.DOTALL)
            event_by_uid = {
                match.group(1): block
                for block in events
                if (match := re.search(r"^UID:(.+)$", block, flags=re.MULTILINE))
            }
            expected_uids = {f"{seed['id']}@orgflow-studio", f"{request['id']}@orgflow-studio"}
            if set(event_by_uid) != expected_uids:
                raise RuntimeError(
                    "The filtered ICS should contain only the two approved team absences "
                    f"and exclude the declined request: {set(event_by_uid)}"
                )
            event = event_by_uid[f"{request['id']}@orgflow-studio"]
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
            if "Smoke half-day request." in calendar or "Smoke afternoon decline request." in calendar:
                raise RuntimeError("The downloaded team calendar exposed a private request note")

            await manager_page.get_by_role("button", name="Date range availability").click()
            await manager_page.get_by_label("Availability start date").fill(start_date.isoformat())
            await manager_page.get_by_label("Availability end date").fill(end_date.isoformat())
            availability_rows = manager_page.locator(".leave-availability-table tbody tr")
            await availability_rows.nth(1).wait_for()
            xu_rows = availability_rows.filter(has_text="许星河")
            if await xu_rows.count() != 1:
                raise RuntimeError("Availability should contain exactly one approved request for 许星河")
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
            if "Smoke half-day request." in csv_text or "Smoke afternoon decline request." in csv_text:
                raise RuntimeError("The exported availability CSV exposed a private request note")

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
            await manager_page.get_by_label("Filter team calendar").select_option(request["departmentId"])
            await manager_page.get_by_role("button", name="下个月").click()
            remaining_xu_events = await manager_page.locator(".leave-calendar-event").filter(has_text="许星河").count()
            remaining_zhou_events = await manager_page.locator(".leave-calendar-event").filter(has_text="周牧野").count()
            if remaining_xu_events != 0 or remaining_zhou_events != 1:
                raise RuntimeError(
                    "After cancellation only the seeded approved leave should remain "
                    f"(许星河={remaining_xu_events}, 周牧野={remaining_zhou_events})"
                )

            return calendar, {
                "approvedId": request["id"],
                "declinedId": afternoon["id"],
                "cancelledId": cancelled["id"],
                "seededOverlapId": seed["id"],
                "status": cancelled["status"],
            }
        except Exception:
            await capture_failure(employee_page, artifacts_dir, "time-off-failure-employee.png")
            await capture_failure(manager_page, artifacts_dir, "time-off-failure-manager.png")
            raise
        finally:
            await employee_context.close()
            await manager_context.close()
            await browser.close()


async def verify_persisted_history(frontend_url: str, artifacts_dir: Path | None = None) -> None:
    from playwright.async_api import async_playwright

    browser_path = Path(
        os.environ.get("PLAYWRIGHT_BROWSERS_PATH", ROOT / ".tmp" / "playwright-browsers")
    ).resolve()
    os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(browser_path)
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True, args=["--no-sandbox"])
        context = await browser.new_context()
        page = await context.new_page()
        page.set_default_timeout(60_000)
        page.set_default_navigation_timeout(60_000)
        try:
            await page.goto(frontend_url, wait_until="domcontentloaded")
            await page.locator(".app-shell").wait_for()
            await connect_as(page, DEMO_EMPLOYEE_ID)
            await page.get_by_role("button", name="休假与团队日历").click()
            await page.get_by_role("button", name="My requests").click()
            for note, status in (
                ("Smoke half-day request.", "已取消"),
                ("Smoke afternoon decline request.", "已拒绝"),
            ):
                row = page.locator(".leave-request-row").filter(has_text=note)
                await row.get_by_text(status, exact=True).wait_for()
                if await row.count() != 1:
                    raise RuntimeError(f"Persisted employee history did not contain one {status} row for {note}")
            await capture_page(page, artifacts_dir, "time-off-restarted-history.png")
        except Exception:
            await capture_failure(page, artifacts_dir, "time-off-failure-history.png")
            raise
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
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifacts-dir", type=Path, help="Keep real Chromium screenshots outside the temporary run directory.")
    args = parser.parse_args()
    artifacts_dir = args.artifacts_dir.resolve() if args.artifacts_dir is not None else None
    if artifacts_dir is not None:
        artifacts_dir.mkdir(parents=True, exist_ok=True)

    if not (ROOT / "node_modules" / "vite").is_dir():
        print("Run npm ci before the browser smoke test", file=sys.stderr)
        return 1

    temp_root = Path(os.environ.get("TMPDIR", ROOT / ".tmp"))
    temp_root.mkdir(parents=True, exist_ok=True)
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
        python_paths = [str(ROOT)]
        if env.get("PYTHONPATH"):
            python_paths.append(env["PYTHONPATH"])
        env["PYTHONPATH"] = os.pathsep.join(python_paths)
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

        calendar, request_ids = asyncio.run(run_browser_flow(web_url, api_port, artifacts_dir))

        stop(api_process)
        api_process = None
        with api_log.open("wb") as api_log_handle:
            api_process = subprocess.Popen(
                [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(api_port)],
                cwd=ROOT / "backend",
                env=env,
                stdout=api_log_handle,
                stderr=subprocess.STDOUT,
            )
        api_base = f"http://127.0.0.1:{api_port}/api"
        workspace_path = f"/workspaces/{DEMO_WORKSPACE_ID}"
        wait_for_server(f"{api_base}/health", api_process, api_log)
        history = api_request(f"{api_base}{workspace_path}/leave-requests?employeeId={DEMO_EMPLOYEE_ID}")
        history_by_id = {row["id"]: row for row in history}
        required_history = {
            request_ids["cancelledId"]: "cancelled",
            request_ids["declinedId"]: "declined",
        }
        for request_id, expected_status in required_history.items():
            if request_id not in history_by_id or history_by_id[request_id]["status"] != expected_status:
                raise RuntimeError(f"Request history did not persist after the API restart: {request_id}")
        persisted_approved = history_by_id[request_ids["cancelledId"]]
        persisted_declined = history_by_id[request_ids["declinedId"]]
        if persisted_approved["durationDays"] != 0.5 or persisted_approved["dayPart"] != "am":
            raise RuntimeError("The approved half-day details did not persist through cancellation and restart")
        if persisted_approved["managerId"] != DEMO_MANAGER_ID or persisted_approved["decisionNote"] != "Coverage confirmed for the demo.":
            raise RuntimeError("The approval decision history did not persist after the API restart")
        if persisted_declined["decisionNote"] != "Afternoon coverage is already committed.":
            raise RuntimeError("The declined decision note did not persist after the API restart")
        public_calendar = api_request(f"{api_base}{workspace_path}/leave-requests")
        if [row["id"] for row in public_calendar] != [request_ids["seededOverlapId"]]:
            raise RuntimeError("Only the remaining approved teammate absence should appear on the public calendar")
        asyncio.run(verify_persisted_history(web_url, artifacts_dir))

        if f"UID:{request_ids['approvedId']}@orgflow-studio" not in calendar:
            raise RuntimeError("The downloaded ICS lost the approved half-day event after inspection")
        print(
            "Verified real profile-to-manager navigation, AM/PM half-day behavior, approval overlap review, "
            "decline, cancellation, and employee history after an API restart."
        )
        print("The filtered ICS contained only the approved team events; ICS and CSV contained no request notes.")
        print(
            f"Request IDs: approved then cancelled={request_ids['approvedId']}, "
            f"declined={request_ids['declinedId']}, seeded overlap={request_ids['seededOverlapId']}."
        )
        matching_event = next(
            block for block in re.findall(r"BEGIN:VEVENT\r?\n(.*?)END:VEVENT", calendar, flags=re.DOTALL)
            if f"UID:{request_ids['approvedId']}@orgflow-studio" in block
        )
        print("Inspected approved half-day ICS event:")
        print("\n".join(
            line for line in matching_event.splitlines()
            if line.startswith(("UID:", "DTSTART", "DTEND", "SUMMARY:", "X-ORGFlow-DAYPART:"))
        ))
        return 0
    except Exception as exc:  # noqa: BLE001 - report browser and startup failures as a smoke-test result
        print(f"Team time-off browser smoke failed: {exc}", file=sys.stderr)
        traceback.print_exc()
        return 1
    finally:
        stop(web_process)
        stop(api_process)
        tempfile.tempdir = old_tempdir
        shutil.rmtree(run_dir, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
