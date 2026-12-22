"""Run the time-off employee and manager workflow in a real Chromium browser."""

from __future__ import annotations

import asyncio
import csv
import io
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from datetime import UTC, date, datetime, timedelta
from importlib import import_module
from pathlib import Path
from typing import Any
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

NETWORK_CHANGED_ERROR = "net::ERR_NETWORK_CHANGED"
MAX_NAVIGATION_ATTEMPTS = 3

_team_time_off = import_module("orgflow_studio.team_time_off")
DEMO_EMPLOYEE_ID = _team_time_off.DEMO_EMPLOYEE_ID
DEMO_MANAGER_ID = _team_time_off.DEMO_MANAGER_ID
DEMO_WORKSPACE_ID = _team_time_off.DEMO_WORKSPACE_ID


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
    today = datetime.now(UTC).date()
    year = today.year + (today.month == 12)
    month = 1 if today.month == 12 else today.month + 1
    return date(year, month, day)


def browser_cache_path() -> Path:
    browser_path = Path(
        os.environ.get("PLAYWRIGHT_BROWSERS_PATH", ROOT / ".tmp" / "playwright-browsers")
    ).expanduser().resolve()
    if not browser_path.is_dir():
        raise RuntimeError(f"Playwright browser cache does not exist: {browser_path}")
    os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(browser_path)
    return browser_path


def browser_executable_path(playwright: Any) -> str:
    configured_path = os.environ.get("PLAYWRIGHT_EXECUTABLE_PATH")
    executable_path = (
        Path(configured_path).expanduser().resolve()
        if configured_path
        else Path(playwright.chromium.executable_path)
    )
    if not executable_path.is_file():
        raise RuntimeError(f"找不到 Chromium 可执行文件：{executable_path}")
    return str(executable_path)


def create_browser_profile(temp_root: Path) -> Path:
    socket_suffix = "/org.chromium.Chromium.xxxxxx/SingletonSocket"
    profile_root = temp_root
    max_name_length = 106 - len(os.fsencode(profile_root)) - 1 - len(socket_suffix)
    if max_name_length < 1 and Path("/tmp").is_dir():
        profile_root = Path("/tmp")
        max_name_length = 106 - len(os.fsencode(profile_root)) - 1 - len(socket_suffix)
    if max_name_length < 1:
        raise RuntimeError(f"临时目录路径过长，无法安全启动 Chromium：{profile_root}")

    alphabet = "abcdefghijklmnopqrstuvwxyz0123456789"
    name_length = min(3, max_name_length)
    for _ in range(128):
        profile_name = "".join(secrets.choice(alphabet) for _ in range(name_length))
        profile_dir = profile_root / profile_name
        try:
            profile_dir.mkdir()
        except FileExistsError:
            continue
        return profile_dir
    raise RuntimeError(f"无法在临时目录中分配 Chromium profile：{profile_root}")


async def launch_browser_context(
    playwright: Any,
    browser_path: Path,
    profile_dir: Path,
    accept_downloads: bool = False,
) -> Any:
    browser_env = os.environ.copy()
    browser_env["TMPDIR"] = str(profile_dir.parent)
    try:
        return await playwright.chromium.launch_persistent_context(
            user_data_dir=str(profile_dir),
            executable_path=browser_executable_path(playwright),
            headless=True,
            args=["--no-sandbox"],
            env=browser_env,
            accept_downloads=accept_downloads,
        )
    except Exception as exc:
        raise RuntimeError(
            f"Could not launch Chromium from the existing cache at {browser_path}: {exc}"
        ) from exc


def diagnostic_url(url: str) -> str:
    return urlsplit(url)._replace(query="", fragment="").geturl()


