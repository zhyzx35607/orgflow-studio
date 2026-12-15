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
UPDATED_TEMPLATE_TASK_TITLE = "更新后的上线检查"
UPDATED_TEMPLATE_PASSAGE = "模板说明已经编辑并在重启后保留。"
UPDATED_TEMPLATE_NAME_SUFFIX = "（已更新）"
SECOND_SOURCE_TASK_TITLE = "演练回退方案"
SECOND_SOURCE_CHECKLIST = ["核验应急联系人", "演练回退流程"]
THIRD_SOURCE_TASK_TITLE = "检查监控告警"
THIRD_SOURCE_CHECKLIST = ["确认告警阈值", "验证值班通知"]
FOURTH_SOURCE_TASK_TITLE = "准备发布通知"
FOURTH_SOURCE_CHECKLIST = ["整理变更内容", "确认通知对象"]
SOURCE_TASK_GROUPS = {
    SOURCE_TASK_TITLE: "准备",
    SECOND_SOURCE_TASK_TITLE: "执行",
    THIRD_SOURCE_TASK_TITLE: "验证",
    FOURTH_SOURCE_TASK_TITLE: "发布",
}
SOURCE_TASK_DEPENDENCIES = {
    SOURCE_TASK_TITLE: [],
    SECOND_SOURCE_TASK_TITLE: [],
    THIRD_SOURCE_TASK_TITLE: [SOURCE_TASK_TITLE],
    FOURTH_SOURCE_TASK_TITLE: [THIRD_SOURCE_TASK_TITLE],
}
SOURCE_TEMPLATE_PREVIEW_TASKS = [
    {
        "title": SOURCE_TASK_TITLE,
        "checklistItems": SOURCE_CHECKLIST,
        "sourcePassage": SOURCE_PASSAGE,
        "groupName": SOURCE_TASK_GROUPS[SOURCE_TASK_TITLE],
        "dependsOnTaskTitles": SOURCE_TASK_DEPENDENCIES[SOURCE_TASK_TITLE],
    },
    {
        "title": SECOND_SOURCE_TASK_TITLE,
        "checklistItems": SECOND_SOURCE_CHECKLIST,
        "sourcePassage": SOURCE_PASSAGE,
        "groupName": SOURCE_TASK_GROUPS[SECOND_SOURCE_TASK_TITLE],
        "dependsOnTaskTitles": SOURCE_TASK_DEPENDENCIES[SECOND_SOURCE_TASK_TITLE],
    },
    {
        "title": THIRD_SOURCE_TASK_TITLE,
        "checklistItems": THIRD_SOURCE_CHECKLIST,
        "sourcePassage": SOURCE_PASSAGE,
        "groupName": SOURCE_TASK_GROUPS[THIRD_SOURCE_TASK_TITLE],
        "dependsOnTaskTitles": SOURCE_TASK_DEPENDENCIES[THIRD_SOURCE_TASK_TITLE],
    },
    {
        "title": FOURTH_SOURCE_TASK_TITLE,
        "checklistItems": FOURTH_SOURCE_CHECKLIST,
        "sourcePassage": SOURCE_PASSAGE,
        "groupName": SOURCE_TASK_GROUPS[FOURTH_SOURCE_TASK_TITLE],
        "dependsOnTaskTitles": SOURCE_TASK_DEPENDENCIES[FOURTH_SOURCE_TASK_TITLE],
    },
]
REORDERED_TEMPLATE_PREVIEW_TASKS = [
    SOURCE_TEMPLATE_PREVIEW_TASKS[1],
    {
        **SOURCE_TEMPLATE_PREVIEW_TASKS[0],
        "title": UPDATED_TEMPLATE_TASK_TITLE,
        "sourcePassage": UPDATED_TEMPLATE_PASSAGE,
    },
    {
        **SOURCE_TEMPLATE_PREVIEW_TASKS[2],
        "dependsOnTaskTitles": [UPDATED_TEMPLATE_TASK_TITLE],
    },
    SOURCE_TEMPLATE_PREVIEW_TASKS[3],
]
REORDERED_TEMPLATE_TITLES = [
    SECOND_SOURCE_TASK_TITLE,
    UPDATED_TEMPLATE_TASK_TITLE,
    THIRD_SOURCE_TASK_TITLE,
    FOURTH_SOURCE_TASK_TITLE,
]


