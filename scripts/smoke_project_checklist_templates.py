"""在真实浏览器中验证项目任务清单模板的保存、预览、套用和独立编辑。"""

from __future__ import annotations

import asyncio
import os
import re
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from smoke_meeting_actions import (
    WORKSPACE_ID,
    api_request,
    connect_frontend,
    free_port,
    start_backend,
    start_process,
    stop_process,
    wait_for_url,
)

ROOT = Path(__file__).resolve().parents[1]
SOURCE_TASK_ID = "project_task_seed_nebula"
SOURCE_PROJECT_TITLE = "平台上线准备会"
SOURCE_TASK_TITLE = "确认上线清单"
SOURCE_PASSAGE = "周牧野将在 2026-12-11 前确认上线清单。"
SOURCE_CHECKLIST = ["确认上线范围和负责人", "核对验收条件与回退安排"]
SECOND_SOURCE_TASK_TITLE = "演练回退方案"
SECOND_SOURCE_CHECKLIST = ["核验应急联系人", "演练回退流程"]


async def select_by_option_text(select: Any, text: str) -> str:
    """按可见文字选择动态下拉项，并返回其实际 value。"""
    await select.locator("option").filter(has_text=text).first.wait_for(state="attached")
    options = await select.locator("option").all()
    for option in options:
        label = (await option.inner_text()).strip()
        if text in label:
            value = await option.get_attribute("value")
            if value is None:
                break
            await select.select_option(value=value)
            return value
    labels = [((await option.inner_text()).strip()) for option in options]
    raise RuntimeError(f"下拉框中找不到 {text!r}；可选项：{labels!r}")


async def wait_for_status(page: Any, message: str) -> None:
    await page.get_by_role("status").filter(has_text=message).first.wait_for()


async def open_project_task_list(page: Any) -> None:
    await page.get_by_role(
        "button", name=re.compile(r"^项目任务列表(?:\s+\d+)?$")
    ).click()


def project_task_row(page: Any, title: str) -> Any:
    title_link = page.get_by_role("link", name=title, exact=True)
    return page.get_by_test_id("project-task").filter(has=title_link)


async def wait_for_template_preview(page: Any) -> None:
    descriptions = page.locator(".project-template-task-description").filter(
        has_text=SOURCE_PASSAGE
    )
    await descriptions.nth(1).wait_for()
    if await descriptions.count() != 2:
        raise RuntimeError("模板预览没有准确显示两项任务说明。")
    checklist = page.locator(".project-template-checklist li")
    for item in SOURCE_CHECKLIST + SECOND_SOURCE_CHECKLIST:
        await checklist.filter(has_text=item).wait_for()


def prepare_demo_project_with_second_task(api_base: str) -> list[dict[str, Any]]:
    """为一次性烟测数据库准备第二项可保存到模板的来源任务。"""
    meetings = api_request(f"{api_base}/workspaces/{WORKSPACE_ID}/meetings")
    project = next(item for item in meetings if item["title"] == SOURCE_PROJECT_TITLE)
    created = api_request(
        f"{api_base}/workspaces/{WORKSPACE_ID}/meetings/{project['id']}/tasks",
        method="POST",
        payload={
            "actorId": "mem_lin",
            "tasks": [{
                "title": SECOND_SOURCE_TASK_TITLE,
                "assigneeId": "mem_zhou",
                "dueDate": "2026-12-12",
                "sourcePassage": SOURCE_PASSAGE,
            }],
        },
    )["created"][0]
    api_request(
        f"{api_base}/workspaces/{WORKSPACE_ID}/tasks/{created['id']}",
        method="PATCH",
        payload={"actorId": "mem_lin", "checklistItems": SECOND_SOURCE_CHECKLIST},
    )
    source_tasks = [
        task for task in api_request(f"{api_base}/workspaces/{WORKSPACE_ID}/tasks")
        if task["meetingId"] == project["id"]
    ]
    if len(source_tasks) != 2 or source_tasks[1]["title"] != SECOND_SOURCE_TASK_TITLE:
        raise RuntimeError(f"烟测来源项目没有准备好两项任务：{source_tasks!r}")
    return source_tasks


async def save_template_from_demo_project(page: Any, template_name: str) -> None:
    await open_project_task_list(page)
    project_filter = page.get_by_label("筛选项目")
    await select_by_option_text(project_filter, SOURCE_PROJECT_TITLE)
    await project_task_row(page, SOURCE_TASK_TITLE).wait_for()
    await project_task_row(page, SECOND_SOURCE_TASK_TITLE).wait_for()

    await page.get_by_role("button", name="保存所选任务为模板").click()
    await page.get_by_label("模板名称").fill(template_name)
    await select_by_option_text(page.get_by_label("来源项目"), SOURCE_PROJECT_TITLE)
    await page.get_by_role("checkbox", name="选择任务 1").check()
    await page.get_by_role("checkbox", name="选择任务 2").check()
    await page.get_by_role("button", name="保存模板", exact=True).click()
    await wait_for_status(page, f"模板“{template_name}”已保存，共 2 项任务。")


