"""项目清单模板的日期换算和任务快照。"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date, timedelta
from typing import Any


def relative_day_offset(project_start: date, due_date: date | None) -> int | None:
    """返回截止日相对项目开始日的天数；没有截止日时返回空值。"""
    return (due_date - project_start).days if due_date else None


def date_from_offset(project_start: date, offset_days: int | None) -> date | None:
    """按项目开始日和相对天数计算截止日。"""
    return project_start + timedelta(days=offset_days) if offset_days is not None else None


def normalize_checklist_items(value: Any) -> list[str]:
    """保留非空检查项，并去掉首尾空格。"""
    if not isinstance(value, list):
        return []
    return [item.strip() for item in value if isinstance(item, str) and item.strip()]


def snapshot_selected_tasks(
    tasks: Sequence[Mapping[str, Any]],
    project_start: date,
) -> list[dict[str, Any]]:
    """将选中任务复制为模板快照，不带原任务 ID、状态、时间或讨论记录。"""
    ordered = sorted(
        enumerate(tasks),
        key=lambda pair: (pair[1].get("taskOrder", pair[0] + 1), pair[0]),
    )
    snapshot = []
    for index, (_, task) in enumerate(ordered, start=1):
        due_value = task.get("dueDate")
        due_date = date.fromisoformat(due_value) if isinstance(due_value, str) and due_value else due_value
        snapshot.append({
            "id": f"task_{index}",
            "title": task["title"],
            "sourcePassage": task.get("sourcePassage", ""),
            "checklistItems": normalize_checklist_items(task.get("checklistItems")),
            "assigneeId": task.get("assigneeId", ""),
            "assigneeName": task.get("assigneeName", ""),
            "dueDateOffsetDays": relative_day_offset(project_start, due_date),
            "taskOrder": index,
        })
    return snapshot