def task_structure_expectations(
    expected_tasks: list[dict[str, Any]],
) -> dict[str, tuple[str, list[str]]]:
    return {
        task["title"]: (
            task.get("groupName", "") or "",
            task.get("dependsOnTaskTitles", []),
        )
        for task in expected_tasks
    }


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


async def connect_frontend(page: Any) -> None:
    """切换到真实后端，并等待工作区快照成功返回后再继续浏览器操作。"""
    gateway = page.locator(".gateway-switch select")
    if await gateway.input_value() != "fastapi":
        async with page.expect_response(
            lambda response: response.url.endswith(
                f"/workspaces/{WORKSPACE_ID}/snapshot"
            ),
            timeout=15_000,
        ) as snapshot_response:
            await gateway.select_option("fastapi")
        response = await snapshot_response.value
        if response.status != 200:
            raise RuntimeError(f"切换 FastAPI 网关失败：HTTP {response.status}")
    await page.get_by_role("button", name="会议纪要行动项").click()


async def open_project_task_list(page: Any) -> None:
    await page.get_by_role(
        "button", name=re.compile(r"^项目任务列表(?:\s+\d+)?$")
    ).click()


def project_task_row(page: Any, title: str) -> Any:
    title_link = page.get_by_role("link", name=title, exact=True)
    return page.get_by_test_id("project-task").filter(has=title_link)


async def wait_for_template_preview(
    page: Any,
    expected_tasks: list[dict[str, Any]] | None = None,
) -> None:
    if expected_tasks is None:
        expected_tasks = SOURCE_TEMPLATE_PREVIEW_TASKS
    if not expected_tasks:
        raise RuntimeError("模板预览至少应显示一项任务。")

    preview_tasks = page.locator(".project-template-task")
    await preview_tasks.nth(len(expected_tasks) - 1).wait_for(state="visible")
    if await preview_tasks.count() != len(expected_tasks):
        raise RuntimeError(
            f"模板预览应显示 {len(expected_tasks)} 项任务，实际为 {await preview_tasks.count()} 项。"
        )

    for index, expected in enumerate(expected_tasks, start=1):
        task = preview_tasks.nth(index - 1)
        if await task.get_by_label(f"任务名称 {index}").input_value() != expected["title"]:
            raise RuntimeError(f"模板预览第 {index} 项任务标题不正确。")
        if await task.get_by_label(f"任务说明 {index}").input_value() != expected["sourcePassage"]:
            raise RuntimeError(f"模板预览第 {index} 项任务说明不正确。")
        checklist = await task.get_by_label(f"检查项 {index}").input_value()
        if checklist.splitlines() != expected["checklistItems"]:
            raise RuntimeError(f"模板预览第 {index} 项检查项不正确。")
        descriptions = task.locator(".project-template-task-description")
        group_text = "".join((await descriptions.nth(0).inner_text()).split())
        if group_text != f"分组{expected.get('groupName', '') or '未分组'}":
            raise RuntimeError(f"模板预览第 {index} 项任务分组不正确：{group_text!r}")
        dependency_text = "、".join(expected.get("dependsOnTaskTitles", [])) or "无"
        dependency_label = "".join((await descriptions.nth(1).inner_text()).split())
        if dependency_label != f"前置任务{dependency_text}":
            raise RuntimeError(f"模板预览第 {index} 项前置依赖不正确：{dependency_label!r}")


def assert_task_groups_and_dependencies(
    tasks: list[dict[str, Any]],
    expected_by_title: dict[str, tuple[str, list[str]]],
    context: str,
) -> None:
    tasks_by_title = {task["title"]: task for task in tasks}
    if set(tasks_by_title) != set(expected_by_title):
        raise RuntimeError(
            f"{context}任务标题集合不正确：{sorted(tasks_by_title)!r}"
        )
    titles_by_id = {task["id"]: task["title"] for task in tasks}
    for title, (expected_group, expected_dependencies) in expected_by_title.items():
        task = tasks_by_title[title]
        dependency_titles = [
            titles_by_id.get(dependency_id, f"<missing:{dependency_id}>")
            for dependency_id in task.get("dependsOnTaskIds", [])
        ]
        if (task.get("groupName") or "") != expected_group:
            raise RuntimeError(f"{context}任务 {title!r} 分组不正确：{task!r}")
        if dependency_titles != expected_dependencies:
            raise RuntimeError(f"{context}任务 {title!r} 前置依赖不正确：{task!r}")


