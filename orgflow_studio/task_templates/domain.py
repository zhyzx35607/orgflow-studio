"""项目任务模板的可复用字段快照和相对日期逻辑。"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date
from typing import Any

from orgflow_studio.project_task_templates import relative_day_offset


def normalize_checklist_items(value: Any) -> list[str]:
    """保留非空检查项，并去掉首尾空格。"""
    if not isinstance(value, list):
        return []
    return [item.strip() for item in value if isinstance(item, str) and item.strip()]


def snapshot_selected_tasks(
    tasks: Sequence[Mapping[str, Any]],
    project_start: date,
) -> list[dict[str, Any]]:
    """创建可复用快照，不复制原任务 ID、状态、时间或项目依赖。"""
    ordered = sorted(
        enumerate(tasks),
        key=lambda pair: (pair[1].get("taskOrder", pair[0] + 1), pair[0]),
    )
    template_id_by_source_id = {
        task["id"]: f"task_{index}"
        for index, (_, task) in enumerate(ordered, start=1)
        if task.get("id")
    }
    snapshot = []
    for index, (_, task) in enumerate(ordered, start=1):
        due_value = task.get("dueDate")
        due_date = date.fromisoformat(due_value) if isinstance(due_value, str) and due_value else due_value
        reusable = {
            "id": f"task_{index}",
            "title": task["title"],
            "sourcePassage": task.get("sourcePassage", ""),
            "checklistItems": normalize_checklist_items(task.get("checklistItems")),
            "assigneeId": task.get("assigneeId", ""),
            "assigneeName": task.get("assigneeName", ""),
            "dueDateOffsetDays": relative_day_offset(project_start, due_date),
            "taskOrder": index,
        }
        if "groupName" in task:
            reusable["groupName"] = task.get("groupName") or ""
        if "dependsOnTaskIds" in task:
            dependencies = [
                template_id_by_source_id[dependency_id]
                for dependency_id in task.get("dependsOnTaskIds", [])
                if dependency_id in template_id_by_source_id
            ]
            if dependencies:
                reusable["dependsOnTaskIds"] = dependencies
        snapshot.append(reusable)
    return snapshot
