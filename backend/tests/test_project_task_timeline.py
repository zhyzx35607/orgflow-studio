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

        scheduled = client.patch(
            f"/api/workspaces/ws_nebula/tasks/{task['id']}",
            json={"actorId": "mem_lin", "startDate": "2026-12-10", "endDate": "2026-12-12"},
        )
        assert scheduled.status_code == 200
        assert (scheduled.json()["startDate"], scheduled.json()["endDate"]) == (
            "2026-12-10", "2026-12-12"
        )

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
            "2026-12-10", "2026-12-12", "2026-12-18"
        )