def prepare_demo_project_with_four_tasks(api_base: str) -> list[dict[str, Any]]:
    """为一次性烟测数据库准备四项可保存到模板的来源任务。"""
    meetings = api_request(f"{api_base}/workspaces/{WORKSPACE_ID}/meetings")
    project = next(item for item in meetings if item["title"] == SOURCE_PROJECT_TITLE)
    created_tasks = api_request(
        f"{api_base}/workspaces/{WORKSPACE_ID}/meetings/{project['id']}/tasks",
        method="POST",
        payload={
            "actorId": "mem_lin",
            "tasks": [
                {
                    "title": SECOND_SOURCE_TASK_TITLE,
                    "assigneeId": "mem_zhou",
                    "dueDate": "2026-12-12",
                    "sourcePassage": SOURCE_PASSAGE,
                },
                {
                    "title": THIRD_SOURCE_TASK_TITLE,
                    "assigneeId": "mem_zhou",
                    "dueDate": "2026-12-14",
                    "sourcePassage": SOURCE_PASSAGE,
                },
                {
                    "title": FOURTH_SOURCE_TASK_TITLE,
                    "assigneeId": "mem_zhou",
                    "dueDate": "2026-12-15",
                    "sourcePassage": SOURCE_PASSAGE,
                },
            ],
        },
    )["created"]
    if len(created_tasks) != 3:
        raise RuntimeError(f"烟测来源项目没有创建三项补充任务：{created_tasks!r}")
    tasks_by_title = {item["title"]: item for item in created_tasks}
    for title, checklist_items in (
        (SECOND_SOURCE_TASK_TITLE, SECOND_SOURCE_CHECKLIST),
        (THIRD_SOURCE_TASK_TITLE, THIRD_SOURCE_CHECKLIST),
        (FOURTH_SOURCE_TASK_TITLE, FOURTH_SOURCE_CHECKLIST),
    ):
        api_request(
            f"{api_base}/workspaces/{WORKSPACE_ID}/tasks/{tasks_by_title[title]['id']}",
            method="PATCH",
            payload={"actorId": "mem_lin", "checklistItems": checklist_items},
        )
    source_tasks = sorted([
        task for task in api_request(f"{api_base}/workspaces/{WORKSPACE_ID}/tasks")
        if task["meetingId"] == project["id"]
    ], key=lambda task: task["taskOrder"])
    expected_titles = [
        SOURCE_TASK_TITLE,
        SECOND_SOURCE_TASK_TITLE,
        THIRD_SOURCE_TASK_TITLE,
        FOURTH_SOURCE_TASK_TITLE,
    ]
    if [task["title"] for task in source_tasks] != expected_titles:
        raise RuntimeError(f"烟测来源项目没有按顺序准备好四项任务：{source_tasks!r}")
    source_ids_by_title = {task["title"]: task["id"] for task in source_tasks}
    for title in expected_titles:
        dependency_ids = [
            source_ids_by_title[dependency_title]
            for dependency_title in SOURCE_TASK_DEPENDENCIES[title]
        ]
        api_request(
            f"{api_base}/workspaces/{WORKSPACE_ID}/tasks/{source_ids_by_title[title]}",
            method="PATCH",
            payload={
                "actorId": "mem_lin",
                "groupName": SOURCE_TASK_GROUPS[title],
                "dependsOnTaskIds": dependency_ids,
            },
        )
    source_tasks = sorted(
        [
            task for task in api_request(f"{api_base}/workspaces/{WORKSPACE_ID}/tasks")
            if task["meetingId"] == project["id"]
        ],
        key=lambda task: task["taskOrder"],
    )
    assert_task_groups_and_dependencies(
        source_tasks,
        {
            title: (SOURCE_TASK_GROUPS[title], SOURCE_TASK_DEPENDENCIES[title])
            for title in expected_titles
        },
        "来源项目",
    )
    return source_tasks


