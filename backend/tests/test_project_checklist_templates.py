from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

from fastapi.testclient import TestClient

# Database seeding imports the example templates from the repository package.
REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from app.main import create_app  # noqa: E402

from orgflow_studio.project_task_templates import date_from_offset, relative_day_offset  # noqa: E402


def test_template_save_preview_apply_edit_and_restart(tmp_path: Path) -> None:
    db_path = tmp_path / "project-checklist-templates.sqlite3"
    source_task_id = "project_task_seed_nebula"
    with TestClient(create_app(str(db_path))) as client:
        source_task = next(
            task for task in client.get("/api/workspaces/ws_nebula/tasks").json()
            if task["id"] == source_task_id
        )
        assert source_task["checklistItems"] == ["确认上线范围和负责人", "核对验收条件与回退安排"]

        empty_template = client.post(
            "/api/workspaces/ws_nebula/project-checklist-templates",
            json={"actorId": "mem_lin", "name": "空清单", "projectId": "meeting_seed_nebula", "taskIds": []},
        )
        assert empty_template.status_code == 422

        completed = client.patch(
            f"/api/workspaces/ws_nebula/tasks/{source_task_id}",
            json={"actorId": "mem_lin", "status": "completed"},
        )
        assert completed.status_code == 200

        saved = client.post(
            "/api/workspaces/ws_nebula/project-checklist-templates",
            json={
                "actorId": "mem_lin",
                "name": "烟测发布清单",
                "projectId": "meeting_seed_nebula",
                "taskIds": [source_task_id],
            },
        )
        assert saved.status_code == 201
        template = saved.json()
        template_id = template["id"]
        assert template["tasks"] == [{
            "id": "task_1",
            "templateTaskId": "task_1",
            "title": "确认上线清单",
            "sourcePassage": "周牧野将在 2026-12-11 前确认上线清单。",
            "checklistItems": ["确认上线范围和负责人", "核对验收条件与回退安排"],
            "assigneeId": "",
            "assigneeName": "",
            "dueDateOffsetDays": None,
            "taskOrder": 1,
            "groupName": "",
            "dependsOnTaskIds": [],
        }]

        changed_source = client.patch(
            f"/api/workspaces/ws_nebula/tasks/{source_task_id}",
            json={
                "actorId": "mem_lin",
                "title": "源项目独立修改",
                "sourcePassage": "源项目的新说明。",
                "checklistItems": ["源项目的新检查项"],
            },
        )
        assert changed_source.status_code == 200

        project = client.post(
            "/api/workspaces/ws_nebula/meetings",
            json={
                "title": "模板套用目标项目",
                "meetingDate": "2026-12-20",
                "notes": "",
                "createdBy": "mem_lin",
            },
        )
        assert project.status_code == 201
        project_id = project.json()["id"]
        edited_task = {
            "id": "task_1",
            "title": "调整后的上线检查",
            "sourcePassage": "新的项目说明。",
            "checklistItems": [" 复核最终交付 ", "", "确认回滚方案"],
            "assigneeId": "mem_lin",
            "dueDateOffsetDays": 3,
        }
        apply_payload = {
            "actorId": "mem_lin",
            "projectStartDate": "2026-12-20",
            "tasks": [edited_task],
        }
        preview = client.post(
            f"/api/workspaces/ws_nebula/project-checklist-templates/{template_id}/preview",
            json=apply_payload,
        )
        assert preview.status_code == 200
        draft = preview.json()["tasks"][0]
        assert (draft["title"], draft["assigneeId"], draft["assigneeName"]) == (
            "调整后的上线检查", "mem_lin", "林知夏"
        )
        assert draft["dueDate"] == "2026-12-23"
        assert draft["sourcePassage"] == "新的项目说明。"
        assert draft["checklistItems"] == ["复核最终交付", "确认回滚方案"]

        applied = client.post(
            f"/api/workspaces/ws_nebula/project-checklist-templates/{template_id}/apply",
            json={"projectId": project_id, **apply_payload},
        )
        assert applied.status_code == 201
        created = applied.json()["created"][0]
        assert created["status"] == "open"
        assert created["dueDate"] == "2026-12-23"
        assert created["meetingId"] == project_id
        assert created["sourcePassage"] == "新的项目说明。"
        assert created["checklistItems"] == ["复核最终交付", "确认回滚方案"]

        edited = client.patch(
            f"/api/workspaces/ws_nebula/tasks/{created['id']}",
            json={
                "actorId": "mem_lin",
                "title": "已修改并完成的任务",
                "assigneeId": "mem_zhou",
                "checklistItems": ["已核对"],
                "status": "completed",
            },
        )
        assert edited.status_code == 200
        assert (edited.json()["title"], edited.json()["assigneeId"], edited.json()["status"]) == (
            "已修改并完成的任务", "mem_zhou", "completed"
        )

        listed_template = next(
            item for item in client.get(
                "/api/workspaces/ws_nebula/project-checklist-templates"
            ).json() if item["id"] == template_id
        )
        assert listed_template["tasks"] == template["tasks"]
        persisted_source = next(
            task for task in client.get("/api/workspaces/ws_nebula/tasks").json()
            if task["id"] == source_task_id
        )
        assert persisted_source["title"] == "源项目独立修改"
        assert persisted_source["checklistItems"] == ["源项目的新检查项"]
        assert persisted_source["status"] == "completed"

    with TestClient(create_app(str(db_path))) as restarted_client:
        persisted_template = next(
            item for item in restarted_client.get(
                "/api/workspaces/ws_nebula/project-checklist-templates"
            ).json() if item["id"] == template_id
        )
        assert persisted_template["tasks"] == template["tasks"]
        reapplied = restarted_client.post(
            f"/api/workspaces/ws_nebula/project-checklist-templates/{template_id}/apply",
            json={
                "projectId": project_id,
                "actorId": "mem_lin",
                "projectStartDate": "2026-12-22",
                "tasks": [{
                    "id": "task_1",
                    "title": "重启后再次套用",
                    "assigneeId": "mem_zhou",
                    "dueDateOffsetDays": 1,
                }],
            },
        )
        assert reapplied.status_code == 201
        second_task = reapplied.json()["created"][0]
        assert (second_task["title"], second_task["dueDate"], second_task["status"]) == (
            "重启后再次套用", "2026-12-23", "open"
        )
        assert second_task["taskOrder"] > created["taskOrder"]
        assert second_task["checklistItems"] == template["tasks"][0]["checklistItems"]