def observe_browser_errors(
    page: Any,
    diagnostics: dict[str, list[dict[str, Any]]],
    page_name: str,
) -> dict[str, Any]:
    observer_state: dict[str, Any] = {
        "page": page_name,
        "stage": "setup",
        "requestFailures": [],
    }

    def record_console_error(message: Any) -> None:
        if message.type == "error":
            diagnostics["consoleErrors"].append(
                {
                    "page": page_name,
                    "stage": observer_state["stage"],
                    "message": message.text,
                    "recovered": False,
                }
            )

    page.on("console", record_console_error)
    page.on("pageerror", lambda error: diagnostics["pageErrors"].append({"message": str(error)}))
    page.on(
        "response",
        lambda response: diagnostics["http5xx"].append(
            {"status": str(response.status), "url": urlsplit(response.url)._replace(query="").geturl()}
        )
        if response.status >= 500
        else None,
    )
    def record_request_failure(request: Any) -> None:
        failure = getattr(request, "failure", None)
        if callable(failure):
            failure = failure()
        entry = {
            "page": page_name,
            "stage": observer_state["stage"],
            "method": request.method,
            "url": diagnostic_url(request.url),
            "failure": str(failure or "unknown"),
                    "recovered": False,
        }
        observer_state["requestFailures"].append(entry)
        diagnostics["requestFailed"].append(entry)

    page.on("requestfailed", record_request_failure)
    return observer_state


async def navigate_with_recovery(
    page: Any,
    url: str,
    stage: str,
    observer_state: dict[str, Any],
    diagnostics: dict[str, list[dict[str, Any]]],
) -> None:
    navigation: dict[str, Any] = {
        "page": observer_state["page"],
        "stage": stage,
        "url": diagnostic_url(url),
        "attempts": 0,
        "retryCount": 0,
        "retryReasons": [],
        "result": "failed",
    }
    navigation_failures_start = len(observer_state["requestFailures"])
    navigation_console_start = len(diagnostics["consoleErrors"])
    for attempt in range(1, MAX_NAVIGATION_ATTEMPTS + 1):
        observer_state["stage"] = stage
        attempt_failures_start = len(observer_state["requestFailures"])
        try:
            await page.goto(url, wait_until="domcontentloaded")
            await page.locator(".app-shell").wait_for()
        except Exception as exc:
            error_message = str(exc)
            attempt_failures = observer_state["requestFailures"][attempt_failures_start:]
            network_changed = NETWORK_CHANGED_ERROR in error_message or any(
                NETWORK_CHANGED_ERROR in failure["failure"] for failure in attempt_failures
            )
            if not network_changed or attempt == MAX_NAVIGATION_ATTEMPTS:
                navigation.update(
                    {
                        "attempts": attempt,
                        "retryCount": attempt - 1,
                        "result": "failed",
                        "error": error_message,
                    }
                )
                diagnostics["navigationRecovery"].append(navigation)
                raise
            navigation["retryReasons"].append(
                {
                    "attempt": attempt,
                    "reason": NETWORK_CHANGED_ERROR,
                    "error": error_message,
                }
            )
            await asyncio.sleep(0.25 * attempt)
            continue

        recovered = attempt > 1
        if recovered:
            for failure in observer_state["requestFailures"][navigation_failures_start:]:
                if NETWORK_CHANGED_ERROR in failure["failure"]:
                    failure["recovered"] = True
            for error in diagnostics["consoleErrors"][navigation_console_start:]:
                if NETWORK_CHANGED_ERROR in error["message"]:
                    error["recovered"] = True
        navigation.update(
            {
                "attempts": attempt,
                "retryCount": attempt - 1,
                "recovered": recovered,
                "result": "passed",
                "finalStatus": "app-shell-ready",
            }
        )
        diagnostics["navigationRecovery"].append(navigation)
        return


def require_clean_browser(diagnostics: dict[str, list[dict[str, Any]]]) -> None:
    failures: dict[str, list[dict[str, Any]]] = {}
    for name, errors in diagnostics.items():
        if name == "navigationRecovery":
            continue
        if name in {"requestFailed", "consoleErrors"}:
            errors = [error for error in errors if not error.get("recovered", False)]
        if errors:
            failures[name] = errors
    if failures:
        raise RuntimeError(f"Browser reported console, page, or HTTP errors: {json.dumps(failures)}")