async def save_template_from_demo_project(page: Any, template_name: str) -> None:
    await open_project_task_list(page)
    project_filter = page.get_by_label("筛选项目")
    await select_by_option_text(project_filter, SOURCE_PROJECT_TITLE)
    await project_task_row(page, SOURCE_TASK_TITLE).wait_for()
    await project_task_row(page, SECOND_SOURCE_TASK_TITLE).wait_for()
    await project_task_row(page, THIRD_SOURCE_TASK_TITLE).wait_for()
    await project_task_row(page, FOURTH_SOURCE_TASK_TITLE).wait_for()

    await page.get_by_role("button", name="从项目任务创建模板").click()
    await page.get_by_label("模板名称").fill(template_name)
    await select_by_option_text(page.get_by_label("来源项目"), SOURCE_PROJECT_TITLE)
    for index in range(1, 5):
        await page.get_by_role("checkbox", name=f"选择任务 {index}").check()
    await page.get_by_role("button", name="保存模板", exact=True).click()
    await wait_for_status(page, f"模板“{template_name}”已保存，共 4 项任务。")


async def create_project_with_template(
    page: Any,
    *,
    project_title: str,
    project_start_date: str,
    template_id: str,
    task_title: str,
) -> None:
    await page.get_by_role("button", name="会议纪要", exact=True).click()
    await page.get_by_role("button", name="新建项目").click()
    await page.get_by_label("新项目名称").fill(project_title)
    await page.get_by_label("项目开始日").fill(project_start_date)
    await page.get_by_role("button", name="套用模板").click()
    template_select = page.get_by_label("清单模板")
    await template_select.wait_for()
    await template_select.select_option(template_id)
    picker = page.locator(".project-template-picker")
    preview_result = picker.locator(".project-template-ready, .project-template-error")
    try:
        await preview_result.wait_for()
    except Exception as exc:
        panel_text = await picker.inner_text()
        raise RuntimeError(f"模板预览没有结束，当前面板内容：{panel_text!r}") from exc
    preview_error = picker.locator(".project-template-error")
    if await preview_error.count():
        raise RuntimeError(f"模板预览失败：{await preview_error.inner_text()}")
    await wait_for_template_preview(page)
    await page.get_by_role("button", name="移除任务 2").click()
    # The remaining tasks are reindexed, so label "任务名称 2" stays present.
    await page.locator(".project-template-task").nth(3).wait_for(state="detached")
    retained_preview_tasks = [
        SOURCE_TEMPLATE_PREVIEW_TASKS[0],
        SOURCE_TEMPLATE_PREVIEW_TASKS[2],
        SOURCE_TEMPLATE_PREVIEW_TASKS[3],
    ]
    await wait_for_template_preview(page, retained_preview_tasks)
    preview_tasks = page.locator(".project-template-task")
    if await preview_tasks.count() != len(retained_preview_tasks):
        raise RuntimeError("移除第二项后，预览应保留三项任务。")
    if await page.get_by_text("核验应急联系人", exact=True).count() != 0:
        raise RuntimeError("已取消的第二项任务仍显示在预览中。")
    for index in range(1, len(retained_preview_tasks) + 1):
        task = preview_tasks.nth(index - 1)
        if (
            await page.get_by_label(f"负责人 {index}").input_value() != ""
            or await page.get_by_label(f"截止日期偏移 {index}").input_value() != ""
        ):
            raise RuntimeError(f"新项目预览第 {index} 项应默认不分配负责人和截止日期。")
        await task.get_by_text("暂不设置日期", exact=True).wait_for()
    await page.get_by_label("任务名称 1").fill(task_title)

    await wait_for_template_preview(
        page,
        [
            {**retained_preview_tasks[0], "title": task_title},
            {
                **retained_preview_tasks[1],
                "dependsOnTaskTitles": [task_title],
            },
            retained_preview_tasks[2],
        ],
    )

    await page.locator(".project-template-ready").filter(
        has_text="预览中的 3 项任务会在新项目创建成功后生成"
    ).wait_for()

    await page.get_by_role("button", name="创建项目").click()
    await page.get_by_label("新项目名称").wait_for(state="detached")
    await wait_for_status(page, "项目已创建，并从模板生成 3 项任务")