async def create_project_with_template(
    page: Any,
    *,
    project_title: str,
    project_start_date: str,
    template_id: str,
    task_title: str,
    assignee_id: str,
    offset_days: int,
) -> None:
    await page.get_by_role("button", name="会议纪要", exact=True).click()
    await page.get_by_role("button", name="新建项目").click()
    await page.get_by_label("新项目名称").fill(project_title)
    await page.get_by_label("项目开始日").fill(project_start_date)
    await page.get_by_role("button", name="套用模板").click()
    await page.get_by_label("清单模板").wait_for()
    await page.get_by_label("清单模板").select_option(template_id)
    await page.get_by_label("任务名称 2").wait_for()
    await wait_for_template_preview(page)
    await page.get_by_role("button", name="移除任务 2").click()
    await page.get_by_label("任务名称 2").wait_for(state="detached")
    await page.get_by_label("任务名称 1").fill(task_title)
    await page.get_by_label("负责人 1").select_option(assignee_id)
    await page.get_by_label("截止日期偏移 1").fill(str(offset_days))

    # 在提交项目前确认预览显示了从模板快照复制的说明和检查项。
    offset_display = page.locator(".project-template-due-editor").get_by_text(
        f"天 · {date_after(project_start_date, offset_days)}", exact=True
    )
    await offset_display.wait_for()
    await page.locator(".project-template-ready").filter(
        has_text="1 项任务将在新项目创建后一起生成。"
    ).wait_for()

    await page.get_by_role("button", name="创建项目").click()
    await page.get_by_label("新项目名称").wait_for(state="detached")
    await wait_for_status(page, "项目已创建，并从模板生成 1 项任务")


def date_after(start_date: str, offset_days: int) -> str:
    from datetime import date, timedelta

    return (date.fromisoformat(start_date) + timedelta(days=offset_days)).isoformat()


async def open_and_edit_generated_task(
    page: Any,
    *,
    project_title: str,
    original_title: str,
    edited_title: str,
) -> None:
    await open_project_task_list(page)
    await select_by_option_text(page.get_by_label("筛选项目"), project_title)
    row = project_task_row(page, original_title)
    await row.wait_for()
    await row.get_by_role("link", name=original_title, exact=True).click()
    await page.get_by_text(SOURCE_PASSAGE, exact=True).wait_for()
    for item in SOURCE_CHECKLIST:
        await page.get_by_text(item, exact=True).wait_for()
    await row.get_by_role("button", name="编辑任务").click()
    await page.get_by_label("任务名称").fill(edited_title)
    await page.get_by_label("任务负责人").select_option("mem_zhou")
    await page.get_by_label("任务说明").fill("模板生成后的任务说明独立修改。")
    await page.get_by_label("检查项").fill("已核对上线范围\n已确认回退安排")
    await page.get_by_role("button", name="保存任务").click()
    await wait_for_status(page, "任务已保存")
    row = project_task_row(page, edited_title)
    await row.get_by_role("button", name="标记为已完成").click()
    await wait_for_status(page, "任务已完成")


async def restarted_browser_flow(
    frontend_url: str,
    api_base: str,
    template_id: str,
    project_title: str,
    project_start_date: str,
    restarted_task: str,
) -> None:
    try:
        from playwright.async_api import async_playwright
    except ImportError as exc:
        raise RuntimeError("缺少 Playwright，请先运行 python -m pip install playwright。") from exc

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True, args=["--no-sandbox"])
        page = await browser.new_page()
        page.set_default_timeout(30_000)
        page.set_default_navigation_timeout(120_000)
        try:
            await page.add_init_script(
                "localStorage.setItem('orgflow_studio_gateway_mode', 'fastapi')"
            )
            await page.goto(frontend_url, wait_until="domcontentloaded")
            await page.locator(".app-shell").wait_for()
            await connect_frontend(page)
            await open_project_task_list(page)
            await select_by_option_text(page.get_by_label("筛选项目"), project_title)
            await page.get_by_role("button", name="套用模板").click()
            await page.get_by_label("清单模板").select_option(template_id)
            await page.get_by_label("任务名称 2").wait_for()
            await wait_for_template_preview(page)
            await page.get_by_role("button", name="移除任务 2").click()
            await page.get_by_label("任务名称 2").wait_for(state="detached")
            await page.get_by_label("任务名称 1").fill(restarted_task)
            await page.get_by_label("负责人 1").select_option("mem_zhou")
            await page.get_by_label("截止日期偏移 1").fill("1")
            await page.get_by_role("button", name=re.compile("套用到当前项目（1 项）")).click()
            await wait_for_status(page, "已创建 1 项任务")
        finally:
            await browser.close()

    meetings = api_request(f"{api_base}/workspaces/{WORKSPACE_ID}/meetings")
    project = next((item for item in meetings if item["title"] == project_title), None)
    if project is None:
        raise RuntimeError("重启后的模板套用项目不存在。")
    tasks = api_request(f"{api_base}/workspaces/{WORKSPACE_ID}/tasks")
    created_tasks = [task for task in tasks if task["meetingId"] == project["id"]]
    created = next((task for task in created_tasks if task["title"] == restarted_task), None)
    if created is None or (
        len(created_tasks) != 2
        or created["title"] != restarted_task
        or created["assigneeId"] != "mem_zhou"
        or created["dueDate"] != date_after(project_start_date, 1)
        or created["status"] != "open"
        or created["sourcePassage"] != SOURCE_PASSAGE
        or created["checklistItems"] != SOURCE_CHECKLIST
    ):
        raise RuntimeError(f"重启后再次套用没有生成正确任务：{created!r}")


