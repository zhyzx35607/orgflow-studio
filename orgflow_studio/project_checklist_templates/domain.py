"""项目清单模板 API 使用的任务快照逻辑。"""

from orgflow_studio.task_templates import (
    date_from_offset,
    normalize_checklist_items,
    relative_day_offset,
)
from orgflow_studio.task_templates import snapshot_selected_tasks as snapshot_tasks


def snapshot_selected_tasks(tasks, project_start):
    """Create a reusable project checklist without copying owners or dates."""
    snapshots = snapshot_tasks(tasks, project_start)
    for task in snapshots:
        task["assigneeId"] = ""
        task["assigneeName"] = ""
        task["dueDateOffsetDays"] = None
    return snapshots

__all__ = [
    "date_from_offset",
    "normalize_checklist_items",
    "relative_day_offset",
    "snapshot_selected_tasks",
]
