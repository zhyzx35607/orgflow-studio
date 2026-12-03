from __future__ import annotations

import sys
from pathlib import Path

from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.main import create_app


def test_leave_request_approval_inclusive_dates_and_employee_list(tmp_path: Path) -> None:
    client = TestClient(create_app(str(tmp_path / "leave.sqlite3")))
    created = client.post(
        "/api/workspaces/ws_nebula/leave-requests",
        json={
            "employeeId": "mem_xu",
            "startDate": "2026-12-24",
            "endDate": "2026-12-26",
            "note": "Family trip",
        },
    )
    assert created.status_code == 201
    request = created.json()
    assert request["inclusiveDays"] == 3
    assert request["status"] == "pending"

    decided = client.post(
        f"/api/workspaces/ws_nebula/leave-requests/{request['id']}/decision",
        json={
            "managerId": "mem_zhou",
            "decision": "approved",
            "decisionNote": "Approved. Enjoy your trip.",
        },
    )
    assert decided.status_code == 200
    assert decided.json()["status"] == "approved"
    assert decided.json()["decisionNote"] == "Approved. Enjoy your trip."
    listed = client.get("/api/workspaces/ws_nebula/leave-requests?employeeId=mem_xu")
    assert [row["id"] for row in listed.json()] == [request["id"]]


def test_leave_request_decline_same_day_range_and_workspace_isolation(tmp_path: Path) -> None:
    client = TestClient(create_app(str(tmp_path / "leave.sqlite3")))
    created = client.post(
        "/api/workspaces/ws_nebula/leave-requests",
        json={
            "employeeId": "mem_xu",
            "startDate": "2026-12-24",
            "endDate": "2026-12-24",
            "note": "Appointment",
        },
    )
    request = created.json()
    assert request["inclusiveDays"] == 1

    declined = client.post(
        f"/api/workspaces/ws_nebula/leave-requests/{request['id']}/decision",
        json={"managerId": "mem_zhou", "decision": "declined", "decisionNote": "Please choose another date."},
    )
    assert declined.status_code == 200
    assert declined.json()["status"] == "declined"
    assert client.get("/api/workspaces/ws_harbor/leave-requests").json() == []
    cross_workspace = client.post(
        f"/api/workspaces/ws_harbor/leave-requests/{request['id']}/decision",
        json={"managerId": "mem_gu", "decision": "approved", "decisionNote": "Approved"},
    )
    assert cross_workspace.status_code == 404


def test_leave_request_rejects_reversed_dates_and_non_manager_decision(tmp_path: Path) -> None:
    client = TestClient(create_app(str(tmp_path / "leave.sqlite3")))
    reversed_dates = client.post(
        "/api/workspaces/ws_nebula/leave-requests",
        json={"employeeId": "mem_xu", "startDate": "2026-12-25", "endDate": "2026-12-24", "note": ""},
    )
    assert reversed_dates.status_code == 422

    created = client.post(
        "/api/workspaces/ws_nebula/leave-requests",
        json={"employeeId": "mem_xu", "startDate": "2026-12-24", "endDate": "2026-12-24", "note": "Appointment"},
    ).json()
    denied = client.post(
        f"/api/workspaces/ws_nebula/leave-requests/{created['id']}/decision",
        json={"managerId": "mem_xu", "decision": "approved", "decisionNote": "No"},
    )
    assert denied.status_code == 403


def test_leave_list_shows_team_approved_absences_but_protects_pending_requests(tmp_path: Path) -> None:
    client = TestClient(create_app(str(tmp_path / "leave.sqlite3")))
    created = client.post(
        "/api/workspaces/ws_nebula/leave-requests",
        json={"employeeId": "mem_xu", "startDate": "2026-12-24", "endDate": "2026-12-24", "note": "Appointment"},
    ).json()
    assert client.get("/api/workspaces/ws_nebula/leave-requests").json() == []
    assert client.get("/api/workspaces/ws_nebula/leave-requests?managerId=mem_xu").status_code == 403
    assert len(client.get("/api/workspaces/ws_nebula/leave-requests?managerId=mem_zhou").json()) == 1
    client.post(
        f"/api/workspaces/ws_nebula/leave-requests/{created['id']}/decision",
        json={"managerId": "mem_zhou", "decision": "approved", "decisionNote": "Approved"},
    )
    team_calendar = client.get("/api/workspaces/ws_nebula/leave-requests").json()
    assert len(team_calendar) == 1
    assert team_calendar[0]["status"] == "approved"