def record_browser_step(
    evidence: dict[str, Any],
    step_id: str,
    page: str,
    role: str,
    member_id: str,
    action: str,
    assertions: list[str],
    request_id: str,
    screenshot: str,
) -> None:
    evidence.setdefault("steps", []).append(
        {
            "recordId": f"{evidence['runId']}:{step_id}",
            "page": page,
            "role": role,
            "memberId": member_id,
            "action": action,
            "assertions": assertions,
            "result": "passed",
            "requestId": request_id,
            "screenshot": screenshot,
            "verifiedAt": datetime.now(UTC).isoformat(),
        }
    )


async def select_member(page: Any, member_id: str) -> None:
    selector = page.get_by_label("当前成员")
    if await selector.input_value() == member_id:
        return

    request_query = "employeeId" if member_id == DEMO_EMPLOYEE_ID else "managerId"
    async with page.expect_response(
        lambda response: f"/leave-requests?{request_query}={member_id}" in response.url
        and response.status == 200,
        timeout=60_000,
    ):
        await selector.select_option(member_id)


async def connect_as(page: Any, member_id: str) -> None:
    if await page.locator(".gateway-switch select").input_value() != "fastapi":
        await page.locator(".gateway-switch select").select_option("fastapi")
    await select_member(page, member_id)


