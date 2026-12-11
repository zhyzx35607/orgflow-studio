from datetime import date

from orgflow_studio.task_templates import snapshot_selected_tasks


def test_task_template_snapshot_keeps_reusable_fields_without_runtime_state() -> None:
    template = snapshot_selected_tasks(
        [{
            "id": "task_from_source",
            "title": "上线检查",
            "sourcePassage": "核对发布范围。",
            "checklistItems": [" 验收范围 ", "", None],
            "assigneeId": "mem_zhou",
            "assigneeName": "周牧野",
            "dueDate": "2026-12-13",
            "status": "completed",
            "meetingId": "source_project",
            "dependsOnTaskIds": ["another_source_task"],
            "startDate": "2026-12-10",
            "endDate": "2026-12-12",
        }],
        date(2026, 12, 10),
    )[0]

    assert template == {
        "id": "task_1",
        "title": "上线检查",
        "sourcePassage": "核对发布范围。",
        "checklistItems": ["验收范围"],
        "assigneeId": "mem_zhou",
        "assigneeName": "周牧野",
        "dueDateOffsetDays": 3,
        "taskOrder": 1,
    }
