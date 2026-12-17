"""通过真实浏览器验证项目任务的排期、日期持久化和只读权限。"""

from __future__ import annotations

import asyncio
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
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[2]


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


def api_request(base_url: str, path: str, method: str = "GET", payload: dict[str, Any] | None = None) -> Any:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Content-Type": "application/json"} if data is not None else {}
    request = Request(f"{base_url}/api{path}", data=data, headers=headers, method=method)
    with urlopen(request, timeout=15) as response:
        raw = response.read().decode("utf-8")
        return json.loads(raw) if response.headers.get_content_type() == "application/json" else raw


def plus_days(value: str, days: int) -> str:
    return (date.fromisoformat(value) + timedelta(days=days)).isoformat()


def free_port() -> int:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return int(listener.getsockname()[1])


def wait_for_server(url: str, process: subprocess.Popen[bytes], log_path: Path) -> None:
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"服务提前退出，日志位于 {log_path}：{log_path.read_text(errors='replace')}")
        try:
            with urlopen(url, timeout=1):
                return
        except (OSError, URLError):
            time.sleep(0.25)
    raise RuntimeError(f"服务未能启动，日志位于 {log_path}：{log_path.read_text(errors='replace')}")


def stop(process: subprocess.Popen[bytes] | None) -> None:
    if process is None or process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=5)


async def run_browser_flow(frontend_url: str, api_url: str, run_dir: Path) -> None:
    try:
        from playwright.async_api import async_playwright
    except ImportError as exc:
        raise RuntimeError(
            "请在当前 Python 环境安装 examples/team_time_off/requirements.txt"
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
                "未找到可用 Chromium。请将 PLAYWRIGHT_BROWSERS_PATH 指向已安装的浏览器缓存："
                f"{browser_path}。此冒烟不会下载浏览器。"
            ) from exc
        context = await browser.new_context()
        page = await context.new_page()
        browser_diagnostics: list[str] = []
        page.on("console", lambda message: browser_diagnostics.append(
            f"console.{message.type}: {message.text}"
        ))
        page.on("pageerror", lambda error: browser_diagnostics.append(f"pageerror: {error}"))
        page.on("requestfailed", lambda request: browser_diagnostics.append(
            f"requestfailed: {request.method} {request.url} ({request.failure})"
        ))
        page.on("response", lambda response: browser_diagnostics.append(
            f"response.{response.status}: {response.request.method} {response.url}"
        ) if response.status >= 400 else None)

        async def accept_dialog(dialog: Any) -> None:
            browser_diagnostics.append(f"dialog.{dialog.type}: {dialog.message}")
            await dialog.accept()

        page.on("dialog", accept_dialog)
        page.set_default_timeout(60_000)
        page.set_default_navigation_timeout(60_000)
        try:
            await page.goto(frontend_url, wait_until="commit")
            await page.locator(".app-shell").wait_for()
            gateway = page.locator(".gateway-switch select")
            if await gateway.input_value() != "fastapi":
                try:
                    async with page.expect_response(
                        lambda response: response.url.endswith("/workspaces/ws_nebula/snapshot"),
                        timeout=15_000,
                    ) as snapshot_response:
                        await gateway.select_option("fastapi")
                except Exception as exc:
                    state = await page.evaluate("""() => ({
                      gateway: document.querySelector('.gateway-switch select')?.value,
                      savedMode: localStorage.getItem('orgflow_studio_gateway_mode'),
                      body: document.body.innerText.slice(0, 500),
                    })""")
                    details = "; ".join(item for item in browser_diagnostics if item)
                    raise RuntimeError(
                        f"切换 FastAPI 网关后未收到工作区快照请求：{state}; {details}"
                    ) from exc
                response = await snapshot_response.value
                if response.status != 200:
                    raise RuntimeError(f"切换 FastAPI 网关失败：HTTP {response.status}")

            try:
                await run_timeline_flow(page, api_url, run_dir)
            except Exception:
                print("Chromium 浏览器诊断日志：", file=sys.stderr)
                print("\n".join(browser_diagnostics) or "（无浏览器诊断事件）", file=sys.stderr)
                raise
        finally:
            await page.close()
            await context.close()
            await browser.close()


