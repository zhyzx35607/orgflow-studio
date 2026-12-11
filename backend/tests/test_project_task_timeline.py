from __future__ import annotations

from pathlib import Path

from app.main import create_app
from fastapi.testclient import TestClient


def test_project_task_schedule_persists_and_uses_existing_edit_permission(tmp_path: Path) -> None:
    db_path = tmp_path / "project-timeline.sqlite3"
    with TestClient(create_app(str(db_path))) as client:
        meeting = client.post(
            "/api/workspaces/ws_nebula/meetings",
            json={
                "title": "时间线验证",
                "meetingDate": "2026-12-08",
                "notes": "复核项目计划。",
                "createdBy": "mem_lin",
            },
        ).json()
        created = client.post(
            f"/api/workspaces/ws_nebula/meetings/{meeting['id']}/tasks",
            json={
                "actorId": "mem_lin",
                "tasks": [{
                    "title": "复核项目计划",
                    "assigneeId": "mem_xu",
                    "dueDate": "2026-12-18",
                    "sourcePassage": "复核项目计划。",
                }],
            },
        )
        assert created.status_code == 201
        task = created.json()["created"][0]
        assert task["startDate"] is None and task["endDate"] is None

        completed = client.patch(
            f"/api/workspaces/ws_nebula/tasks/{task['id']}",
            json={"actorId": "mem_xu", "status": "completed"},
        )
        assert completed.status_code == 200
        assert completed.json()["status"] == "completed"
        rescheduled = client.patch(
            f"/api/workspaces/ws_nebula/tasks/{task['id']}",
            json={"actorId": "mem_xu", "dueDate": "2026-12-21"},
        )
        assert rescheduled.status_code == 200
        assert rescheduled.json()["dueDate"] == "2026-12-21"
        assigned_task_edit = client.patch(
            f"/api/workspaces/ws_nebula/tasks/{task['id']}",
            json={"actorId": "mem_xu", "title": "未经授权的标题修改"},
        )
        assert assigned_task_edit.status_code == 403

        scheduled = client.patch(
            f"/api/workspaces/ws_nebula/tasks/{task['id']}",
            json={"actorId": "mem_lin", "startDate": "2026-12-10", "endDate": "2026-12-12"},
        )
        assert scheduled.status_code == 200
        assert (scheduled.json()["startDate"], scheduled.json()["endDate"]) == (
            "2026-12-10", "2026-12-12"
        )

        deadline = client.patch(
            f"/api/workspaces/ws_nebula/tasks/{task['id']}",
            json={"actorId": "mem_lin", "dueDate": "2026-12-20"},
        )
        assert deadline.status_code == 200
        assert deadline.json()["dueDate"] == "2026-12-20"
        invalid_deadline = client.patch(
            f"/api/workspaces/ws_nebula/tasks/{task['id']}",
            json={"actorId": "mem_lin", "dueDate": "not-a-date"},
        )
        assert invalid_deadline.status_code == 422

        denied = client.patch(
            f"/api/workspaces/ws_nebula/tasks/{task['id']}",
            json={"actorId": "mem_xu", "startDate": "2026-12-11", "endDate": "2026-12-12"},
        )
        assert denied.status_code == 403
        missing_actor = client.patch(
            f"/api/workspaces/ws_nebula/tasks/{task['id']}",
            json={"actorId": "", "startDate": "2026-12-11", "endDate": "2026-12-12"},
        )
        assert missing_actor.status_code == 403
        partial = client.patch(
            f"/api/workspaces/ws_nebula/tasks/{task['id']}",
            json={"actorId": "mem_lin", "startDate": "2026-12-11", "endDate": None},
        )
        assert partial.status_code == 422
        invalid = client.patch(
            f"/api/workspaces/ws_nebula/tasks/{task['id']}",
            json={"actorId": "mem_lin", "startDate": "2026-12-13", "endDate": "2026-12-12"},
        )
        assert invalid.status_code == 422

    with TestClient(create_app(str(db_path))) as restarted_client:
        tasks = restarted_client.get("/api/workspaces/ws_nebula/tasks").json()
        persisted_task = next(item for item in tasks if item["id"] == task["id"])
        assert (persisted_task["startDate"], persisted_task["endDate"], persisted_task["dueDate"]) == (
            "2026-12-10", "2026-12-12", "2026-12-20"
        )


