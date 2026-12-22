from __future__ import annotations

import csv
import io
import sqlite3
from pathlib import Path

import pytest
from app.main import create_app
from fastapi.testclient import TestClient


@pytest.fixture()
def time_app(tmp_path: Path) -> tuple[TestClient, Path]:
    db_path = tmp_path / "time_entries.sqlite3"
    return TestClient(create_app(str(db_path))), db_path


def test_week_records_filter_by_date_and_member_with_workspace_scope(
    time_app: tuple[TestClient, Path],
) -> None:
    client, _ = time_app
    response = client.get(
        "/api/workspaces/ws_nebula/time-entries",
        params={"actorId": "mem_lin", "startDate": "2026-12-07", "endDate": "2026-12-08"},
    )
    assert response.status_code == 200
    entries = response.json()
    assert {(entry["memberId"], entry["date"], entry["durationMinutes"]) for entry in entries} == {
        ("mem_lin", "2026-12-07", 55),
        ("mem_zhou", "2026-12-08", 40),
    }
    assert all(entry["projectName"] == "平台上线准备会" for entry in entries)
    assert all(entry["taskTitle"] == "确认上线清单" for entry in entries)
    project_tasks = client.get("/api/workspaces/ws_nebula/tasks").json()
    assert any(task["id"] == entries[0]["taskId"] for task in project_tasks)

    filtered = client.get(
        "/api/workspaces/ws_nebula/time-entries",
        params={"actorId": "mem_zhou", "memberId": "mem_zhou", "startDate": "2026-12-08", "endDate": "2026-12-08"},
    )
    assert filtered.status_code == 200
    assert [(entry["memberId"], entry["durationMinutes"]) for entry in filtered.json()] == [("mem_zhou", 40)]

    harbor = client.get(
        "/api/workspaces/ws_harbor/time-entries",
        params={"actorId": "mem_gu"},
    )
    assert harbor.status_code == 200
    assert harbor.json() == []
    denied = client.get(
        "/api/workspaces/ws_nebula/time-entries",
        params={"actorId": "mem_gu"},
    )
    assert denied.status_code == 403


def test_report_groups_actual_time_and_exports_matching_csv(
    time_app: tuple[TestClient, Path],
) -> None:
    client, db_path = time_app
    with sqlite3.connect(db_path) as db:
        db.execute(
            "UPDATE project_tasks SET title = ? WHERE id = ?",
            ("=1+1", "project_task_seed_nebula"),
        )
    params = {
        "actorId": "mem_lin",
        "projectId": "meeting_seed_nebula",
        "startDate": "2026-12-07",
        "endDate": "2026-12-08",
    }
    report = client.get("/api/workspaces/ws_nebula/time-entries/report", params=params)
    assert report.status_code == 200
    payload = report.json()
    assert payload["totalRecords"] == 2
    assert payload["totalMinutes"] == 95
    assert [
        (row["projectId"], row["memberId"], row["taskId"], row["recordCount"], row["durationMinutes"])
        for row in payload["groups"]
    ] == [
        ("meeting_seed_nebula", "mem_zhou", "project_task_seed_nebula", 1, 40),
        ("meeting_seed_nebula", "mem_lin", "project_task_seed_nebula", 1, 55),
    ]

    filtered = client.get(
        "/api/workspaces/ws_nebula/time-entries/report",
        params={**params, "memberId": "mem_lin"},
    )
    assert filtered.status_code == 200
    assert filtered.json()["totalMinutes"] == 55
    assert len(filtered.json()["groups"]) == 1

    csv_response = client.get("/api/workspaces/ws_nebula/time-entries/report.csv", params=params)
    assert csv_response.status_code == 200
    assert "text/csv" in csv_response.headers["content-type"]
    rows = list(csv.reader(io.StringIO(csv_response.text.lstrip("\ufeff"))))
    assert rows[0] == ["项目", "项目ID", "成员", "成员ID", "任务", "任务ID", "记录数", "实际用时（分钟）", "实际用时（小时）"]
    assert [(row[3], row[5], row[6], row[7]) for row in rows[1:3]] == [
        ("mem_zhou", "project_task_seed_nebula", "1", "40"),
        ("mem_lin", "project_task_seed_nebula", "1", "55"),
    ]
    assert all(row[4] == "'=1+1" for row in rows[1:3])
    assert rows[-1][0] == "合计"
    assert rows[-1][6:9] == ["2", "95", "1.58"]

    cross_workspace = client.get(
        "/api/workspaces/ws_nebula/time-entries/report",
        params={**params, "actorId": "mem_gu"},
    )
    assert cross_workspace.status_code == 403