def main() -> int:
    tmp_root = ROOT / ".tmp"
    tmp_root.mkdir(exist_ok=True)
    os.environ["TMPDIR"] = str(tmp_root)
    os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(tmp_root / "playwright-browsers")
    current_pythonpath = os.environ.get("PYTHONPATH", "")
    os.environ["PYTHONPATH"] = os.pathsep.join(filter(None, (str(ROOT), current_pythonpath)))

    api_port = free_port()
    frontend_port = free_port()
    api_base = f"http://127.0.0.1:{api_port}/api"
    frontend_url = f"http://127.0.0.1:{frontend_port}"
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    restarted_task = "重启后再次套用的上线检查"

    with tempfile.TemporaryDirectory(prefix="project-checklist-templates-", dir=tmp_root) as temp_dir:
        temp_path = Path(temp_dir)
        db_path = temp_path / "project-checklist-templates.sqlite3"
        backend_log = temp_path / "backend.log"
        frontend_log = temp_path / "frontend.log"
        api_process = None
        frontend_process = None
        try:
            api_process = start_backend(api_port, db_path, backend_log, with_model=False)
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

            # 第一次浏览器会话完成来源模板保存、新建项目套用和任务独立编辑。
            result = asyncio.run(run_first_browser_flow(frontend_url, api_base, db_path, stamp))
            template_id = result["template_id"]

            stop_process(api_process)
            api_process = start_backend(api_port, db_path, backend_log, with_model=False)
            wait_for_url(f"{api_base}/health", api_process, backend_log)

            # 服务重启后继续从现有项目任务页预览并套用已持久化的模板。
            asyncio.run(restarted_browser_flow(
                frontend_url,
                api_base,
                template_id,
                result["project_title"],
                result["project_start_date"],
                restarted_task,
            ))
            source_after = next(
                task for task in api_request(f"{api_base}/workspaces/{WORKSPACE_ID}/tasks")
                if task["id"] == SOURCE_TASK_ID
            )
            if source_after["status"] != "open" or source_after["checklistItems"] != SOURCE_CHECKLIST:
                raise RuntimeError("模板套用前后的演示项目源任务发生变化。")
            print("项目清单模板真实浏览器烟测通过：来源任务保存、预览映射、新项目创建、编辑完成、重启后再次套用均正常。")
        except Exception as exc:  # noqa: BLE001 - keep service logs beside a browser failure.
            details = ""
            for path in (backend_log, frontend_log):
                if path.exists():
                    content = path.read_text(errors="replace").strip()
                    if content:
                        details += f"\n{path.name}:\n{content[-4000:]}"
            print(f"项目清单模板浏览器 smoke 失败：{exc}{details}", file=sys.stderr)
            return 1
        finally:
            stop_process(frontend_process)
            stop_process(api_process)
    return 0