async def run_timeline_flow(page: Any, api_url: str, run_dir: Path) -> None:
    """从纪要手工创建任务，再验证排期编辑、刷新持久化及只读权限。"""
    stamp = time.strftime("%Y%m%d%H%M%S", time.gmtime())
    project_title = f"时间线浏览器冒烟项目 {stamp}"
    task_titles = [f"时间线冒烟任务 {stamp}-{index}" for index in range(1, 4)]
    passages = [
        "林知夏整理试点反馈。",
        "周牧野复核上线清单。",
        "许星河归档验收记录。",
    ]
    today = await page.evaluate("() => { const value = new Date(); return `${value.getFullYear()}-${String(value.getMonth() + 1).padStart(2, '0')}-${String(value.getDate()).padStart(2, '0')}`; }")
    today_date = date.fromisoformat(today)
    week_start = today_date - timedelta(days=today_date.weekday())
    urgent_due_date = today
    due_date = plus_days(today, 20)
    task_due_dates = [urgent_due_date, due_date, due_date]

    await page.get_by_role("button", name="会议纪要行动项").click()
    await page.get_by_role("button", name="新建项目").click()
    await page.get_by_label("新项目名称").fill(project_title)
    await page.get_by_label("项目开始日").fill(today)
    await page.get_by_role("button", name="创建项目").click()
    await page.get_by_role("status").filter(has_text="项目已创建，请粘贴标题和正文。").wait_for()
    await page.wait_for_function(
        "title => document.querySelector('[aria-label=\"纪要标题\"]')?.value === title",
        arg=project_title,
    )
    notes = page.get_by_label("会议纪要正文")
    await notes.fill("\n".join(passages))
    await page.get_by_label("手工选句").check()

    for index, passage in enumerate(passages):
        await notes.evaluate(
            """(element, text) => {
              const start = element.value.indexOf(text);
              if (start < 0) throw new Error(`纪要正文缺少原文：${text}；当前正文：${element.value}`);
              element.focus();
              element.setSelectionRange(start, start);
            }""",
            passage,
        )
        await page.keyboard.down("Shift")
        for _ in passage:
            await page.keyboard.press("ArrowRight")
        await page.keyboard.up("Shift")
        selected_passage = page.locator(".meeting-selected-passage")
        await selected_passage.wait_for()
        if passage not in await selected_passage.inner_text():
            raise RuntimeError("浏览器选中的纪要原文与预期内容不一致。")
        await page.get_by_role("button", name="加入候选项").click()
        await page.get_by_label(f"行动项标题 {index + 1}").fill(task_titles[index])
        owner_id = ("mem_lin", "mem_zhou", "mem_xu")[index]
        await page.get_by_label(f"负责人 {index + 1}").select_option(owner_id)
        await page.get_by_label(f"截止日期 {index + 1}").fill(task_due_dates[index])

    for index in range(1, 4):
        await page.get_by_role("checkbox", name=f"选择行动项 {index}").check()
    await page.get_by_role("button", name="确认创建 3 项任务").click()
    await page.get_by_role("status").filter(has_text="已创建 3 项项目任务").wait_for()

    task_path = "/workspaces/ws_nebula/tasks"
    created_tasks = api_request(api_url, task_path)
    created_by_title = {task["title"]: task for task in created_tasks}
    if any(title not in created_by_title for title in task_titles):
        raise RuntimeError("从纪要手工创建的三条任务未全部出现在项目任务列表中。")
    tasks = [created_by_title[title] for title in task_titles]
    if any(task["startDate"] is not None or task["endDate"] is not None for task in tasks):
        raise RuntimeError("新建任务不应自动带入时间线排期日期。")
    task_ids = [task["id"] for task in tasks]
    meeting_id = tasks[0]["meetingId"]

    await page.get_by_role("button", name="项目日历").click()
    await page.get_by_label("按项目筛选").locator(f'option[value="{meeting_id}"]').wait_for(state="attached")
    await page.get_by_label("按项目筛选").select_option(meeting_id)
    week = page.locator(".timeline-day-heading")
    if await week.count() != 7:
        raise RuntimeError("项目日历周视图没有显示七个日期列。")
    first_task_bar = page.get_by_test_id("timeline-task-bar").filter(has_text=task_titles[0])
    await first_task_bar.wait_for()
    milestone_label = f"项目里程碑：{project_title}，{today}"
    milestone = page.get_by_role("button", name=milestone_label)
    await milestone.wait_for()
    if "due-soon" not in (await first_task_bar.get_attribute("class") or ""):
        raise RuntimeError("临近截止任务没有在周视图中醒目标记。")
    first_task_row = page.locator(".timeline-task-row").filter(has_text=task_titles[0])
    first_task_row_text = await first_task_row.inner_text()
    if task_due_dates[0] not in first_task_row_text or "林知夏" not in first_task_row_text:
        raise RuntimeError("周视图未显示任务截止日期和负责人。")

    await page.get_by_role("button", name="月", exact=True).click()
    if await week.count() < 28:
        raise RuntimeError("项目日历月视图没有显示完整月份日期。")
    await page.get_by_test_id("timeline-task-bar").filter(has_text=task_titles[0]).wait_for()
    await page.get_by_role("button", name=milestone_label).wait_for()
    await page.get_by_role("button", name="周", exact=True).click()
    if await week.count() != 7:
        raise RuntimeError("从月视图切回周视图失败。")
    await page.get_by_role("button", name=milestone_label).click()
    project_detail_title = page.get_by_label("纪要标题")
    await project_detail_title.wait_for()
    if await project_detail_title.input_value() != project_title:
        raise RuntimeError("点击项目里程碑后没有打开对应项目详情。")
    await page.get_by_role("button", name="项目日历").click()
    await page.get_by_label("按项目筛选").locator(f'option[value="{meeting_id}"]').wait_for(state="attached")
    await page.get_by_label("按项目筛选").select_option(meeting_id)
    await page.get_by_role("region", name="未排期任务").get_by_test_id("timeline-unscheduled-task").nth(2).wait_for()
    unscheduled = page.get_by_role("region", name="未排期任务").get_by_test_id("timeline-unscheduled-task")
    if await unscheduled.count() != 3:
        raise RuntimeError("新项目的三条任务没有全部出现在未排期侧栏中。")
    await page.get_by_label("按负责人筛选").select_option("mem_zhou")
    if await unscheduled.count() != 1 or task_titles[1] not in await unscheduled.first.inner_text():
        raise RuntimeError("按负责人筛选没有只显示周牧野负责的任务。")
    await page.get_by_label("按负责人筛选").select_option("all")

    # 将未排期任务拖入日历，并验证打开的详情继续保留截止日期草稿。
    first_unscheduled = unscheduled.filter(has_text=task_titles[0])
    first_start = (week_start + timedelta(days=1)).isoformat()
    first_end = (week_start + timedelta(days=2)).isoformat()
    await first_unscheduled.drag_to(
        page.get_by_label(f"{first_start} 排期放置区").first,
        target_position={"x": 5, "y": 5},
        steps=8,
    )
    detail = page.get_by_role("region", name="任务详情")
    if await detail.get_by_label("任务截止日期").input_value() != task_due_dates[0]:
        raise RuntimeError("从未排期列表拖入日历后，任务详情没有保留截止日期。")
    await page.get_by_role("status").filter(has_text=f"已调整至 {first_start}").wait_for()
    await detail.get_by_label("排期开始日期").fill(first_start)
    await detail.get_by_label("排期结束日期").fill(first_end)
    await detail.get_by_role("button", name="保存任务").click()
    await page.get_by_role("status").filter(has_text="任务日期和前置关系已更新").wait_for()
    first_task_bar = page.get_by_test_id("timeline-task-bar").filter(has_text=task_titles[0])
    expected_first_label = f"{task_titles[0]}，林知夏，截止 {task_due_dates[0]}，排期 {first_start} 至 {first_end}，进行中"
    if await first_task_bar.get_attribute("aria-label") != expected_first_label:
        raise RuntimeError("日历任务没有显示标题、负责人、截止日期和排期。")

    # 从日历任务详情修改截止日期，并立即核对日历与后端数据。
    updated_due_date = (week_start + timedelta(days=(today_date.weekday() + 1) % 7)).isoformat()
    await first_task_bar.click()
    await detail.get_by_label("任务截止日期").fill(updated_due_date)
    await detail.get_by_role("button", name="保存任务").click()
    await page.get_by_role("status").filter(has_text="任务日期和前置关系已更新").wait_for()
    expected_updated_label = f"{task_titles[0]}，林知夏，截止 {updated_due_date}，排期 {first_start} 至 {first_end}，进行中"
    if await first_task_bar.get_attribute("aria-label") != expected_updated_label:
        raise RuntimeError("修改截止日期后，周视图没有立即更新任务排期。")
    updated_tasks = api_request(api_url, task_path)
    updated_task = next(task for task in updated_tasks if task["id"] == task_ids[0])
    if updated_task["dueDate"] != updated_due_date:
        raise RuntimeError("从日历修改的截止日期没有写入后端数据库。")

    # 直接拖动截止日期标记，确认日历和后端任务记录同步更新。
    dragged_due_date = (week_start + timedelta(days=3)).isoformat()
    deadline_marker = page.get_by_role("button", name=(
        f"任务截止日期：{task_titles[0]}，{updated_due_date}。拖动可调整截止日期"
    ))
    await deadline_marker.drag_to(
        page.get_by_label(f"{dragged_due_date} 排期放置区").first,
        target_position={"x": 5, "y": 5},
        steps=8,
    )
    await page.get_by_role("status").filter(
        has_text=f"的截止日期已调整至 {dragged_due_date}"
    ).wait_for()
    updated_due_date = dragged_due_date
    expected_after_deadline_drag = (
        f"{task_titles[0]}，林知夏，截止 {updated_due_date}，"
        f"排期 {first_start} 至 {first_end}，进行中"
    )
    if await first_task_bar.get_attribute("aria-label") != expected_after_deadline_drag:
        raise RuntimeError("拖动截止日期标记后，周视图没有立即显示新截止日期。")
    updated_tasks = api_request(api_url, task_path)
    updated_task = next(task for task in updated_tasks if task["id"] == task_ids[0])
    if updated_task["dueDate"] != updated_due_date:
        raise RuntimeError("拖动截止日期标记后，新截止日期没有写入后端任务记录。")

    # 再安排第二条任务，确认恰有一条任务留在未排期侧栏。
    second_unscheduled = unscheduled.filter(has_text=task_titles[1])
    await second_unscheduled.click()
    second_detail = page.get_by_role("region", name="任务详情")
    second_start = (week_start + timedelta(days=3)).isoformat()
    second_end = (week_start + timedelta(days=4)).isoformat()
    await second_detail.get_by_label("排期开始日期").fill(second_start)
    await second_detail.get_by_label("排期结束日期").fill(second_end)
    await second_detail.get_by_role("button", name="保存任务").click()
    await page.get_by_role("status").filter(has_text="任务日期和前置关系已更新").wait_for()
    if await unscheduled.count() != 1 or task_titles[2] not in await unscheduled.first.inner_text():
        raise RuntimeError("安排两条任务后，未排期侧栏应只保留第三条任务。")
    second_bar = page.get_by_test_id("timeline-task-bar").filter(has_text=task_titles[1])
    await second_bar.wait_for()
    if f"{second_start} 至 {second_end}" not in (await second_bar.get_attribute("aria-label") or ""):
        raise RuntimeError("第二条已排期任务没有按日期显示在时间线上。")

    # 将任务条跨日拖动，保持原有跨度。
    dragged_start = (week_start + timedelta(days=5)).isoformat()
    bar = page.get_by_test_id("timeline-task-bar").filter(has_text=task_titles[0])
    drop_zone = page.get_by_label(f"{dragged_start} 排期放置区").first
    await drop_zone.evaluate("element => element.scrollIntoView({ block: 'center' })")
    await bar.drag_to(drop_zone, target_position={"x": 5, "y": 5}, steps=10)
    await page.get_by_role("status").filter(has_text=f"已调整至 {dragged_start}").wait_for()
    expected_after_drag_end = plus_days(dragged_start, 1)
    await bar.wait_for()
    expected_drag_label = (
        f"{task_titles[0]}，林知夏，截止 {updated_due_date}，排期 "
        f"{dragged_start} 至 {expected_after_drag_end}，进行中"
    )
    if await bar.get_attribute("aria-label") != expected_drag_label:
        raise RuntimeError("拖动任务条后任务日期没有按原跨度跨日更新。")

    # 在任务详情表单中再精确改期，并刷新确认状态仍与 API 持久化值一致。
    await bar.click()
    final_start = (week_start + timedelta(days=2)).isoformat()
    final_end = (week_start + timedelta(days=4)).isoformat()
    await detail.get_by_label("排期开始日期").fill(final_start)
    await detail.get_by_label("排期结束日期").fill(final_end)
    await detail.get_by_role("button", name="保存任务").click()
    await page.get_by_role("status").filter(has_text="任务日期和前置关系已更新").wait_for()
    await page.get_by_role("button", name="刷新").click()
    final_bar = page.get_by_test_id("timeline-task-bar").filter(has_text=task_titles[0])
    await final_bar.wait_for()
    expected_label = (
        f"{task_titles[0]}，林知夏，截止 {updated_due_date}，排期 "
        f"{final_start} 至 {final_end}，进行中"
    )
    if await final_bar.get_attribute("aria-label") != expected_label:
        raise RuntimeError("刷新后时间线没有显示通过日期表单保存的起止日期。")

    persisted = api_request(api_url, task_path)
    persisted_task = next(task for task in persisted if task["id"] == task_ids[0])
    if (persisted_task["startDate"], persisted_task["endDate"]) != (final_start, final_end):
        raise RuntimeError("任务日期没有写入后端数据库。")

    await page.reload(wait_until="domcontentloaded")
    await page.locator(".app-shell").wait_for()
    await page.get_by_role("button", name="项目日历").click()
    await page.get_by_label("按项目筛选").locator(f'option[value="{meeting_id}"]').wait_for(state="attached")
    await page.get_by_label("按项目筛选").select_option(meeting_id)
    reloaded_bar = page.get_by_test_id("timeline-task-bar").filter(has_text=task_titles[0])
    await reloaded_bar.wait_for()
    reloaded_label = await reloaded_bar.get_attribute("aria-label") or ""
    if f"截止 {updated_due_date}" not in reloaded_label:
        raise RuntimeError("刷新后项目日历没有显示拖动保存的任务截止日期。")
    reloaded_task = next(
        task for task in api_request(api_url, task_path) if task["id"] == task_ids[0]
    )
    if reloaded_task["dueDate"] != updated_due_date:
        raise RuntimeError("刷新后后端任务记录没有保留拖动保存的截止日期。")
    await reloaded_bar.click()
    reloaded_detail = page.get_by_role("region", name="任务详情")
    if await reloaded_detail.get_by_label("排期开始日期").input_value() != final_start:
        raise RuntimeError("刷新页面后详情中的开始日期与已保存日期不一致。")
    if await reloaded_detail.get_by_label("排期结束日期").input_value() != final_end:
        raise RuntimeError("刷新页面后详情中的结束日期与已保存日期不一致。")
    await reloaded_detail.get_by_role("button", name="打开原任务").click()
    original_row = page.locator(f"#project-task-{task_ids[0]}")
    await original_row.wait_for()
    original_text = await original_row.inner_text()
    if f"截止日期：{updated_due_date}" not in original_text:
        raise RuntimeError("原项目任务详情没有显示日历中保存的截止日期。")
    if f"任务排期：{final_start} 至 {final_end}" not in original_text:
        raise RuntimeError("原项目任务详情没有显示相同的排期日期。")
    await original_row.get_by_role("button", name="调整任务日期").click()
    original_schedule = original_row.locator(".meeting-task-schedule")
    original_final_start = (week_start + timedelta(days=3)).isoformat()
    original_final_end = (week_start + timedelta(days=5)).isoformat()
    await original_schedule.get_by_label(f"开始日期 {task_titles[0]}").fill(original_final_start)
    await original_schedule.get_by_label(f"结束日期 {task_titles[0]}").fill(original_final_end)
    await original_schedule.get_by_role("button", name="保存排期").click()
    await page.get_by_role("status").filter(has_text="任务排期已保存").wait_for()
    if f"任务排期：{original_final_start} 至 {original_final_end}" not in await original_row.inner_text():
        raise RuntimeError("原项目任务日期表单保存后未显示新日期。")

    await page.get_by_role("button", name="项目日历").click()
    await page.get_by_label("按项目筛选").locator(f'option[value="{meeting_id}"]').wait_for(state="attached")
    await page.get_by_label("按项目筛选").select_option(meeting_id)
    final_original_bar = page.get_by_test_id("timeline-task-bar").filter(has_text=task_titles[0])
    await final_original_bar.wait_for()
    if f"{original_final_start} 至 {original_final_end}" not in (await final_original_bar.get_attribute("aria-label") or ""):
        raise RuntimeError("原任务表单保存后的日期没有同步到项目时间线。")
    if f"截止 {updated_due_date}" not in (await final_original_bar.get_attribute("aria-label") or ""):
        raise RuntimeError("从原任务详情返回项目日历后，修改的截止日期没有保留。")
    final_original_task = next(
        task for task in api_request(api_url, task_path) if task["id"] == task_ids[0]
    )
    if (final_original_task["startDate"], final_original_task["endDate"]) != (
        original_final_start, original_final_end,
    ):
        raise RuntimeError("原任务详情保存后的日期没有持久化到后端。")

    # 只读成员既看不到可编辑日期表单，API 也拒绝保存日期。
    await page.locator('.ctx-select select[aria-label="当前成员"]').select_option("mem_xu")
    await page.get_by_role("button", name="项目日历").click()
    await page.get_by_label("按项目筛选").locator(f'option[value="{meeting_id}"]').wait_for(state="attached")
    await page.get_by_label("按项目筛选").select_option(meeting_id)
    await page.get_by_text("当前账号仅有查看权限，无法调整任务日期。", exact=True).wait_for()
    readonly_bar = page.get_by_test_id("timeline-task-bar").filter(has_text=task_titles[0])
    if await readonly_bar.get_attribute("draggable") != "false":
        raise RuntimeError("只读成员仍能拖动时间线任务条。")
    await readonly_bar.click()
    readonly_detail = page.get_by_role("region", name="任务详情")
    if await readonly_detail.get_by_label("排期开始日期").count():
        raise RuntimeError("只读成员仍能看到可编辑的排期日期表单。")

    task_url = f"/workspaces/ws_nebula/tasks/{quote(task_ids[0], safe='')}"
    try:
        api_request(api_url, task_url, "PATCH", {
            "actorId": "mem_xu", "startDate": plus_days(final_start, 1), "endDate": plus_days(final_end, 1),
        })
    except HTTPError as exc:
        if exc.code != 403:
            raise RuntimeError(f"只读成员日期保存返回了 HTTP {exc.code}，预期为 403。") from exc
    else:
        raise RuntimeError("只读成员的后端日期保存请求未被拒绝。")
    latest = api_request(api_url, task_path)
    latest_task = next(task for task in latest if task["id"] == task_ids[0])
    if (latest_task["startDate"], latest_task["endDate"]) != (
        original_final_start, original_final_end,
    ):
        raise RuntimeError("只读成员的请求意外改变了任务日期。")

    print("已验证项目周/月视图与里程碑、项目详情跳转、临近截止标记、日历改截止日期即时更新及持久化、原任务详情跳转、排期拖动和只读权限。")


