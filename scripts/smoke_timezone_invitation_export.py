"""Verify persisted timezone profiles, confirmed meetings, and ICS re-exports in Chromium."""

from __future__ import annotations

import argparse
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
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.error import URLError
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
WORKSPACE_ID = "ws_nebula"
ACTOR_ID = "mem_lin"
ATTENDEES = (
    ("mem_lin", "林知夏", "Asia/Shanghai", "lin.zhixia@nebula.example"),
    ("mem_xu", "许星河", "Asia/Kolkata", "xu.xinghe@nebula.example"),
    ("mem_zhou", "周牧野", "Europe/London", "zhou.muye@nebula.example"),
)
PRE_DST_DATE = "2027-03-27"
POST_DST_DATE = "2027-03-28"
FALL_DST_DATE = "2027-10-31"
DESCRIPTION = "跨时区发布评审，确认时间；保留中文与反斜线 \\。\n第二行议程。"
LOCATION = "线上会议，研发组；Room \\ A"
NOTES = "请携带发布清单。\n评审结论，负责人；后续跟进。"


def free_port() -> int:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return int(listener.getsockname()[1])


def api_request(url: str, method: str = "GET", payload: dict[str, Any] | None = None) -> Any:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
    headers = {"Content-Type": "application/json"} if body is not None else {}
    with urlopen(Request(url, data=body, headers=headers, method=method), timeout=20) as response:
        raw = response.read().decode("utf-8")
        return json.loads(raw) if response.headers.get_content_type() == "application/json" else raw


def wait_for_server(url: str, process: subprocess.Popen[bytes], log_path: Path) -> None:
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        if process.poll() is not None:
            break
        try:
            with urlopen(url, timeout=2):
                return
        except (OSError, URLError):
            time.sleep(0.25)
    raise RuntimeError(f"服务启动失败 {url}\n{log_path.read_text(errors='replace')}")


def stop_process(process: subprocess.Popen[bytes]) -> None:
    try:
        os.killpg(process.pid, signal.SIGTERM)
    except ProcessLookupError:
        return
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        os.killpg(process.pid, signal.SIGKILL)
        process.wait(timeout=5)


def utc_datetime(value: str) -> datetime:
    instant = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if instant.tzinfo is None:
        raise RuntimeError(f"会议时间缺少 UTC 偏移 {value!r}")
    return instant.astimezone(timezone.utc)


def unescape_ics_text(value: str) -> str:
    replacements = {"n": "\n", "N": "\n", "\\": "\\", ",": ",", ";": ";"}
    return re.sub(r"\\([nN\\,;])", lambda match: replacements[match[1]], value)


def calendar_properties(calendar: str) -> dict[str, list[tuple[str, str]]]:
    if not calendar.startswith("BEGIN:VCALENDAR\r\n") or not calendar.endswith("END:VCALENDAR\r\n"):
        raise RuntimeError("ICS 缺少完整 VCALENDAR 或 CRLF 边界")
    if "\n" in calendar.replace("\r\n", "") or "\r" in calendar.replace("\r\n", ""):
        raise RuntimeError("ICS 使用了非 CRLF 换行")
    if any(len(line.encode("utf-8")) > 75 for line in calendar.split("\r\n")):
        raise RuntimeError("ICS 折行超过 75 UTF-8 字节")
    unfolded = re.sub(r"\r\n[ \t]", "", calendar)
    lines = unfolded.split("\r\n")
    if lines.count("BEGIN:VEVENT") != 1 or lines.count("END:VEVENT") != 1:
        raise RuntimeError("ICS 必须包含一个完整 VEVENT")
    properties: dict[str, list[tuple[str, str]]] = {}
    for line in lines:
        header, separator, value = line.partition(":")
        if separator:
            properties.setdefault(header.split(";", 1)[0].upper(), []).append((header, value))
    return properties


def single_property(properties: dict[str, list[tuple[str, str]]], name: str) -> tuple[str, str]:
    values = properties.get(name, [])
    if len(values) != 1 or not values[0][1]:
        raise RuntimeError(f"ICS 必须包含一个非空 {name}，实际 {values!r}")
    return values[0]


