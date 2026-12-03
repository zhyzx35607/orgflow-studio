from __future__ import annotations

import csv
import io
import sqlite3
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
    assert client.delete(
        f"/api/workspaces/ws_nebula/leave-requests/{request['id']}?employeeId=mem_xu"
    ).status_code == 409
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


def test_optional_note_owner_cancellation_and_terminal_states(tmp_path: Path) -> None:
    client = TestClient(create_app(str(tmp_path / "leave.sqlite3")))
    response = client.post(
        "/api/workspaces/ws_nebula/leave-requests",
        json={"employeeId": "mem_xu", "startDate": "2026-12-24", "endDate": "2026-12-25"},
    )
    assert response.status_code == 201
    pending = response.json()
    assert pending["note"] == ""

    denied = client.delete(
        f"/api/workspaces/ws_nebula/leave-requests/{pending['id']}?employeeId=mem_zhou"
    )
    assert denied.status_code == 403
    cancelled = client.delete(
        f"/api/workspaces/ws_nebula/leave-requests/{pending['id']}?employeeId=mem_xu"
    )
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelled"
    assert client.delete(
        f"/api/workspaces/ws_nebula/leave-requests/{pending['id']}?employeeId=mem_xu"
    ).status_code == 409

    approved = client.post(
        "/api/workspaces/ws_nebula/leave-requests",
        json={
            "employeeId": "mem_xu",
            "startDate": "2026-12-24",
            "endDate": "2026-12-25",
            "note": "Family trip",
        },
    ).json()
    client.post(
        f"/api/workspaces/ws_nebula/leave-requests/{approved['id']}/decision",
        json={"managerId": "mem_zhou", "decision": "approved", "decisionNote": "Approved"},
    )
    assert len(client.get("/api/workspaces/ws_nebula/leave-availability?startDate=2026-12-24&endDate=2026-12-25").json()) == 1
    withdrawn = client.delete(
        f"/api/workspaces/ws_nebula/leave-requests/{approved['id']}?employeeId=mem_xu"
    )
    assert withdrawn.json()["status"] == "cancelled"
    assert client.get("/api/workspaces/ws_nebula/leave-availability?startDate=2026-12-24&endDate=2026-12-25").json() == []


def test_range_availability_includes_both_date_boundaries_and_exports_csv(tmp_path: Path) -> None:
    client = TestClient(create_app(str(tmp_path / "leave.sqlite3")))

    def approve(start_date: str, end_date: str) -> dict[str, str]:
        request = client.post(
            "/api/workspaces/ws_nebula/leave-requests",
            json={"employeeId": "mem_xu", "startDate": start_date, "endDate": end_date},
        ).json()
        client.post(
            f"/api/workspaces/ws_nebula/leave-requests/{request['id']}/decision",
            json={"managerId": "mem_zhou", "decision": "approved", "decisionNote": "Approved"},
        )
        return request

    ends_on_start = approve("2026-12-22", "2026-12-24")
    starts_on_end = approve("2026-12-25", "2026-12-28")
    before_range = approve("2026-12-20", "2026-12-23")
    after_range = approve("2026-12-26", "2026-12-29")
    query = "startDate=2026-12-24&endDate=2026-12-25"

    available = client.get(f"/api/workspaces/ws_nebula/leave-availability?{query}")
    assert available.status_code == 200
    assert {row["id"] for row in available.json()} == {ends_on_start["id"], starts_on_end["id"]}
    overlaps = {row["id"]: row for row in available.json()}
    assert overlaps[ends_on_start["id"]]["overlapStartDate"] == "2026-12-24"
    assert overlaps[ends_on_start["id"]]["overlapEndDate"] == "2026-12-24"
    assert overlaps[starts_on_end["id"]]["overlapStartDate"] == "2026-12-25"
    assert overlaps[starts_on_end["id"]]["overlapEndDate"] == "2026-12-25"
    export = client.get(f"/api/workspaces/ws_nebula/leave-availability.csv?{query}")
    rows = list(csv.DictReader(io.StringIO(export.text)))
    assert len(rows) == 2
    assert all(row["status"] == "approved" for row in rows)
    assert all(row["department"] == "平台研发中心" for row in rows)
    assert {(row["overlapStartDate"], row["overlapEndDate"]) for row in rows} == {
        ("2026-12-24", "2026-12-24"),
        ("2026-12-25", "2026-12-25"),
    }
    assert before_range["id"] not in {row["id"] for row in available.json()}
    assert after_range["id"] not in {row["id"] for row in available.json()}
    assert client.get("/api/workspaces/ws_nebula/leave-availability?startDate=2026-12-26&endDate=2026-12-24").status_code == 422


def test_cancellation_requires_existing_submission_permission(tmp_path: Path) -> None:
    db_path = tmp_path / "leave.sqlite3"
    client = TestClient(create_app(str(db_path)))
    request = client.post(
        "/api/workspaces/ws_nebula/leave-requests",
        json={"employeeId": "mem_xu", "startDate": "2026-12-24", "endDate": "2026-12-25"},
    ).json()

    db = sqlite3.connect(db_path)
    db.execute("UPDATE roles SET permissions_json = '[]' WHERE id = 'role_nb_staff'")
    db.commit()
    db.close()

    denied = client.delete(
        f"/api/workspaces/ws_nebula/leave-requests/{request['id']}?employeeId=mem_xu"
    )
    assert denied.status_code == 403