def test_relative_dates_allow_negative_and_empty_offsets() -> None:
    project_start = date(2026, 12, 20)
    assert relative_day_offset(project_start, date(2026, 12, 18)) == -2
    assert date_from_offset(project_start, -2) == date(2026, 12, 18)
    assert date_from_offset(project_start, None) is None
    assert relative_day_offset(project_start, None) is None


def test_template_preserves_task_order_and_appends_to_project(tmp_path: Path) -> None:
    with TestClient(create_app(str(tmp_path / "task-order.sqlite3"))) as client:
        source = client.post(
            "/api/workspaces/ws_nebula/meetings",
            json={
                "title": "顺序模板来源",
                "meetingDate": "2026-12-01",
                "notes": "先做第一件事。再做第二件事。",
                "createdBy": "mem_lin",
            },
        ).json()
        source_tasks = client.post(
            f"/api/workspaces/ws_nebula/meetings/{source['id']}/tasks",
            json={
                "actorId": "mem_lin",
                "tasks": [
                    {
                        "title": "先做第一件事",
                        "assigneeId": "mem_lin",
                        "dueDate": "2026-12-02",
                        "sourcePassage": "先做第一件事。",
                    },
                    {
                        "title": "再做第二件事",
                        "assigneeId": "mem_lin",
                        "dueDate": "2026-12-03",
                        "sourcePassage": "再做第二件事。",
                    },
                ],
            },
        ).json()["created"]
        assert [(task["title"], task["taskOrder"]) for task in source_tasks] == [
            ("先做第一件事", 1), ("再做第二件事", 2)
        ]

        template = client.post(
            "/api/workspaces/ws_nebula/project-checklist-templates",
            json={
                "actorId": "mem_lin",
                "name": "顺序烟测模板",
                "projectId": source["id"],
                "taskIds": [source_tasks[1]["id"], source_tasks[0]["id"]],
            },
        ).json()
        assert [task["title"] for task in template["tasks"]] == [
            "先做第一件事", "再做第二件事"
        ]

        selected = client.post(
            f"/api/workspaces/ws_nebula/project-checklist-templates/{template['id']}/preview",
            json={
                "actorId": "mem_lin",
                "projectStartDate": "2026-12-10",
                "tasks": [{
                    "id": "task_2",
                    "title": "再做第二件事",
                    "assigneeId": "mem_lin",
                    "dueDateOffsetDays": 2,
                }],
            },
        )
        assert selected.status_code == 200
        assert [task["title"] for task in selected.json()["tasks"]] == ["再做第二件事"]

        target = client.post(
            "/api/workspaces/ws_nebula/meetings",
            json={
                "title": "已有任务的目标项目",
                "meetingDate": "2026-12-10",
                "notes": "已有事项说明。",
                "createdBy": "mem_lin",
            },
        ).json()
        existing = client.post(
            f"/api/workspaces/ws_nebula/meetings/{target['id']}/tasks",
            json={
                "actorId": "mem_lin",
                "tasks": [{
                    "title": "已有事项",
                    "assigneeId": "mem_lin",
                    "dueDate": "2026-12-11",
                    "sourcePassage": "已有事项说明。",
                }],
            },
        ).json()["created"][0]
        applied = client.post(
            f"/api/workspaces/ws_nebula/project-checklist-templates/{template['id']}/apply",
            json={
                "projectId": target["id"],
                "actorId": "mem_lin",
                "projectStartDate": "2026-12-10",
                "tasks": [
                    {"id": "task_1", "title": "先做第一件事", "assigneeId": "mem_lin", "dueDateOffsetDays": 1},
                    {"id": "task_2", "title": "再做第二件事", "assigneeId": "mem_lin", "dueDateOffsetDays": 2},
                ],
            },
        ).json()["created"]
        assert [(task["title"], task["taskOrder"]) for task in applied] == [
            ("先做第一件事", 2), ("再做第二件事", 3)
        ]
        target_tasks = [
            task for task in client.get("/api/workspaces/ws_nebula/tasks").json()
            if task["meetingId"] == target["id"]
        ]
        assert [task["id"] for task in target_tasks] == [
            existing["id"], applied[0]["id"], applied[1]["id"]
        ]