async def edit_template_in_browser(
    page: Any,
    *,
    api_base: str,
    project_title: str,
    template_id: str,
    updated_template_name: str,
) -> None:
    """从现有项目任务页编辑模板并通过界面复制、删除副本。"""
    await open_project_task_list(page)
    await select_by_option_text(page.get_by_label("筛选项目"), project_title)
    await page.get_by_role("button", name="套用模板").click()
    template_select = page.get_by_label("清单模板")
    await template_select.select_option(template_id)
    await wait_for_template_preview(page)
    await page.get_by_role("button", name="管理模板").click()
    await page.get_by_label("模板任务名称 1").wait_for()

    await page.get_by_label("模板名称").fill(updated_template_name)
    await page.get_by_label("模板任务名称 1").fill(UPDATED_TEMPLATE_TASK_TITLE)
    await page.get_by_label("模板任务说明 1").fill(UPDATED_TEMPLATE_PASSAGE)
    await page.get_by_role("button", name="上移任务 2").click()
    await page.get_by_role("button", name="保存模板修改").click()
    await wait_for_status(page, "模板已保存。")

    templates = api_request(
        f"{api_base}/workspaces/{WORKSPACE_ID}/project-checklist-templates"
    )
    updated_template = next(
        (template for template in templates if template["id"] == template_id), None
    )
    if updated_template is None:
        raise RuntimeError("模板管理保存后找不到已更新模板。")
    updated_tasks = sorted(updated_template["tasks"], key=lambda task: task["taskOrder"])
    if (
        [task["title"] for task in updated_tasks] != REORDERED_TEMPLATE_TITLES
        or [task["taskOrder"] for task in updated_tasks] != [1, 2, 3, 4]
    ):
        raise RuntimeError(f"模板重排后的 API 快照顺序不正确：{updated_tasks!r}")
    assert_task_groups_and_dependencies(
        updated_tasks,
        task_structure_expectations(REORDERED_TEMPLATE_PREVIEW_TASKS),
        "模板重排后",
    )

    await page.get_by_role("button", name="复制模板").click()
    copied_name = f"{updated_template_name}（副本）"
    await wait_for_status(page, f"已复制模板“{copied_name}”。")
    copied_templates = api_request(
        f"{api_base}/workspaces/{WORKSPACE_ID}/project-checklist-templates"
    )
    copied = next(
        (template for template in copied_templates if template["name"] == copied_name),
        None,
    )
    if copied is None:
        raise RuntimeError("模板管理界面没有复制出模板副本。")
    copied_updated_name = f"{copied_name}（已修改）"
    await page.get_by_label("模板名称").fill(copied_updated_name)
    await page.get_by_label("模板任务名称 1").fill("副本修改后的上线检查")
    await page.get_by_role("button", name="保存模板修改").click()
    await wait_for_status(page, "模板已保存。")
    copied_after_update = next(
        (
            template
            for template in api_request(
                f"{api_base}/workspaces/{WORKSPACE_ID}/project-checklist-templates"
            )
            if template["id"] == copied["id"]
        ),
        None,
    )
    if copied_after_update is None:
        raise RuntimeError("模板副本修改后找不到副本。")
    copied_tasks = sorted(copied_after_update["tasks"], key=lambda task: task["taskOrder"])
    if (
        copied_after_update["name"] != copied_updated_name
        or copied_tasks[0]["title"] != "副本修改后的上线检查"
    ):
        raise RuntimeError(f"模板副本修改没有保存：{copied_after_update!r}")
    original_after_copy_update = next(
        (
            template
            for template in api_request(
                f"{api_base}/workspaces/{WORKSPACE_ID}/project-checklist-templates"
            )
            if template["id"] == template_id
        ),
        None,
    )
    if original_after_copy_update != updated_template:
        raise RuntimeError("修改模板副本影响了原模板。")
    delete_dialog_messages: list[str] = []

    async def accept_delete_confirmation(dialog: Any) -> None:
        delete_dialog_messages.append(dialog.message)
        await dialog.accept()

    page.once("dialog", accept_delete_confirmation)
    await page.get_by_role("button", name="删除模板").click()
    if not delete_dialog_messages or copied_updated_name not in delete_dialog_messages[0]:
        raise RuntimeError(
            f"删除确认没有包含副本模板名称：{delete_dialog_messages!r}"
        )
    await wait_for_status(page, "模板已删除。")
    remaining_templates = api_request(
        f"{api_base}/workspaces/{WORKSPACE_ID}/project-checklist-templates"
    )
    if any(template["id"] == copied["id"] for template in remaining_templates):
        raise RuntimeError("模板管理界面删除副本后，模板仍然存在。")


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
    await row.get_by_text(SOURCE_PASSAGE, exact=True).wait_for()
    for item in SOURCE_CHECKLIST:
        await row.get_by_text(item, exact=True).wait_for()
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
    updated_template_name: str,
    expected_project_tasks: list[dict[str, Any]],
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
            await page.goto(frontend_url, wait_until="domcontentloaded")
            await page.locator(".app-shell").wait_for()
            await connect_frontend(page)
            await open_project_task_list(page)
            await select_by_option_text(page.get_by_label("筛选项目"), project_title)
            await page.get_by_role("button", name="套用模板").click()
            await page.get_by_label("清单模板").select_option(template_id)
            await wait_for_template_preview(page, REORDERED_TEMPLATE_PREVIEW_TASKS)
            await page.get_by_role("button", name="管理模板").click()
            await page.get_by_label("模板任务名称 4").wait_for()
            if await page.get_by_label("模板名称").input_value() != updated_template_name:
                raise RuntimeError("服务重启后模板名称没有保留。")
            expected_titles = REORDERED_TEMPLATE_TITLES
            expected_descriptions = [
                SOURCE_PASSAGE,
                UPDATED_TEMPLATE_PASSAGE,
                SOURCE_PASSAGE,
                SOURCE_PASSAGE,
            ]
            for index, (title, description) in enumerate(
                zip(expected_titles, expected_descriptions), start=1
            ):
                if await page.get_by_label(f"模板任务名称 {index}").input_value() != title:
                    raise RuntimeError(f"服务重启后模板任务顺序或标题不正确：第 {index} 项。")
                if await page.get_by_label(f"模板任务说明 {index}").input_value() != description:
                    raise RuntimeError(f"服务重启后模板任务说明不正确：第 {index} 项。")
        finally:
            await browser.close()

    templates = api_request(
        f"{api_base}/workspaces/{WORKSPACE_ID}/project-checklist-templates"
    )
    persisted_template = next(
        (template for template in templates if template["id"] == template_id), None
    )
    if persisted_template is None or persisted_template["name"] != updated_template_name:
        raise RuntimeError("服务重启后模板修改没有持久化。")
    persisted_tasks = sorted(persisted_template["tasks"], key=lambda task: task["taskOrder"])
    expected_titles = REORDERED_TEMPLATE_TITLES
    expected_descriptions = [
        SOURCE_PASSAGE,
        UPDATED_TEMPLATE_PASSAGE,
        SOURCE_PASSAGE,
        SOURCE_PASSAGE,
    ]
    if (
        [task["title"] for task in persisted_tasks] != expected_titles
        or [task["sourcePassage"] for task in persisted_tasks] != expected_descriptions
        or [task["taskOrder"] for task in persisted_tasks] != [1, 2, 3, 4]
    ):
        raise RuntimeError(f"服务重启后模板任务顺序、标题或说明不正确：{persisted_tasks!r}")
    assert_task_groups_and_dependencies(
        persisted_tasks,
        task_structure_expectations(REORDERED_TEMPLATE_PREVIEW_TASKS),
        "服务重启后的模板",
    )

    meetings = api_request(f"{api_base}/workspaces/{WORKSPACE_ID}/meetings")
    project = next((item for item in meetings if item["title"] == project_title), None)
    if project is None:
        raise RuntimeError("服务重启后的新项目不存在。")
    tasks = api_request(f"{api_base}/workspaces/{WORKSPACE_ID}/tasks")
    created_tasks = sorted(
        (task for task in tasks if task["meetingId"] == project["id"]),
        key=lambda task: task["taskOrder"],
    )
    if created_tasks != expected_project_tasks:
        raise RuntimeError("服务重启或模板修改改变了已创建项目中的普通任务。")