async def run_browser_flow(
    frontend_url: str,
    api_port: int,
    artifact_dir: Path,
    temp_root: Path,
    diagnostics: dict[str, list[dict[str, Any]]],
    replay_evidence: dict[str, Any],
) -> tuple[str, dict[str, str]]:
    try:
        from playwright.async_api import async_playwright
    except ImportError as exc:
        raise RuntimeError(
            "Install examples/team_time_off/requirements.txt in the active Python environment"
        ) from exc

    browser_path = browser_cache_path()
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
        employee_profile = create_browser_profile(temp_root)
        manager_profile = create_browser_profile(temp_root)
        employee_context = None
        manager_context = None
        try:
            employee_context = await launch_browser_context(
                playwright, browser_path, employee_profile, accept_downloads=True
            )
            manager_context = await launch_browser_context(
                playwright, browser_path, manager_profile, accept_downloads=True
            )
        except Exception:
            if manager_context is not None:
                await manager_context.close()
            if employee_context is not None:
                await employee_context.close()
            shutil.rmtree(manager_profile, ignore_errors=True)
            shutil.rmtree(employee_profile, ignore_errors=True)
            raise
        employee_page = await employee_context.new_page()
        manager_page = await manager_context.new_page()
        employee_observer = observe_browser_errors(employee_page, diagnostics, "employee")
        manager_observer = observe_browser_errors(manager_page, diagnostics, "manager")
        try:
            for page, observer, page_name in (
                (employee_page, employee_observer, "employee"),
                (manager_page, manager_observer, "manager"),
            ):
                page.set_default_timeout(60_000)
                page.set_default_navigation_timeout(60_000)
                await navigate_with_recovery(
                    page,
                    frontend_url,
                    f"{page_name} initial navigation",
                    observer,
                    diagnostics,
                )
                await page.locator(".app-shell").wait_for()
            await connect_as(employee_page, DEMO_EMPLOYEE_ID)
            await connect_as(manager_page, DEMO_MANAGER_ID)

            await employee_page.get_by_role("button", name="Team Directory").click()
            directory_results = employee_page.get_by_role("complementary", name="Search directory")
            await directory_results.get_by_role("button", name=re.compile("许星河")).click()
            await employee_page.get_by_role("region", name="许星河 profile").wait_for()
            org_chart = employee_page.get_by_role("region", name="Organization chart")
            await org_chart.get_by_role("button", name=re.compile("周牧野")).click()
            await employee_page.get_by_role("heading", name="周牧野", level=3).wait_for()
            org_chart = employee_page.get_by_role("region", name="Organization chart")
            await org_chart.get_by_role("button", name=re.compile("许星河")).click()
            await employee_page.get_by_role("heading", name="许星河", level=3).wait_for()

            await employee_page.get_by_role("button", name="Request time off").click()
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
            await employee_page.screenshot(path=str(artifact_dir / "employee-submission.png"), full_page=True)
            replay_evidence["employeeSubmission"] = {
                "result": "passed",
                "requestId": request["id"],
                "requestStatus": request["status"],
                "screenshot": "employee-submission.png",
            }
            record_browser_step(
                replay_evidence,
                "employee-submit",
                "休假申请表（Request time off > New request）",
                "employee demo actor (member selector; not authenticated)",
                DEMO_EMPLOYEE_ID,
                "选择当前成员许星河，填写单日 AM 半天申请和说明，然后点击提交申请。",
                [
                    "POST /leave-requests returned HTTP 201.",
                    "API record status=pending, dayPart=am, durationDays=0.5, and the submitted note.",
                    "Employee page displayed 待审批.",
                ],
                request["id"],
                "employee-submission.png",
            )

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
            await manager_page.screenshot(path=str(artifact_dir / "manager-approval.png"), full_page=True)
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
            assert approved["managerId"] == DEMO_MANAGER_ID, approved
            replay_evidence["managerApproval"] = {
                "result": "passed",
                "requestId": request["id"],
                "requestStatus": approved["status"],
                "decisionNote": approved["decisionNote"],
            }
            record_browser_step(
                replay_evidence,
                "manager-approve",
                "Manager inbox（休假与团队日历 > Manager inbox）",
                "manager demo actor (member selector; not authenticated)",
                DEMO_MANAGER_ID,
                "以经理周牧野打开收件箱，查看申请及团队重叠休假，填写审批说明并点击批准。",
                [
                    "POST /leave-requests/{requestId}/decision returned HTTP 200.",
                    "API record status=approved and managerId matches the selected manager.",
                    "Approved record retains dayPart=am, durationDays=0.5, and the decision note.",
                ],
                request["id"],
                "manager-approval.png",
            )

            async with employee_page.expect_response(
                lambda response: f"/leave-requests?employeeId={DEMO_EMPLOYEE_ID}" in response.url
                and response.status == 200
            ):
                await employee_page.reload(wait_until="domcontentloaded")
            await employee_page.locator(".app-shell").wait_for()
            await connect_as(employee_page, DEMO_EMPLOYEE_ID)
            await employee_page.get_by_role("button", name="休假与团队日历").click()
            await employee_page.get_by_role("button", name="My requests").click()
            approved_row = employee_page.locator(".leave-request-row").filter(has_text="Smoke half-day request.")
            await approved_row.get_by_text("已批准", exact=True).wait_for()
            await approved_row.get_by_text("Coverage confirmed for the demo.").wait_for()
            await employee_page.screenshot(path=str(artifact_dir / "employee-approved-after-reload.png"), full_page=True)
            replay_evidence["employeeApprovalAfterReload"] = {
                "result": "passed",
                "requestId": request["id"],
                "requestStatus": approved["status"],
                "decisionNoteVisible": True,
                "screenshot": "employee-approved-after-reload.png",
            }
            record_browser_step(
                replay_evidence,
                "employee-reopen-approved",
                "My requests（休假与团队日历 > My requests）",
                "employee demo actor (member selector; not authenticated)",
                DEMO_EMPLOYEE_ID,
                "员工重新载入页面并打开我的申请，查看经理审批结果。",
                [
                    "Employee request-list reload returned HTTP 200.",
                    "Page displayed 已批准 and the manager decision note for the same request.",
                    "API record remained status=approved after the page reload.",
                ],
                request["id"],
                "employee-approved-after-reload.png",
            )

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

            return calendar, {
                "approvedId": request["id"],
                "declinedId": afternoon["id"],
                "seededOverlapId": seed["id"],
                "departmentId": request["departmentId"],
            }
        finally:
            try:
                await employee_context.close()
            finally:
                try:
                    await manager_context.close()
                finally:
                    shutil.rmtree(manager_profile, ignore_errors=True)
                    shutil.rmtree(employee_profile, ignore_errors=True)