def test_project_task_dependencies_persist_and_reject_cycles(tmp_path: Path) -> None:
    db_path = tmp_path / "project-dependencies.sqlite3"
    with TestClient(create_app(str(db_path))) as client:
        meeting = client.post(
            "/api/workspaces/ws_nebula/meetings",
            json={"title": "任务依赖验证", "meetingDate": "2026-12-08", "notes": "准备数据 完成开发 发布上线", "createdBy": "mem_lin"},
        ).json()
        created = client.post(
            f"/api/workspaces/ws_nebula/meetings/{meeting['id']}/tasks",
            json={
                "actorId": "mem_lin",
                "tasks": [
                    {"title": title, "assigneeId": "mem_xu", "dueDate": "2026-12-18", "sourcePassage": title}
                    for title in ("准备数据", "完成开发", "发布上线")
                ],
            },
        ).json()["created"]
        first, second, third = created

        linked = client.patch(
            f"/api/workspaces/ws_nebula/tasks/{second['id']}",
            json={"actorId": "mem_lin", "dependsOnTaskIds": [first["id"]]},
        )
        assert linked.status_code == 200
        assert linked.json()["dependsOnTaskIds"] == [first["id"]]
        linked = client.patch(
            f"/api/workspaces/ws_nebula/tasks/{third['id']}",
            json={"actorId": "mem_lin", "dependsOnTaskIds": [second["id"]]},
        )
        assert linked.status_code == 200

        # The API returns the persisted dependency graph and current status in
        # the same shape used by the task list, so clients can recompute readiness.
        listed = {
            task["id"]: task
            for task in client.get("/api/workspaces/ws_nebula/tasks").json()
        }
        assert listed[second["id"]]["dependsOnTaskIds"] == [first["id"]]
        assert listed[first["id"]]["status"] == "open"

        completed = client.patch(
            f"/api/workspaces/ws_nebula/tasks/{first['id']}",
            json={"actorId": "mem_xu", "status": "completed"},
        )
        assert completed.status_code == 200
        assert completed.json()["status"] == "completed"
        after_completion = {
            task["id"]: task
            for task in client.get("/api/workspaces/ws_nebula/tasks").json()
        }
        assert after_completion[second["id"]]["dependsOnTaskIds"] == [first["id"]]
        assert after_completion[first["id"]]["status"] == "completed"

        cycle = client.patch(
            f"/api/workspaces/ws_nebula/tasks/{first['id']}",
            json={"actorId": "mem_lin", "dependsOnTaskIds": [third["id"]]},
        )
        assert cycle.status_code == 422
        assert "循环" in cycle.json()["detail"]

    with TestClient(create_app(str(db_path))) as restarted_client:
        persisted = {task["id"]: task for task in restarted_client.get("/api/workspaces/ws_nebula/tasks").json()}
        assert persisted[second["id"]]["dependsOnTaskIds"] == [first["id"]]
        assert persisted[third["id"]]["dependsOnTaskIds"] == [second["id"]]


def test_project_task_dependencies_must_belong_to_same_project(tmp_path: Path) -> None:
    with TestClient(create_app(str(tmp_path / "project-dependencies-scope.sqlite3"))) as client:
        tasks = []
        for title in ("项目一", "项目二"):
            meeting = client.post(
                "/api/workspaces/ws_nebula/meetings",
                json={"title": title, "meetingDate": "2026-12-08", "notes": title, "createdBy": "mem_lin"},
            ).json()
            task = client.post(
                f"/api/workspaces/ws_nebula/meetings/{meeting['id']}/tasks",
                json={
                    "actorId": "mem_lin",
                    "tasks": [{"title": title, "assigneeId": "mem_xu", "dueDate": "2026-12-18", "sourcePassage": title}],
                },
            ).json()["created"][0]
            tasks.append(task)

        response = client.patch(
            f"/api/workspaces/ws_nebula/tasks/{tasks[1]['id']}",
            json={"actorId": "mem_lin", "dependsOnTaskIds": [tasks[0]["id"]]},
        )
        assert response.status_code == 422
        assert "同一项目" in response.json()["detail"]