def main() -> int:
    tmp_root = Path(tempfile.gettempdir())
    current_pythonpath = os.environ.get("PYTHONPATH", "")
    os.environ["PYTHONPATH"] = os.pathsep.join(filter(None, (str(ROOT), current_pythonpath)))

    api_port = free_port()
    frontend_port = free_port()
    api_base = f"http://127.0.0.1:{api_port}/api"
    frontend_url = f"http://127.0.0.1:{frontend_port}"
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")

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
                result["updated_template_name"],
                result["expected_project_tasks"],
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


async def run_first_browser_flow(frontend_url: str, api_base: str, db_path: Path, stamp: str) -> dict[str, Any]:
    """保存模板，在项目创建表单中预览套用，再编辑并完成生成任务。"""
    try:
        from playwright.async_api import async_playwright
    except ImportError as exc:
        raise RuntimeError("缺少 Playwright，请先运行 python -m pip install playwright。") from exc

    template_name = f"浏览器烟测模板 {stamp}"
    project_title = f"模板烟测新项目 {stamp}"
    task_title = "新项目套用后的上线检查"
    start_date = "2030-04-01"
    source_before = prepare_demo_project_with_four_tasks(api_base)

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True, args=["--no-sandbox"])
        page = await browser.new_page()
        page.set_default_timeout(30_000)
        page.set_default_navigation_timeout(120_000)
        page_errors: list[str] = []
        page.on("pageerror", lambda error: page_errors.append(str(error)))
        try:
            await page.goto(frontend_url, wait_until="domcontentloaded")
            await page.locator(".app-shell").wait_for()
            await connect_frontend(page)
            await save_template_from_demo_project(page, template_name)
            saved_template = next(
                item for item in api_request(f"{api_base}/workspaces/{WORKSPACE_ID}/project-checklist-templates")
                if item["name"] == template_name
            )
            source_titles = [
                SOURCE_TASK_TITLE,
                SECOND_SOURCE_TASK_TITLE,
                THIRD_SOURCE_TASK_TITLE,
                FOURTH_SOURCE_TASK_TITLE,
            ]
            assert_task_groups_and_dependencies(
                saved_template["tasks"],
                task_structure_expectations(SOURCE_TEMPLATE_PREVIEW_TASKS),
                "已保存模板",
            )
            for index, (task_snapshot, title, checklist_items) in enumerate(zip(
                saved_template["tasks"],
                source_titles,
                [SOURCE_CHECKLIST, SECOND_SOURCE_CHECKLIST, THIRD_SOURCE_CHECKLIST, FOURTH_SOURCE_CHECKLIST],
            ), start=1):
                if (
                    task_snapshot["title"] != title
                    or task_snapshot["sourcePassage"] != SOURCE_PASSAGE
                    or task_snapshot["checklistItems"] != checklist_items
                    or task_snapshot["assigneeId"] != ""
                    or task_snapshot["assigneeName"] != ""
                    or task_snapshot["dueDateOffsetDays"] is not None
                    or task_snapshot["taskOrder"] != index
                    or "status" in task_snapshot
                ):
                    raise RuntimeError(f"模板第 {index} 项任务快照不完整：{task_snapshot!r}")
            if len(saved_template["tasks"]) != 4:
                raise RuntimeError(f"模板没有保存四项来源任务：{saved_template['tasks']!r}")

            await create_project_with_template(
                page,
                project_title=project_title,
                project_start_date=start_date,
                template_id=saved_template["id"],
                task_title=task_title,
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
            generated_tasks = sorted(project_tasks, key=lambda item: item["taskOrder"])
            if len(generated_tasks) != 3:
                raise RuntimeError(f"新项目应生成三项任务：{generated_tasks!r}")
            for task, expected_title, expected_checklist, index in zip(
                generated_tasks,
                [task_title, THIRD_SOURCE_TASK_TITLE, FOURTH_SOURCE_TASK_TITLE],
                [SOURCE_CHECKLIST, THIRD_SOURCE_CHECKLIST, FOURTH_SOURCE_CHECKLIST],
                [1, 2, 3],
            ):
                if (
                    task["title"] != expected_title
                    or task["assigneeId"] != ""
                    or task.get("dueDate") not in (None, "")
                    or task["status"] != "open"
                    or task["checklistItems"] != expected_checklist
                    or task["taskOrder"] != index
                ):
                    raise RuntimeError(f"项目创建后第 {index} 项模板任务不匹配：{task!r}")
            assert_task_groups_and_dependencies(
                generated_tasks,
                {
                    task_title: (SOURCE_TASK_GROUPS[SOURCE_TASK_TITLE], []),
                    THIRD_SOURCE_TASK_TITLE: (
                        SOURCE_TASK_GROUPS[THIRD_SOURCE_TASK_TITLE], [task_title]
                    ),
                    FOURTH_SOURCE_TASK_TITLE: (
                        SOURCE_TASK_GROUPS[FOURTH_SOURCE_TASK_TITLE],
                        [THIRD_SOURCE_TASK_TITLE],
                    ),
                },
                "模板生成的项目任务",
            )

            edited_task_title = "已独立编辑的新项目任务"
            await open_and_edit_generated_task(
                page,
                project_title=project_title,
                original_title=task_title,
                edited_title=edited_task_title,
            )
            current_tasks = api_request(f"{api_base}/workspaces/{WORKSPACE_ID}/tasks")
            actual_tasks = sorted(
                (item for item in current_tasks if item["meetingId"] == project["id"]),
                key=lambda item: item["taskOrder"],
            )
            if (
                len(actual_tasks) != 3
                or actual_tasks[0]["title"] != edited_task_title
                or actual_tasks[0]["sourcePassage"] != "模板生成后的任务说明独立修改。"
                or actual_tasks[0]["checklistItems"] != ["已核对上线范围", "已确认回退安排"]
                or actual_tasks[0]["status"] != "completed"
            ):
                raise RuntimeError(f"模板生成后的普通任务编辑没有完整保存：{actual_tasks!r}")
            assert_task_groups_and_dependencies(
                actual_tasks,
                {
                    edited_task_title: (SOURCE_TASK_GROUPS[SOURCE_TASK_TITLE], []),
                    THIRD_SOURCE_TASK_TITLE: (
                        SOURCE_TASK_GROUPS[THIRD_SOURCE_TASK_TITLE], [edited_task_title]
                    ),
                    FOURTH_SOURCE_TASK_TITLE: (
                        SOURCE_TASK_GROUPS[FOURTH_SOURCE_TASK_TITLE],
                        [THIRD_SOURCE_TASK_TITLE],
                    ),
                },
                "独立编辑后的项目任务",
            )

            await edit_template_in_browser(
                page,
                api_base=api_base,
                project_title=project_title,
                template_id=saved_template["id"],
                updated_template_name=f"{template_name}{UPDATED_TEMPLATE_NAME_SUFFIX}",
            )
            current_tasks = api_request(f"{api_base}/workspaces/{WORKSPACE_ID}/tasks")
            current_project_tasks = sorted(
                (item for item in current_tasks if item["meetingId"] == project["id"]),
                key=lambda item: item["taskOrder"],
            )
            if current_project_tasks != actual_tasks:
                raise RuntimeError("模板修改改变了既有项目任务。")
            current_template = next(
                item for item in api_request(f"{api_base}/workspaces/{WORKSPACE_ID}/project-checklist-templates")
                if item["id"] == saved_template["id"]
            )
            if current_template["tasks"] == saved_template["tasks"]:
                raise RuntimeError("模板管理没有保存任务标题、说明或顺序修改。")
            source_after = sorted(
                (item for item in current_tasks if item["meetingId"] == source_before[0]["meetingId"]),
                key=lambda item: item["taskOrder"],
            )
            if source_after != source_before:
                raise RuntimeError("保存模板后的编辑影响了来源项目任务。")
            if page_errors:
                raise RuntimeError(f"浏览器发生脚本错误：{page_errors[0]}")
            return {
                "template_id": saved_template["id"],
                "project_id": project["id"],
                "project_title": project_title,
                "project_start_date": start_date,
                "updated_template_name": f"{template_name}{UPDATED_TEMPLATE_NAME_SUFFIX}",
                "expected_project_tasks": current_project_tasks,
            }
        finally:
            await page.context.close()
            await browser.close()


if __name__ == "__main__":
    raise SystemExit(main())