def test_template_edit_copy_delete_and_frozen_instances(tmp_path: Path) -> None:
    with TestClient(create_app(str(tmp_path / "template-operations.sqlite3"))) as client:
        project = client.post(
            "/api/workspaces/ws_nebula/meetings",
            json={
                "title": "模板维护来源",
                "meetingDate": "2026-12-20",
                "notes": "第一项原说明。第二项原说明。",
                "createdBy": "mem_lin",
            },
        ).json()
        source_tasks = client.post(
            f"/api/workspaces/ws_nebula/meetings/{project['id']}/tasks",
            json={
                "actorId": "mem_lin",
                "tasks": [
                    {
                        "title": "第一项",
                        "assigneeId": "mem_lin",
                        "dueDate": "2026-12-21",
                        "sourcePassage": "第一项原说明。",
                    },
                    {
                        "title": "第二项",
                        "assigneeId": "mem_lin",
                        "dueDate": "2026-12-22",
                        "sourcePassage": "第二项原说明。",
                    },
                ],
            },
        ).json()["created"]
        for task, item in zip(source_tasks, ("第一项核对", "第二项核对")):
            response = client.patch(
                f"/api/workspaces/ws_nebula/tasks/{task['id']}",
                json={"actorId": "mem_lin", "checklistItems": [item]},
            )
            assert response.status_code == 200
        template = client.post(
            "/api/workspaces/ws_nebula/project-checklist-templates",
            json={
                "actorId": "mem_lin",
                "name": "交付清单",
                "projectId": project["id"],
                "taskIds": [task["id"] for task in source_tasks],
            },
        ).json()
        target = client.post(
            "/api/workspaces/ws_nebula/meetings",
            json={
                "title": "按模板创建的项目",
                "meetingDate": "2026-12-20",
                "notes": "",
                "createdBy": "mem_lin",
            },
        ).json()
        applied = client.post(
            f"/api/workspaces/ws_nebula/project-checklist-templates/{template['id']}/apply",
            json={
                "actorId": "mem_lin",
                "projectId": target["id"],
                "projectStartDate": "2026-12-20",
                "tasks": [{
                    "id": "task_2",
                    "title": "第二项",
                    "assigneeId": "mem_lin",
                    "dueDateOffsetDays": 2,
                }],
            },
        )
        assert applied.status_code == 201
        created_task = applied.json()["created"][0]
        assert (created_task["title"], created_task["dueDate"]) == ("第二项", "2026-12-22")

        updated = client.patch(
            f"/api/workspaces/ws_nebula/project-checklist-templates/{template['id']}",
            json={
                "actorId": "mem_lin",
                "name": "新版交付清单",
                "tasks": [
                    {
                        "id": "task_2",
                        "title": "更新后的第二项",
                        "sourcePassage": "更新后的说明。",
                        "checklistItems": ["更新后的核对"],
                        "assigneeId": "mem_zhou",
                        "dueDateOffsetDays": 4,
                        "taskOrder": 1,
                    },
                    {
                        "id": "task_1",
                        "title": "第一项",
                        "sourcePassage": "第一项原说明。",
                        "checklistItems": ["第一项核对"],
                        "assigneeId": "mem_lin",
                        "dueDateOffsetDays": 1,
                        "taskOrder": 2,
                    },
                ],
            },
        )
        assert updated.status_code == 200
        assert updated.json()["name"] == "新版交付清单"
        assert [task["title"] for task in updated.json()["tasks"]] == ["更新后的第二项", "第一项"]
        persisted_instance = next(
            task for task in client.get("/api/workspaces/ws_nebula/tasks").json()
            if task["id"] == created_task["id"]
        )
        assert (persisted_instance["title"], persisted_instance["dueDate"]) == (
            "第二项", "2026-12-22"
        )
        assert persisted_instance["sourcePassage"] == "第二项原说明。"
        assert persisted_instance["checklistItems"] == ["第二项核对"]

        copied = client.post(
            f"/api/workspaces/ws_nebula/project-checklist-templates/{template['id']}/copy",
            json={"actorId": "mem_lin"},
        )
        assert copied.status_code == 201
        assert copied.json()["name"] == "新版交付清单（副本）"
        assert copied.json()["tasks"] == updated.json()["tasks"]
        deleted = client.request(
            "DELETE",
            f"/api/workspaces/ws_nebula/project-checklist-templates/{copied.json()['id']}",
            json={"actorId": "mem_lin"},
        )
        assert deleted.status_code == 204
        remaining_templates = client.get(
            "/api/workspaces/ws_nebula/project-checklist-templates"
        ).json()
        assert template["id"] in {item["id"] for item in remaining_templates}
        assert copied.json()["id"] not in {item["id"] for item in remaining_templates}