def local_time_label(instant: datetime, time_zone: str) -> str:
    local = instant.astimezone(ZoneInfo(time_zone))
    offset = local.strftime("%z")
    return f"{local:%Y-%m-%d %H:%M} (UTC{offset[:3]}:{offset[3:]})"


def validate_invitation(calendar: str, meeting: dict[str, Any], expected_uid: str | None = None) -> str:
    properties = calendar_properties(calendar)
    if single_property(properties, "VERSION")[1] != "2.0":
        raise RuntimeError("ICS VERSION 必须为 2.0")
    if single_property(properties, "METHOD")[1] != "REQUEST":
        raise RuntimeError("ICS METHOD 必须为 REQUEST")
    uid = single_property(properties, "UID")[1]
    stable_uid = expected_uid or f"{meeting['workspaceId']}.{meeting['id']}@orgflow-studio"
    if uid != stable_uid:
        raise RuntimeError(f"ICS UID 不稳定 {uid!r}，预期 {stable_uid!r}")
    for name, field in (("DTSTART", "startUtc"), ("DTEND", "endUtc")):
        header, actual = single_property(properties, name)
        expected = utc_datetime(meeting[field]).strftime("%Y%m%dT%H%M%SZ")
        if header != name or actual != expected:
            raise RuntimeError(f"ICS {name} 未保留 UTC 时间 {actual!r}，预期 {expected!r}")
    utc_datetime(datetime.strptime(single_property(properties, "DTSTAMP")[1], "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc).isoformat())
    for name in ("X-WR-TIMEZONE", "X-ORGFLOW-ORGANIZER-TIMEZONE"):
        if single_property(properties, name)[1] != meeting["organizerTimeZone"]:
            raise RuntimeError(f"ICS {name} 遗失组织者 IANA 时区")
    if unescape_ics_text(single_property(properties, "SUMMARY")[1]) != meeting["title"]:
        raise RuntimeError("ICS SUMMARY 与已保存的会议详情不一致")
    if meeting.get("location"):
        if unescape_ics_text(single_property(properties, "LOCATION")[1]) != meeting["location"]:
            raise RuntimeError("ICS LOCATION 与已保存的会议详情不一致")
    elif properties.get("LOCATION"):
        raise RuntimeError("ICS 不应包含未保存的 LOCATION")
    organizer_header, organizer_value = single_property(properties, "ORGANIZER")
    if organizer_value != f"mailto:{meeting['organizer']['email']}" or meeting["organizer"]["name"] not in organizer_header:
        raise RuntimeError("ICS 组织者与已保存的会议不一致")
    attendee_properties = properties.get("ATTENDEE", [])
    expected_addresses = Counter(f"mailto:{attendee['email']}" for attendee in meeting["attendees"])
    if Counter(value for _, value in attendee_properties) != expected_addresses:
        raise RuntimeError("ICS 参与者邮箱与已保存的会议不一致")
    description = unescape_ics_text(single_property(properties, "DESCRIPTION")[1])
    for field in ("description", "notes"):
        if meeting[field] and meeting[field] not in description:
            raise RuntimeError(f"ICS DESCRIPTION 遗失已保存的 {field}")
    start = utc_datetime(meeting["startUtc"])
    end = utc_datetime(meeting["endUtc"])
    for attendee in meeting["attendees"]:
        attendee_header = next(header for header, value in attendee_properties if value == f"mailto:{attendee['email']}")
        if attendee["name"] not in attendee_header:
            raise RuntimeError(f"ICS 参与者遗失姓名 {attendee['name']}")
        line = next((line for line in description.splitlines() if f"<{attendee['email']}>" in line), "")
        expected_details = (
            attendee["name"],
            local_time_label(start, attendee["timeZone"]),
            local_time_label(end, attendee["timeZone"]),
            f"[{attendee['timeZone']}]",
        )
        if any(detail not in line for detail in expected_details):
            raise RuntimeError(f"ICS 遗失参与者的本地时间、偏移或 IANA 时区 {attendee['name']}: {line}")
        if attendee.get("excludedFromScoring") and "excluded from scoring" not in line:
            raise RuntimeError(f"ICS 遗失排除评分标记 {attendee['name']}")
    return uid


def browser_executable(playwright: Any, requested: Path | None) -> Path:
    if requested is not None:
        executable = requested.expanduser().resolve()
        if not executable.is_file():
            raise RuntimeError(f"找不到指定的 Chromium {executable}")
        return executable
    executable = Path(playwright.chromium.executable_path)
    if executable.is_file():
        return executable
    cache = Path(os.environ.get("PLAYWRIGHT_BROWSERS_PATH", Path.home() / ".cache/ms-playwright")).expanduser()
    candidates = sorted(cache.glob("chromium-*/chrome-linux*/chrome"), reverse=True)
    candidates += sorted(cache.glob("chromium_headless_shell-*/chrome-headless-shell-linux*/chrome-headless-shell"), reverse=True)
    if not candidates:
        raise RuntimeError(f"找不到已安装的 Chromium，请复用 {cache} 或通过 --browser-executable 指定。")
    return candidates[0]


def working_hours(start_time: str = "09:00", end_time: str = "17:00") -> list[dict[str, Any]]:
    return [
        {"dayOfWeek": day, "startTime": start_time, "endTime": end_time, "enabled": True}
        for day in range(7)
    ]


def search_payload(
    start_date: str,
    end_date: str,
    attendees: list[dict[str, Any]],
    interval_minutes: int = 30,
) -> dict[str, Any]:
    return {
        "attendees": attendees,
        "startDate": start_date,
        "endDate": end_date,
        "organizerTimeZone": "Europe/London",
        "durationMinutes": 30,
        "intervalMinutes": interval_minutes,
        "limit": 8,
    }


def verify_api_flow(api_url: str) -> tuple[dict[str, Any], dict[str, Any]]:
    base = f"{api_url}/api/workspaces/{WORKSPACE_ID}"
    api_attendees = [
        {
            "id": member_id,
            "timezone": zone,
            "workingHours": working_hours(),
        }
        for member_id, _, zone, _ in ATTENDEES
    ]

    pre_dst = api_request(
        f"{base}/meetings/find",
        "POST",
        search_payload(PRE_DST_DATE, PRE_DST_DATE, api_attendees),
    )
    if pre_dst["hasSharedWorkingHoursSlot"]:
        raise RuntimeError("DST 开始前的周六不应存在三位参与者的共同工作时间")

    post_dst = api_request(
        f"{base}/meetings/find",
        "POST",
        search_payload(POST_DST_DATE, POST_DST_DATE, api_attendees),
    )
    matching_slots = [slot for slot in post_dst["slots"] if slot["workingHoursMatch"]]
    if not matching_slots:
        raise RuntimeError("DST 开始后的周日没有找到共同工作时间")
    chosen = next((slot for slot in matching_slots if slot["startUtc"] == "2027-03-28T08:00:00.000Z"), None)
    if chosen is None:
        raise RuntimeError(f"DST 开始后的共同时间应从 08:00Z 开始，实际为 {[slot['startUtc'] for slot in matching_slots]}")

    london_hours = [
        {"dayOfWeek": day, "startTime": "01:15", "endTime": "01:45", "enabled": day == 0}
        for day in range(7)
    ]
    repeated_wall_time = api_request(
        f"{base}/meetings/find",
        "POST",
        search_payload(FALL_DST_DATE, FALL_DST_DATE, [{
            "id": "mem_zhou",
            "timezone": "Europe/London",
            "workingHours": london_hours,
        }], interval_minutes=15),
    )
    repeated_starts = [
        slot["startUtc"] for slot in repeated_wall_time["slots"] if slot["workingHoursMatch"]
    ]
    expected_repeated_starts = ["2027-10-31T00:15:00.000Z", "2027-10-31T01:15:00.000Z"]
    if repeated_starts != expected_repeated_starts:
        raise RuntimeError(f"伦敦秋季回拨的重复 01:15 应对应两个 UTC 时刻，实际为 {repeated_starts}")

    create_payload = {
        "title": "跨时区发布评审，确认中文与 UTC",
        "meetingDate": POST_DST_DATE,
        "notes": NOTES,
        "createdBy": ACTOR_ID,
        "startUtc": chosen["startUtc"],
        "endUtc": chosen["endUtc"],
        "organizerTimeZone": "Asia/Shanghai",
        "attendees": [
            {
                "id": member_id,
                "timeZone": zone,
                "excludedFromScoring": member_id == "mem_xu",
            }
            for member_id, _, zone, _ in ATTENDEES
        ],
        "location": LOCATION,
        "description": DESCRIPTION,
    }
    meeting = api_request(f"{base}/meetings", "POST", create_payload)
    if meeting.get("startUtc") != chosen["startUtc"] or meeting.get("endUtc") != chosen["endUtc"]:
        raise RuntimeError(f"确认会议没有保留候选 UTC 时间 {meeting!r}")

    export_url = f"{base}/meetings/{meeting['id']}/export.ics"
    first_export = api_request(export_url)
    stable_uid = validate_invitation(first_export, meeting)
    second_export = api_request(export_url)
    if validate_invitation(second_export, meeting, stable_uid) != stable_uid:
        raise RuntimeError("重新导出的 ICS UID 不稳定")
    print("API 通过：DST 前后时段、伦敦重复本地时间、确认会议及二次 ICS 导出。")
    return meeting, chosen


async def run_browser_flow(frontend_url: str, requested_browser: Path | None) -> None:
    try:
        from playwright.async_api import async_playwright
    except ImportError as exc:
        raise RuntimeError("缺少 Playwright，请使用包含 Playwright 的 Python 环境运行。") from exc

    preferences = {
        f"{WORKSPACE_ID}:{member_id}": {
            "timezone": zone,
            "workingHours": working_hours(),
        }
        for member_id, _, zone, _ in ATTENDEES
    }
    browser_errors: list[str] = []
    async with async_playwright() as playwright:
        executable = browser_executable(playwright, requested_browser)
        browser = await playwright.chromium.launch(
            executable_path=str(executable),
            headless=True,
            args=["--no-sandbox"],
        )
        context = await browser.new_context(timezone_id="Europe/London")
        await context.add_init_script(
            "localStorage.setItem('orgflow_studio_gateway_mode', 'fastapi');"
            "localStorage.setItem('orgflow.directory.scheduling-preferences', "
            f"{json.dumps(json.dumps(preferences, ensure_ascii=False))});"
        )
        page = await context.new_page()
        page.set_default_timeout(60_000)
        page.set_default_navigation_timeout(60_000)
        page.on("pageerror", lambda error: browser_errors.append(str(error)))
        page.on("console", lambda message: browser_errors.append(message.text) if message.type == "error" else None)
        page.on(
            "response",
            lambda response: browser_errors.append(f"HTTP {response.status} {response.url}")
            if response.status >= 500 else None,
        )
        try:
            await page.goto(frontend_url, wait_until="domcontentloaded")
            await page.locator(".app-shell").wait_for()
            await page.get_by_role("button", name="Meeting Finder", exact=True).click()
            await page.locator(".meeting-finder").wait_for()

            expected_names = {name for _, name, _, _ in ATTENDEES}
            attendee_rows = page.locator(".meeting-attendee")
            for index in range(await attendee_rows.count()):
                attendee_row = attendee_rows.nth(index)
                name = await attendee_row.locator(".meeting-attendee-name").inner_text()
                checkbox = attendee_row.locator('.meeting-attendee-select input[type="checkbox"]')
                selected = await checkbox.is_checked()
                if name in expected_names and not selected:
                    await checkbox.check()
                elif name not in expected_names and selected:
                    await checkbox.uncheck()

            selected_names = []
            for index in range(await attendee_rows.count()):
                attendee_row = attendee_rows.nth(index)
                checkbox = attendee_row.locator('.meeting-attendee-select input[type="checkbox"]')
                if await checkbox.is_checked():
                    selected_names.append(await attendee_row.locator(".meeting-attendee-name").inner_text())
            if set(selected_names) != expected_names or len(selected_names) != len(ATTENDEES):
                raise RuntimeError(f"浏览器参与者选择不符合预期：{selected_names}")

            for member_id, name, zone, _ in ATTENDEES:
                checkbox = page.get_by_role("checkbox", name=name, exact=True)
                if not await checkbox.is_checked():
                    await checkbox.check()
                attendee = page.locator(".meeting-attendee").filter(has_text=name)
                await attendee.get_by_text(zone, exact=True).wait_for()

            await page.get_by_label("Meeting duration").select_option("30")
            await page.get_by_label("Start date").fill(PRE_DST_DATE)
            await page.get_by_label("End date").fill(PRE_DST_DATE)
            await page.get_by_role("status").filter(has_text="No shared working-hours slot").wait_for()
            if await page.get_by_text("Working-hour match", exact=True).count():
                raise RuntimeError("浏览器在 DST 开始前错误地显示了共同工作时段")

            await page.get_by_label("Start date").fill(POST_DST_DATE)
            await page.get_by_label("End date").fill(POST_DST_DATE)
            await page.get_by_text("Working-hour match", exact=True).first.wait_for()
            if await page.locator(".meeting-timezone-note").inner_text() != (
                "Date range uses your browser timezone, Europe/London."
            ):
                raise RuntimeError("Meeting Finder 未显示浏览器时区 Europe/London")

            first_result = page.locator(".meeting-slot-card").first
            await first_result.wait_for()
            attendee_blocks = first_result.locator(".meeting-slot-local-times > div")
            local_expectations = {
                "林知夏": ("16:00–16:30", "GMT+8"),
                "许星河": ("13:30–14:00", "GMT+5:30"),
                "周牧野": ("09:00–09:30", "GMT+1"),
            }
            for name, (local_time, offset) in local_expectations.items():
                block = attendee_blocks.filter(has_text=name)
                text = await block.inner_text()
                if local_time not in text or offset not in text:
                    raise RuntimeError(f"浏览器未显示 {name} 的预期本地时间和偏移：{text}")

            create_requests: list[str] = []
            export_requests: list[str] = []
            failed_requests: list[str] = []

            def record_request(request: Any) -> None:
                if request.method == "POST" and request.url.endswith(f"/api/workspaces/{WORKSPACE_ID}/meetings"):
                    create_requests.append(request.url)
                if request.method == "GET" and request.url.endswith("/export.ics"):
                    export_requests.append(request.url)

            page.on("request", record_request)
            page.on(
                "requestfailed",
                lambda request: failed_requests.append(f"{request.method} {request.url}: {request.failure}"),
            )
            invitation_button = page.get_by_role("button", name="Download ICS invitation", exact=True)
            try:
                async with (
                    page.expect_response(
                        lambda response: response.request.method == "POST"
                        and response.url.endswith(f"/api/workspaces/{WORKSPACE_ID}/meetings")
                    ) as meeting_response_info,
                    page.expect_response(
                        lambda response: response.request.method == "GET" and response.url.endswith("/export.ics")
                    ) as first_export_info,
                    page.expect_download() as first_download_info,
                ):
                    await invitation_button.click()
            except Exception as exc:
                status = await page.get_by_role("status").inner_text()
                raise RuntimeError(
                    f"首次邀请导出流程失败：{exc}; 创建请求={create_requests}; "
                    f"导出请求={export_requests}; 失败请求={failed_requests}; 状态={status!r}; "
                    f"浏览器错误={browser_errors}"
                ) from exc
            meeting = await (await meeting_response_info.value).json()
            first_export = await first_export_info.value
            first_download = await first_download_info.value
            first_calendar = Path(await first_download.path()).read_bytes().decode("utf-8")
            first_export_calendar = await first_export.text()
            if first_calendar != first_export_calendar:
                first_difference = next(
                    (index for index, (downloaded, response) in enumerate(zip(first_calendar, first_export_calendar))
                     if downloaded != response),
                    min(len(first_calendar), len(first_export_calendar)),
                )
                raise RuntimeError(
                    "Meeting Finder 首次下载内容与真实会议 ICS 导出响应不一致："
                    f"下载长度={len(first_calendar)}，响应长度={len(first_export_calendar)}，"
                    f"首差异位置={first_difference}，"
                    f"下载={first_calendar[max(0, first_difference - 20):first_difference + 40]!r}，"
                    f"响应={first_export_calendar[max(0, first_difference - 20):first_difference + 40]!r}"
                )
            stable_uid = validate_invitation(first_calendar, meeting)

            if await page.get_by_role("button", name="Re-download ICS invitation", exact=True).count() != 1:
                raise RuntimeError("确认会议后未显示重新导出操作")
            async with (
                page.expect_response(
                    lambda response: response.request.method == "GET" and response.url.endswith("/export.ics")
                ) as second_export_info,
                page.expect_download() as second_download_info,
            ):
                await page.get_by_role("button", name="Re-download ICS invitation", exact=True).click()
            second_export = await second_export_info.value
            second_download = await second_download_info.value
            second_calendar = Path(await second_download.path()).read_bytes().decode("utf-8")
            if second_calendar != await second_export.text():
                raise RuntimeError("Meeting Finder 重新下载内容与真实会议 ICS 导出响应不一致")
            if validate_invitation(second_calendar, meeting, stable_uid) != stable_uid:
                raise RuntimeError("Meeting Finder 重新导出的 ICS UID 不稳定")
            first_properties = calendar_properties(first_calendar)
            second_properties = calendar_properties(second_calendar)
            if {key: value for key, value in first_properties.items() if key != "DTSTAMP"} != {
                key: value for key, value in second_properties.items() if key != "DTSTAMP"
            }:
                raise RuntimeError("Meeting Finder 重新导出的 ICS 会议内容发生变化")
            expected_export_url = f"{first_export.url}"
            if len(create_requests) != 1 or export_requests != [expected_export_url, expected_export_url]:
                raise RuntimeError(
                    f"重新导出必须复用同一会议记录：创建请求 {len(create_requests)} 次，导出请求 {export_requests}"
                )

            if browser_errors:
                raise RuntimeError("浏览器错误：\n" + "\n".join(browser_errors))
            print("Chromium 通过：DST 本地时段、真实会议首次导出及同一会议二次 ICS 导出。")
        finally:
            await context.close()
            await browser.close()


def main() -> int:
    parser = argparse.ArgumentParser(description="启动隔离的 API 和 Vite，验证时区搜索、确认会议及 ICS 导出。")
    parser.add_argument("--browser-executable", type=Path, help="复用已有 Chromium；默认查找 Playwright 缓存")
    args = parser.parse_args()
    if not (ROOT / "node_modules/vite").is_dir():
        print("请先运行 npm ci，再执行 timezone invitation smoke。", file=sys.stderr)
        return 1

    temp_parent = Path(os.environ.get("TMPDIR", tempfile.gettempdir())).resolve()
    temp_parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="timezone-invitation-", dir=temp_parent) as temporary_dir:
        run_dir = Path(temporary_dir)
        env = {
            **os.environ,
            "TMPDIR": str(run_dir),
            "PYTHONDONTWRITEBYTECODE": "1",
            "NODE_COMPILE_CACHE": str(run_dir / "node-cache"),
            "ORGFLOW_DB_PATH": str(run_dir / "orgflow.sqlite3"),
        }
        env["PYTHONPATH"] = os.pathsep.join(filter(
            None,
            [str(ROOT / "backend"), str(ROOT), env.get("PYTHONPATH")],
        ))
        processes: list[subprocess.Popen[bytes]] = []
        try:
            api_port = free_port()
            web_port = free_port()
            while api_port == web_port:
                web_port = free_port()
            api_url = f"http://127.0.0.1:{api_port}"
            web_url = f"http://127.0.0.1:{web_port}"
            env["ORGFLOW_API_TARGET"] = api_url
            commands = [
                ([sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(api_port)], ROOT / "backend", f"{api_url}/api/health", "backend.log"),
                (["npm", "run", "dev", "--", "--host", "127.0.0.1", "--port", str(web_port), "--strictPort"], ROOT, web_url, "vite.log"),
            ]
            for command, cwd, health_url, log_name in commands:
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
                wait_for_server(health_url, process, log_path)

            verify_api_flow(api_url)
            asyncio.run(run_browser_flow(web_url, args.browser_executable))
        except (OSError, RuntimeError, subprocess.SubprocessError, TimeoutError, URLError) as exc:
            print(f"Timezone invitation smoke 失败：{exc}", file=sys.stderr)
            for log_name in ("backend.log", "vite.log"):
                log_path = run_dir / log_name
                if log_path.is_file():
                    print(f"{log_name}：\n{log_path.read_text(errors='replace')[-6_000:]}", file=sys.stderr)
            return 1
        finally:
            for process in reversed(processes):
                stop_process(process)
    print("Timezone invitation smoke 通过；临时数据库、日志和服务已清理。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