def test_timer_manual_entry_personal_edits_and_restart_persistence(
    time_app: tuple[TestClient, Path],
) -> None:
    client, db_path = time_app
    created_task = client.post(
        "/api/workspaces/ws_nebula/meetings/meeting_seed_nebula/tasks",
        json={"actorId": "mem_xu", "tasks": [{
            "title": "复核发布准备",
            "assigneeId": "mem_xu",
            "dueDate": "2026-12-11",
            "sourcePassage": "复盘试点发布情况。",
        }]},
    )
    assert created_task.status_code == 201
    task_id = created_task.json()["created"][0]["id"]
    started = client.post(
        "/api/workspaces/ws_nebula/time-entries/start",
        json={"actorId": "mem_xu", "taskId": task_id},
    )
    assert started.status_code in (200, 201)
    running = started.json()
    assert running["status"] == "running"
    assert running["taskId"] == task_id
    assert running["taskTitle"] == "复核发布准备"
    visible_running = client.get(
        "/api/workspaces/ws_nebula/time-entries",
        params={"actorId": "mem_xu", "memberId": "mem_xu"},
    )
    assert visible_running.status_code == 200
    assert any(entry["id"] == running["id"] and entry["status"] == "running" for entry in visible_running.json())
    assert client.delete(
        f"/api/workspaces/ws_nebula/time-entries/{running['id']}",
        params={"actorId": "mem_xu"},
    ).status_code == 409

    duplicate = client.post(
        "/api/workspaces/ws_nebula/time-entries/start",
        json={"actorId": "mem_xu", "taskId": task_id},
    )
    assert duplicate.status_code == 409

    stopped = client.post(
        f"/api/workspaces/ws_nebula/time-entries/{running['id']}/stop",
        json={"actorId": "mem_xu", "description": "完成上线检查并记录问题"},
    )
    assert stopped.status_code == 200
    assert stopped.json()["status"] == "completed"
    assert stopped.json()["durationMinutes"] >= 1
    assert stopped.json()["description"] == "完成上线检查并记录问题"
    stopped_again = client.post(
        f"/api/workspaces/ws_nebula/time-entries/{running['id']}/stop",
        json={"actorId": "mem_xu", "description": "重复停止"},
    )
    assert stopped_again.status_code == 409

    manual = client.post(
        "/api/workspaces/ws_nebula/time-entries",
        json={
            "actorId": "mem_xu",
            "taskId": task_id,
            "date": "2026-12-02",
            "durationMinutes": 35,
            "description": "补录接口联调历史工作",
        },
    )
    assert manual.status_code in (200, 201)
    historical = manual.json()
    listed_manual = client.get(
        "/api/workspaces/ws_nebula/time-entries",
        params={
            "actorId": "mem_xu",
            "memberId": "mem_xu",
            "projectId": "meeting_seed_nebula",
            "startDate": "2026-12-02",
            "endDate": "2026-12-02",
        },
    )
    assert listed_manual.status_code == 200
    assert [entry["id"] for entry in listed_manual.json()] == [historical["id"]]
    manual_report = client.get(
        "/api/workspaces/ws_nebula/time-entries/report",
        params={
            "actorId": "mem_xu",
            "memberId": "mem_xu",
            "projectId": "meeting_seed_nebula",
            "startDate": "2026-12-02",
            "endDate": "2026-12-02",
        },
    )
    assert manual_report.status_code == 200
    assert manual_report.json()["totalRecords"] == 1
    assert manual_report.json()["totalMinutes"] == 35
    assert manual_report.json()["groups"][0]["taskId"] == task_id

    forbidden_edit = client.put(
        f"/api/workspaces/ws_nebula/time-entries/{historical['id']}",
        json={
            "actorId": "mem_zhou",
            "date": "2026-12-02",
            "durationMinutes": 50,
            "description": "尝试修改他人记录",
        },
    )
    assert forbidden_edit.status_code == 403

    edited = client.put(
        f"/api/workspaces/ws_nebula/time-entries/{historical['id']}",
        json={
            "actorId": "mem_xu",
            "date": "2026-12-01",
            "durationMinutes": 45,
            "description": "修正历史联调记录",
        },
    )
    assert edited.status_code == 200
    assert edited.json()["date"] == "2026-12-01"
    assert edited.json()["durationMinutes"] == 45

    outsider_task = client.post(
        "/api/workspaces/ws_nebula/time-entries",
        json={
            "actorId": "mem_xu",
            "taskId": "missing_or_cross_workspace_task",
            "date": "2026-12-01",
            "durationMinutes": 15,
            "description": "越界任务记录",
        },
    )
    assert outsider_task.status_code == 404

    client.close()
    restarted = TestClient(create_app(str(db_path)))
    records = restarted.get(
        "/api/workspaces/ws_nebula/time-entries",
        params={"actorId": "mem_xu", "memberId": "mem_xu"},
    )
    assert records.status_code == 200
    by_id = {entry["id"]: entry for entry in records.json()}
    assert by_id[running["id"]]["description"] == "完成上线检查并记录问题"
    assert by_id[historical["id"]]["description"] == "修正历史联调记录"
    assert by_id[historical["id"]]["durationMinutes"] == 45
    persisted_report = restarted.get(
        "/api/workspaces/ws_nebula/time-entries/report",
        params={
            "actorId": "mem_xu",
            "memberId": "mem_xu",
            "projectId": "meeting_seed_nebula",
            "startDate": "2026-12-01",
            "endDate": "2026-12-01",
        },
    )
    assert persisted_report.status_code == 200
    assert persisted_report.json()["totalRecords"] == 1
    assert persisted_report.json()["totalMinutes"] == 45

    deleted = restarted.delete(
        f"/api/workspaces/ws_nebula/time-entries/{historical['id']}",
        params={"actorId": "mem_xu"},
    )
    assert deleted.status_code in (200, 204)
    assert restarted.get(
        "/api/workspaces/ws_nebula/time-entries",
        params={"actorId": "mem_xu", "memberId": "mem_xu", "startDate": "2026-12-01", "endDate": "2026-12-01"},
    ).json() == []