def test_template_update_validates_dependencies_and_preserves_unassigned_tasks(tmp_path: Path) -> None:
    with TestClient(create_app(str(tmp_path / "template-update-dependencies.sqlite3"))) as client:
        source = client.post(
            "/api/workspaces/ws_nebula/meetings",
            json={
                "title": "模板依赖来源",
                "meetingDate": "2026-12-20",
                "notes": "准备工作。完成交付。",
                "createdBy": "mem_lin",
            },
        ).json()
        source_tasks = client.post(
            f"/api/workspaces/ws_nebula/meetings/{source['id']}/tasks",
            json={
                "actorId": "mem_lin",
                "tasks": [
                    {
                        "title": "准备工作",
                        "assigneeId": "mem_lin",
                        "dueDate": "2026-12-21",
                        "sourcePassage": "准备工作。",
                    },
                    {
                        "title": "完成交付",
                        "assigneeId": "mem_lin",
                        "dueDate": "2026-12-22",
                        "sourcePassage": "完成交付。",
                    },
                ],
            },
        ).json()["created"]
        template = client.post(
            "/api/workspaces/ws_nebula/project-checklist-templates",
            json={
                "actorId": "mem_lin",
                "name": "依赖清单",
                "projectId": source["id"],
                "taskIds": [task["id"] for task in source_tasks],
            },
        ).json()

        def update_payload(dependencies: list[list[str]]) -> dict[str, object]:
            return {
                "actorId": "mem_lin",
                "name": "依赖清单",
                "tasks": [
                    {
                        "id": task["id"],
                        "title": task["title"],
                        "sourcePassage": task["sourcePassage"],
                        "checklistItems": task["checklistItems"],
                        "assigneeId": "mem_lin",
                        "dueDateOffsetDays": task["dueDateOffsetDays"],
                        "taskOrder": index,
                        "dependsOnTaskIds": dependencies[index - 1],
                    }
                    for index, task in enumerate(template["tasks"], start=1)
                ],
            }

        invalid_dependencies = [
            ([], ["missing_template_task"]),
            ([], ["task_2", "task_2"]),
            (["task_1"], []),
            (["task_2"], ["task_1"]),
        ]
        for dependencies in invalid_dependencies:
            response = client.patch(
                f"/api/workspaces/ws_nebula/project-checklist-templates/{template['id']}",
                json=update_payload(dependencies),
            )
            assert response.status_code == 422

        persisted = next(
            item for item in client.get(
                "/api/workspaces/ws_nebula/project-checklist-templates"
            ).json() if item["id"] == template["id"]
        )
        assert persisted["tasks"] == template["tasks"]

        valid_payload = update_payload(([], ["task_1"]))
        for task in valid_payload["tasks"]:
            task["assigneeId"] = ""
        updated = client.patch(
            f"/api/workspaces/ws_nebula/project-checklist-templates/{template['id']}",
            json=valid_payload,
        )
        assert updated.status_code == 200
        assert [task["dependsOnTaskIds"] for task in updated.json()["tasks"]] == [
            [], ["task_1"],
        ]
        assert [(task["assigneeId"], task["assigneeName"]) for task in updated.json()["tasks"]] == [
            ("", ""), ("", ""),
        ]

        target = client.post(
            "/api/workspaces/ws_nebula/meetings",
            json={
                "title": "模板依赖目标",
                "meetingDate": "2026-12-25",
                "notes": "",
                "createdBy": "mem_lin",
            },
        ).json()
        apply_payload = {
            "actorId": "mem_lin",
            "projectStartDate": "2026-12-25",
            "tasks": [
                {
                    "id": task["id"],
                    "title": task["title"],
                    "assigneeId": task["assigneeId"],
                    "dueDateOffsetDays": task["dueDateOffsetDays"],
                }
                for task in updated.json()["tasks"]
            ],
        }
        preview = client.post(
            f"/api/workspaces/ws_nebula/project-checklist-templates/{template['id']}/preview",
            json=apply_payload,
        )
        assert preview.status_code == 200
        assert [task["dependsOnTaskIds"] for task in preview.json()["tasks"]] == [
            [], ["task_1"],
        ]

        applied = client.post(
            f"/api/workspaces/ws_nebula/project-checklist-templates/{template['id']}/apply",
            json={"projectId": target["id"], **apply_payload},
        )
        assert applied.status_code == 201
        created = applied.json()["created"]
        assert [task["dependsOnTaskIds"] for task in created] == [
            [], [created[0]["id"]],
        ]
        assert all(not task["assigneeId"] and not task["assigneeName"] for task in created)


