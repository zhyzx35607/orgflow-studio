from __future__ import annotations

import json
from pathlib import Path

from app.main import create_app
from fastapi.testclient import TestClient


class ModelResponse:
    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict:
        return {
            "choices": [{
                "message": {
                    "content": json.dumps({
                        "actions": [
                            {
                                "title": "整理试点反馈",
                                "sourcePassage": "林知夏整理试点反馈，截止日期 2026-12-12。",
                                "assigneeId": "mem_lin",
                                "dueDate": "2026-12-12",
                            },
                            {
                                "title": "同步团队",
                                "sourcePassage": "整理反馈并同步团队。",
                                "assigneeId": "mem_zhou",
                                "dueDate": "2026-12-15",
                            },
                            {
                                "title": "虚构任务",
                                "sourcePassage": "模型编造的纪要原文。",
                            },
                        ],
                    }, ensure_ascii=False),
                },
            }],
        }


def test_meeting_notes_create_only_confirmed_project_tasks(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("ORGFLOW_LLM_BASE_URL", raising=False)
    db_path = tmp_path / "meeting-tasks.sqlite3"
    notes = (
        "会议结论：林知夏整理试点反馈，截止日期 2026-12-12。\n"
        "周牧野复核上线清单，截止日期 2026-12-15。\n"
        "下一次会议讨论发布安排。"
    )
    with TestClient(create_app(str(db_path))) as client:
        existing_tasks = client.get("/api/workspaces/ws_nebula/tasks").json()
        meeting = client.post(
            "/api/workspaces/ws_nebula/meetings",
            json={
                "title": "试点复盘",
                "meetingDate": "2026-12-06",
                "notes": notes,
                "createdBy": "mem_lin",
            },
        ).json()
        base = f"/api/workspaces/ws_nebula/meetings/{meeting['id']}"

        extraction = client.post(f"{base}/extract-actions")
        assert extraction.status_code == 200
        assert extraction.json()["configured"] is False
        assert extraction.json()["actions"] == []
        assert client.get("/api/workspaces/ws_nebula/tasks").json() == existing_tasks

        rejected = client.post(
            f"{base}/tasks",
            json={
                "actorId": "mem_lin",
                "tasks": [{
                    "title": "未在纪要中的任务",
                    "assigneeId": "mem_zhou",
                    "dueDate": "2026-12-15",
                    "sourcePassage": "这句话不在纪要中",
                }],
            },
        )
        assert rejected.status_code == 422
        assert client.get("/api/workspaces/ws_nebula/tasks").json() == existing_tasks

        confirmed = client.post(
            f"{base}/tasks",
            json={
                "actorId": "mem_lin",
                "tasks": [
                    {
                        "title": "整理试点反馈",
                        "assigneeId": "mem_lin",
                        "dueDate": "2026-12-12",
                        "sourcePassage": "林知夏整理试点反馈，截止日期 2026-12-12。",
                    },
                    {
                        "title": "复核上线清单",
                        "assigneeId": "mem_zhou",
                        "dueDate": "2026-12-15",
                        "sourcePassage": "周牧野复核上线清单，截止日期 2026-12-15。",
                    },
                ],
            },
        )
        assert confirmed.status_code == 201
        created = confirmed.json()["created"]
        assert [task["title"] for task in created] == ["整理试点反馈", "复核上线清单"]
        assert len(client.get("/api/workspaces/ws_nebula/tasks").json()) == len(existing_tasks) + 2

    with TestClient(create_app(str(db_path))) as restarted_client:
        tasks = restarted_client.get("/api/workspaces/ws_nebula/tasks").json()
        created_tasks = [task for task in tasks if task["meetingId"] == meeting["id"]]
        assert len(created_tasks) == 2
        assert {task["sourcePassage"] for task in created_tasks} == {
            "林知夏整理试点反馈，截止日期 2026-12-12。",
            "周牧野复核上线清单，截止日期 2026-12-15。",
        }
        assert all(task["meetingTitle"] == "试点复盘" for task in created_tasks)


def test_project_task_detail_matches_list_and_is_workspace_scoped(tmp_path: Path) -> None:
    with TestClient(create_app(str(tmp_path / "project-task-detail.sqlite3"))) as client:
        meeting = client.get("/api/workspaces/ws_nebula/meetings/meeting_seed_nebula").json()
        created = client.post(
            f"/api/workspaces/ws_nebula/meetings/{meeting['id']}/tasks",
            json={
                "actorId": "mem_lin",
                "tasks": [{
                    "title": "核对详情接口",
                    "assigneeId": "mem_lin",
                    "dueDate": "2026-12-20",
                    "sourcePassage": "复盘试点发布情况。",
                }],
            },
        )
        assert created.status_code == 201
        task = created.json()["created"][0]
        task_id = task["id"]

        listed = client.get("/api/workspaces/ws_nebula/tasks?actorId=mem_lin")
        assert listed.status_code == 200
        list_task = next(item for item in listed.json() if item["id"] == task_id)
        detail = client.get(f"/api/workspaces/ws_nebula/tasks/{task_id}?actorId=mem_lin")
        assert detail.status_code == 200
        assert detail.json() == list_task
        assert detail.json()["id"] == task_id
        assert detail.json()["title"] == "核对详情接口"
        assert detail.json()["status"] == "open"

        assert client.get(f"/api/workspaces/ws_harbor/tasks/{task_id}").status_code == 404
        assert client.get("/api/workspaces/ws_nebula/tasks/task_missing").status_code == 404


def test_configured_extractor_requires_exact_passage_and_explicit_owner_date(
    tmp_path: Path,
    monkeypatch,
) -> None:
    monkeypatch.setenv("ORGFLOW_LLM_BASE_URL", "https://model.example/v1")
    monkeypatch.setattr("app.meeting_action_extractor.httpx.post", lambda *args, **kwargs: ModelResponse())
    with TestClient(create_app(str(tmp_path / "model-meeting.sqlite3"))) as client:
        meeting = client.post(
            "/api/workspaces/ws_nebula/meetings",
            json={
                "title": "试点复盘",
                "meetingDate": "2026-12-06",
                "notes": "林知夏整理试点反馈，截止日期 2026-12-12。\n整理反馈并同步团队。",
                "createdBy": "mem_lin",
            },
        ).json()
        result = client.post(
            f"/api/workspaces/ws_nebula/meetings/{meeting['id']}/extract-actions"
        ).json()

    assert result["configured"] is True
    assert len(result["actions"]) == 2
    assert result["actions"][0]["assigneeId"] == "mem_lin"
    assert result["actions"][0]["dueDate"] == "2026-12-12"
    assert result["actions"][1]["assigneeId"] is None
    assert result["actions"][1]["dueDate"] is None