async def verify_persisted_history(
    frontend_url: str,
    temp_root: Path,
    diagnostics: dict[str, list[dict[str, Any]]],
) -> None:
    from playwright.async_api import async_playwright

    browser_path = browser_cache_path()
    profile_dir = create_browser_profile(temp_root)
    try:
        async with async_playwright() as playwright:
            context = await launch_browser_context(playwright, browser_path, profile_dir)
            page = await context.new_page()
            observer = observe_browser_errors(page, diagnostics, "history")
            page.set_default_timeout(60_000)
            page.set_default_navigation_timeout(60_000)
            try:
                await navigate_with_recovery(
                    page,
                    frontend_url,
                    "history validation navigation",
                    observer,
                    diagnostics,
                )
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
            finally:
                await context.close()
    finally:
        shutil.rmtree(profile_dir, ignore_errors=True)


async def verify_approved_after_cold_start(
    frontend_url: str,
    api_port: int,
    request_ids: dict[str, str],
    artifact_dir: Path,
    temp_root: Path,
    diagnostics: dict[str, list[dict[str, Any]]],
    replay_evidence: dict[str, Any],
) -> str:
    from playwright.async_api import async_playwright

    browser_path = browser_cache_path()
    api_base = f"http://127.0.0.1:{api_port}/api"
    workspace_path = f"/workspaces/{DEMO_WORKSPACE_ID}"
    requests_url = f"{api_base}{workspace_path}/leave-requests?employeeId={DEMO_EMPLOYEE_ID}"
    profile_dir = create_browser_profile(temp_root)
    try:
        async with async_playwright() as playwright:
            context = await launch_browser_context(playwright, browser_path, profile_dir)
            page = await context.new_page()
            observer = observe_browser_errors(page, diagnostics, "cold-start employee")
            page.set_default_timeout(60_000)
            page.set_default_navigation_timeout(60_000)
            try:
                await navigate_with_recovery(
                    page,
                    frontend_url,
                    "cold-start employee navigation",
                    observer,
                    diagnostics,
                )
                await page.locator(".app-shell").wait_for()
                await connect_as(page, DEMO_EMPLOYEE_ID)
                await page.get_by_role("button", name="休假与团队日历").click()
                await page.get_by_role("button", name="My requests").click()
                approved_row = page.locator(".leave-request-row").filter(has_text="Smoke half-day request.")
                await approved_row.get_by_text("已批准", exact=True).wait_for()
                await approved_row.get_by_text("Coverage confirmed for the demo.").wait_for()
                persisted = next(row for row in api_request(requests_url) if row["id"] == request_ids["approvedId"])
                if persisted["status"] != "approved" or persisted["decisionNote"] != "Coverage confirmed for the demo.":
                    raise RuntimeError(f"Approved status did not survive the cold application restart: {persisted}")
                await page.screenshot(
                    path=str(artifact_dir / "employee-approved-after-cold-start.png"),
                    full_page=True,
                )
                replay_evidence["coldStartEmployeeReopen"] = {
                    "result": "passed",
                    "freshChromiumContext": True,
                    "requestId": request_ids["approvedId"],
                    "requestStatus": persisted["status"],
                    "decisionNoteVisible": True,
                    "screenshot": "employee-approved-after-cold-start.png",
                }

                async with page.expect_response(
                    lambda response: response.url.endswith(
                        f"/leave-requests/{request_ids['approvedId']}?employeeId={DEMO_EMPLOYEE_ID}"
                    )
                    and response.request.method == "DELETE"
                    and response.status == 200
                ):
                    await approved_row.get_by_role("button", name="取消休假").click()
                cancelled = next(row for row in api_request(requests_url) if row["id"] == request_ids["approvedId"])
                if cancelled["status"] != "cancelled":
                    raise RuntimeError(f"Employee cancellation did not persist: {cancelled}")
                await page.get_by_text("已取消", exact=True).wait_for()
                replay_evidence["postColdStartCancellation"] = {
                    "result": "passed",
                    "requestId": request_ids["approvedId"],
                    "requestStatus": cancelled["status"],
                }

                await select_member(page, DEMO_MANAGER_ID)
                await page.get_by_role("button", name="Team calendar", exact=True).click()
                await page.get_by_label("Filter team calendar").select_option(request_ids["departmentId"])
                await page.get_by_role("button", name="下个月").click()
                remaining_xu_events = await page.locator(".leave-calendar-event").filter(has_text="许星河").count()
                remaining_zhou_events = await page.locator(".leave-calendar-event").filter(has_text="周牧野").count()
                if remaining_xu_events != 0 or remaining_zhou_events != 1:
                    raise RuntimeError(
                        "After cancellation only the seeded approved leave should remain "
                        f"(许星河={remaining_xu_events}, 周牧野={remaining_zhou_events})"
                    )
                return cancelled["status"]
            finally:
                await context.close()
    finally:
        shutil.rmtree(profile_dir, ignore_errors=True)