def main() -> int:
    if not (ROOT / "node_modules" / "vite").is_dir():
        print("请先在仓库根目录运行 npm ci", file=sys.stderr)
        return 1

    temp_root = ROOT / ".tmp"
    temp_root.mkdir(exist_ok=True)
    run_dir = Path(tempfile.mkdtemp(prefix="task-timeline-", dir=temp_root))
    web_process: subprocess.Popen[bytes] | None = None
    api_process: subprocess.Popen[bytes] | None = None
    try:
        api_port = free_port()
        web_port = free_port()
        api_log = run_dir / "api.log"
        web_log = run_dir / "vite.log"
        web_env = os.environ.copy()
        web_env["ORGFLOW_API_TARGET"] = f"http://127.0.0.1:{api_port}"
        api_env = os.environ.copy()
        api_env["ORGFLOW_DB_PATH"] = str(run_dir / "orgflow.sqlite3")
        python_paths = [str(ROOT)]
        if api_env.get("PYTHONPATH"):
            python_paths.append(api_env["PYTHONPATH"])
        api_env["PYTHONPATH"] = os.pathsep.join(python_paths)
        with api_log.open("wb") as log_handle:
            api_process = subprocess.Popen(
                [
                    sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1",
                    "--port", str(api_port),
                ],
                cwd=ROOT / "backend",
                env=api_env,
                stdout=log_handle,
                stderr=subprocess.STDOUT,
            )
        api_url = f"http://127.0.0.1:{api_port}"
        wait_for_server(f"{api_url}/api/health", api_process, api_log)

        with web_log.open("wb") as log_handle:
            web_process = subprocess.Popen(
                [
                    "npm", "run", "dev", "--", "--host", "127.0.0.1", "--port", str(web_port),
                    "--strictPort",
                ],
                cwd=ROOT,
                env=web_env,
                stdout=log_handle,
                stderr=subprocess.STDOUT,
            )
        web_url = f"http://127.0.0.1:{web_port}"
        wait_for_server(web_url, web_process, web_log)
        asyncio.run(run_browser_flow(web_url, api_url, run_dir))
        return 0
    except Exception as exc:  # noqa: BLE001 - report startup and browser failures as smoke results
        print(f"项目时间线浏览器冒烟失败：{exc}", file=sys.stderr)
        for service_name, log_path in (("FastAPI", locals().get("api_log")), ("Vite", locals().get("web_log"))):
            if log_path is not None and log_path.exists():
                print(f"{service_name} 完整日志：", file=sys.stderr)
                print(log_path.read_text(errors="replace"), file=sys.stderr)
        return 1
    finally:
        stop(web_process)
        stop(api_process)
        shutil.rmtree(run_dir, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