def test_template_preserves_groups_and_dependencies_without_source_state(tmp_path: Path) -> None:
    with TestClient(create_app(str(tmp_path / "template-structure.sqlite3"))) as client:
        source = client.post(
            "/api/workspaces/ws_nebula/meetings",
            json={
                "title": "季度交付来源",
                "meetingDate": "2026-12-20",
                "notes": "梳理交付范围。完成验收检查。",
                "createdBy": "mem_lin",
            },
        ).json()
        source_tasks = client.post(
            f"/api/workspaces/ws_nebula/meetings/{source['id']}/tasks",
            json={
                "actorId": "mem_lin",
                "tasks": [
                    {
                        "title": "梳理交付范围",
                        "assigneeId": "mem_zhou",
                        "dueDate": "2026-12-21",
                        "sourcePassage": "梳理交付范围。",
                    },
                    {
                        "title": "完成验收检查",
                        "assigneeId": "mem_lin",
                        "dueDate": "2026-12-23",
                        "sourcePassage": "完成验收检查。",
                    },
                ],
            },
        ).json()["created"]
        first_task, second_task = source_tasks
        for task, edits in zip(
            source_tasks,
            (
                {"groupName": "准备", "checklistItems": ["确认范围"]},
                {
                    "groupName": "验收",
                    "checklistItems": ["核对结果", "记录问题"],
                    "dependsOnTaskIds": [first_task["id"]],
                },
            ),
        ):
            updated = client.patch(
                f"/api/workspaces/ws_nebula/tasks/{task['id']}",
                json={"actorId": "mem_lin", **edits},
            )
            assert updated.status_code == 200
        completed = client.patch(
            f"/api/workspaces/ws_nebula/tasks/{first_task['id']}",
            json={"actorId": "mem_lin", "status": "completed"},
        )
        assert completed.status_code == 200

        saved = client.post(
            "/api/workspaces/ws_nebula/project-checklist-templates",
            json={
                "actorId": "mem_lin",
                "name": "季度交付模板",
                "projectId": source["id"],
                "taskIds": [first_task["id"], second_task["id"]],
            },
        )
        assert saved.status_code == 201
        template = saved.json()
        assert [(task["groupName"], task["checklistItems"]) for task in template["tasks"]] == [
            ("准备", ["确认范围"]),
            ("验收", ["核对结果", "记录问题"]),
        ]
        assert template["tasks"][1]["dependsOnTaskIds"] == ["task_1"]
        assert all(
            not task["assigneeId"] and not task["assigneeName"]
            and task["dueDateOffsetDays"] is None
            for task in template["tasks"]
        )

        target = client.post(
            "/api/workspaces/ws_nebula/meetings",
            json={
                "title": "季度交付新项目",
                "meetingDate": "2027-01-10",
                "notes": "",
                "createdBy": "mem_lin",
            },
        ).json()
        draft_tasks = [
            {
                "id": task["id"],
                "title": task["title"],
                "assigneeId": "",
                "dueDateOffsetDays": None,
            }
            for task in template["tasks"]
        ]
        preview = client.post(
            f"/api/workspaces/ws_nebula/project-checklist-templates/{template['id']}/preview",
            json={
                "actorId": "mem_lin",
                "projectStartDate": "2027-01-10",
                "tasks": draft_tasks,
            },
        )
        assert preview.status_code == 200
        assert [task["dependsOnTaskIds"] for task in preview.json()["tasks"]] == [[], ["task_1"]]
        assert [(task["assigneeId"], task["dueDate"]) for task in preview.json()["tasks"]] == [
            ("", ""), ("", ""),
        ]

        applied = client.post(
            f"/api/workspaces/ws_nebula/project-checklist-templates/{template['id']}/apply",
            json={
                "projectId": target["id"],
                "actorId": "mem_lin",
                "projectStartDate": "2027-01-10",
                "tasks": draft_tasks,
            },
        )
        assert applied.status_code == 201
        created = applied.json()["created"]
        assert [task["groupName"] for task in created] == ["准备", "验收"]
        assert [task["dependsOnTaskIds"] for task in created] == [[], [created[0]["id"]]]
        assert all(
            task["status"] == "open" and task["assigneeId"] == "" and task["dueDate"] == ""
            for task in created
        )
        assert [task["checklistItems"] for task in created] == [
            ["确认范围"], ["核对结果", "记录问题"],
        ]

        client.patch(
            f"/api/workspaces/ws_nebula/tasks/{created[0]['id']}",
            json={"actorId": "mem_lin", "title": "新项目中的修改"},
        )
        persisted_source = {
            task["id"]: task for task in client.get("/api/workspaces/ws_nebula/tasks").json()
        }
        assert persisted_source[first_task["id"]]["status"] == "completed"
        assert persisted_source[first_task["id"]]["title"] == "梳理交付范围"
        assert persisted_source[second_task["id"]]["dependsOnTaskIds"] == [first_task["id"]]