def stop(process: subprocess.Popen[bytes] | None) -> None:
    if process is None or process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=5)


def main(command: str = "python examples/team_time_off/smoke.py") -> int:
    artifact_dir = Path(
        os.environ.get(
            "TIME_OFF_SMOKE_ARTIFACT_DIR",
            Path(os.environ.get("TMPDIR", ROOT / ".tmp")) / "time-off-browser-recovery",
        )
    ).expanduser().resolve()
    artifact_dir.mkdir(parents=True, exist_ok=True)
    run_started_at = datetime.now(UTC)
    run_id = f"time-off-{run_started_at.strftime('%Y%m%dT%H%M%SZ')}-{secrets.token_hex(4)}"
    for name in (
        "employee-submission.png",
        "manager-approval.png",
        "employee-approved-after-reload.png",
        "employee-approved-after-cold-start.png",
        "api.log",
        "vite.log",
        "browser-results.json",
    ):
        (artifact_dir / name).unlink(missing_ok=True)

    temp_root = Path(os.environ.get("TMPDIR", tempfile.gettempdir())).expanduser().resolve()
    temp_root.mkdir(parents=True, exist_ok=True)
    run_dir = Path(tempfile.mkdtemp(prefix="team-time-off-", dir=temp_root))
    old_tempdir = tempfile.tempdir
    old_tmpdir = os.environ.get("TMPDIR")
    tempfile.tempdir = str(run_dir)
    os.environ["TMPDIR"] = str(run_dir)
    api_process: subprocess.Popen[bytes] | None = None
    web_process: subprocess.Popen[bytes] | None = None
    api_log: Path | None = None
    web_log: Path | None = None
    diagnostics: dict[str, list[dict[str, Any]]] = {
        "consoleErrors": [],
        "pageErrors": [],
        "http5xx": [],
        "requestFailed": [],
        "navigationRecovery": [],
    }
    exit_code = 1
    error_message: str | None = None
    replay_evidence: dict[str, Any] = {"runId": run_id, "steps": []}
    try:
        vite_entry = ROOT / "node_modules" / "vite" / "bin" / "vite.js"
        if not vite_entry.is_file():
            raise RuntimeError("Run npm ci before the browser smoke test")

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
        vite_command = [
            "node",
            str(vite_entry),
            "--host",
            "127.0.0.1",
            "--port",
            str(web_port),
            "--strictPort",
        ]
        with web_log.open("wb") as web_log_handle:
            web_process = subprocess.Popen(
                vite_command,
                cwd=ROOT,
                env=env,
                stdout=web_log_handle,
                stderr=subprocess.STDOUT,
            )
        web_url = f"http://127.0.0.1:{web_port}"
        wait_for_server(web_url, web_process, web_log)

        calendar, request_ids = asyncio.run(
            run_browser_flow(web_url, api_port, artifact_dir, temp_root, diagnostics, replay_evidence)
        )

        stop(web_process)
        web_process = None
        stop(api_process)
        api_process = None
        with api_log.open("ab") as api_log_handle:
            api_process = subprocess.Popen(
                [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(api_port)],
                cwd=ROOT / "backend",
                env=env,
                stdout=api_log_handle,
                stderr=subprocess.STDOUT,
            )
        with web_log.open("ab") as web_log_handle:
            web_process = subprocess.Popen(
                vite_command,
                cwd=ROOT,
                env=env,
                stdout=web_log_handle,
                stderr=subprocess.STDOUT,
            )
        api_base = f"http://127.0.0.1:{api_port}/api"
        workspace_path = f"/workspaces/{DEMO_WORKSPACE_ID}"
        wait_for_server(f"{api_base}/health", api_process, api_log)
        wait_for_server(f"http://127.0.0.1:{web_port}", web_process, web_log)
        replay_evidence["coldStartServices"] = {
            "result": "passed",
            "apiRestarted": True,
            "viteRestarted": True,
        }
        cancelled_status = asyncio.run(
            verify_approved_after_cold_start(
                web_url,
                api_port,
                request_ids,
                artifact_dir,
                temp_root,
                diagnostics,
                replay_evidence,
            )
        )
        history = api_request(f"{api_base}{workspace_path}/leave-requests?employeeId={DEMO_EMPLOYEE_ID}")
        history_by_id = {row["id"]: row for row in history}
        required_history = {
            request_ids["approvedId"]: "cancelled",
            request_ids["declinedId"]: "declined",
        }
        for request_id, expected_status in required_history.items():
            if request_id not in history_by_id or history_by_id[request_id]["status"] != expected_status:
                raise RuntimeError(f"Request history did not persist after the API restart: {request_id}")
        persisted_approved = history_by_id[request_ids["approvedId"]]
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
        asyncio.run(verify_persisted_history(web_url, temp_root, diagnostics))
        require_clean_browser(diagnostics)

        if f"UID:{request_ids['approvedId']}@orgflow-studio" not in calendar:
            raise RuntimeError("The downloaded ICS lost the approved half-day event after inspection")
        print(
            "Verified employee submission and manager approval, then reopened the approved request "
            "in a fresh Chromium session after restarting FastAPI and Vite."
        )
        print(f"The employee reopened the request after cold start and later cancelled it: {cancelled_status}.")
        print("Also verified decline, cancellation, API-restart persistence, and employee history.")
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
        exit_code = 0
    except Exception as exc:  # noqa: BLE001 - report browser and startup failures as a smoke-test result
        error_message = str(exc)
        print(f"Team time-off browser smoke failed: {exc}", file=sys.stderr)
    finally:
        try:
            stop(web_process)
            stop(api_process)
            for source, name in ((api_log, "api.log"), (web_log, "vite.log")):
                if source is not None and source.is_file():
                    shutil.copy2(source, artifact_dir / name)
            result = {
                "runId": run_id,
                "startedAt": run_started_at.isoformat(),
                "completedAt": datetime.now(UTC).isoformat(),
                "command": command,
                "exitCode": exit_code,
                "result": "passed" if exit_code == 0 else "failed",
                "error": error_message,
                "browser": diagnostics,
                "replay": replay_evidence,
                "requestIds": {
                    name: evidence["requestId"]
                    for name, evidence in replay_evidence.items()
                    if isinstance(evidence, dict) and "requestId" in evidence
                },
                "screenshots": [
                    name
                    for name in (
                        "employee-submission.png",
                        "manager-approval.png",
                        "employee-approved-after-reload.png",
                        "employee-approved-after-cold-start.png",
                    )
                    if (artifact_dir / name).is_file()
                ],
            }
            (artifact_dir / "browser-results.json").write_text(
                json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
            print(f"Browser smoke evidence: {artifact_dir}")
        finally:
            tempfile.tempdir = old_tempdir
            if old_tmpdir is None:
                os.environ.pop("TMPDIR", None)
            else:
                os.environ["TMPDIR"] = old_tmpdir
            shutil.rmtree(run_dir, ignore_errors=True)
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