async def run_first_browser_flow(frontend_url: str, api_base: str, db_path: Path, stamp: str) -> dict[str, str]:
    """保存模板，在项目创建表单中预览套用，再编辑并完成生成任务。"""
    try:
        from playwright.async_api import async_playwright
    except ImportError as exc:
        raise RuntimeError("缺少 Playwright，请先运行 python -m pip install playwright。") from exc

    template_name = f"浏览器烟测模板 {stamp}"
    project_title = f"模板烟测新项目 {stamp}"
    task_title = "新项目套用后的上线检查"
    edited_title = "独立修改并完成的上线检查"
    start_date = "2030-04-01"
    source_before = prepare_demo_project_with_second_task(api_base)

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True, args=["--no-sandbox"])
        page = await browser.new_page()
        page.set_default_timeout(30_000)
        page.set_default_navigation_timeout(120_000)
        page_errors: list[str] = []
        page.on("pageerror", lambda error: page_errors.append(str(error)))
        try:
            await page.add_init_script(
                "localStorage.setItem('orgflow_studio_gateway_mode', 'fastapi')"
            )
            await page.goto(frontend_url, wait_until="domcontentloaded")
            await page.locator(".app-shell").wait_for()
            await connect_frontend(page)
            await save_template_from_demo_project(page, template_name)
            saved_template = next(
                item for item in api_request(f"{api_base}/workspaces/{WORKSPACE_ID}/project-checklist-templates")
                if item["name"] == template_name
            )
            if len(saved_template["tasks"]) != 2:
                raise RuntimeError(f"模板没有保存两项来源任务：{saved_template['tasks']!r}")
            task_snapshot, second_task_snapshot = saved_template["tasks"]
            if (
                task_snapshot["title"] != SOURCE_TASK_TITLE
                or task_snapshot["sourcePassage"] != SOURCE_PASSAGE
                or task_snapshot["checklistItems"] != SOURCE_CHECKLIST
                or task_snapshot["assigneeId"] != "mem_zhou"
                or task_snapshot["dueDateOffsetDays"] != 8
                or "status" in task_snapshot
            ):
                raise RuntimeError(f"模板快照内容不完整或携带状态：{task_snapshot!r}")
            if (
                second_task_snapshot["title"] != SECOND_SOURCE_TASK_TITLE
                or second_task_snapshot["sourcePassage"] != SOURCE_PASSAGE
                or second_task_snapshot["checklistItems"] != SECOND_SOURCE_CHECKLIST
                or second_task_snapshot["assigneeId"] != "mem_zhou"
                or second_task_snapshot["dueDateOffsetDays"] != 9
                or "status" in second_task_snapshot
            ):
                raise RuntimeError(f"模板第二项任务快照不完整：{second_task_snapshot!r}")

            await create_project_with_template(
                page,
                project_title=project_title,
                project_start_date=start_date,
                template_id=saved_template["id"],
                task_title=task_title,
                assignee_id="mem_lin",
                offset_days=4,
            )
            project = next(
                (item for item in api_request(f"{api_base}/workspaces/{WORKSPACE_ID}/meetings")
                 if item["title"] == project_title),
                None,
            )
            if project is None:
                raise RuntimeError("项目创建表单没有保存新项目。")
            project_tasks = [
                item for item in api_request(f"{api_base}/workspaces/{WORKSPACE_ID}/tasks")
                if item["meetingId"] == project["id"]
            ]
            task = project_tasks[0] if len(project_tasks) == 1 else None
            if task is None or (
                task["title"] != task_title
                or task["assigneeId"] != "mem_lin"
                or task["dueDate"] != "2030-04-05"
                or task["status"] != "open"
                or task["sourcePassage"] != SOURCE_PASSAGE
                or task["checklistItems"] != SOURCE_CHECKLIST
                or task["taskOrder"] != 1
            ):
                raise RuntimeError(f"项目创建后模板任务内容不匹配：{task!r}")

            await open_and_edit_generated_task(
                page,
                project_title=project_title,
                original_title=task_title,
                edited_title=edited_title,
            )
            current_tasks = api_request(f"{api_base}/workspaces/{WORKSPACE_ID}/tasks")
            edited = next(item for item in current_tasks if item["id"] == task["id"])
            current_template = next(
                item for item in api_request(f"{api_base}/workspaces/{WORKSPACE_ID}/project-checklist-templates")
                if item["id"] == saved_template["id"]
            )
            source_after = [
                item for item in current_tasks if item["meetingId"] == source_before[0]["meetingId"]
            ]
            if (
                edited["title"] != edited_title
                or edited["assigneeId"] != "mem_zhou"
                or edited["status"] != "completed"
                or edited["sourcePassage"] != "模板生成后的任务说明独立修改。"
                or edited["checklistItems"] != ["已核对上线范围", "已确认回退安排"]
                or current_template["tasks"] != saved_template["tasks"]
                or source_after != source_before
            ):
                raise RuntimeError("编辑生成任务后，模板快照或源项目任务发生变化。")
            if page_errors:
                raise RuntimeError(f"浏览器发生脚本错误：{page_errors[0]}")
            return {
                "template_id": saved_template["id"],
                "project_id": project["id"],
                "project_title": project_title,
                "project_start_date": start_date,
            }
        finally:
            await page.context.close()
            await browser.close()


if __name__ == "__main__":
    raise SystemExit(main())
