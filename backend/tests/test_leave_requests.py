from __future__ import annotations

import csv
import io
import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from app.main import create_app
from fastapi.testclient import TestClient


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
        json={"employeeId": "mem_xu", "startDate": "2026-12-24", "endDate": "2026-12-24", "note": "Private appointment details"},
    ).json()
    assert client.get("/api/workspaces/ws_nebula/leave-requests").json() == []
    assert client.get("/api/workspaces/ws_nebula/leave-requests?managerId=mem_xu").status_code == 403
    assert len(client.get("/api/workspaces/ws_nebula/leave-requests?managerId=mem_zhou").json()) == 1
    client.post(
        f"/api/workspaces/ws_nebula/leave-requests/{created['id']}/decision",
        json={"managerId": "mem_zhou", "decision": "approved", "decisionNote": "Private manager note"},
    )
    team_calendar = client.get("/api/workspaces/ws_nebula/leave-requests").json()
    assert len(team_calendar) == 1
    assert team_calendar[0]["status"] == "approved"
    assert team_calendar[0]["workspaceId"] == "ws_nebula"
    assert team_calendar[0]["employeeId"] == "mem_xu"
    assert team_calendar[0]["employeeName"] == "许星河"
    assert team_calendar[0]["createdAt"] == created["createdAt"]
    assert team_calendar[0]["updatedAt"]
    assert "note" not in team_calendar[0]
    assert "decisionNote" not in team_calendar[0]
    availability = client.get(
        "/api/workspaces/ws_nebula/leave-availability?startDate=2026-12-24&endDate=2026-12-24"
    ).json()
    assert len(availability) == 1
    assert availability[0]["workspaceId"] == "ws_nebula"
    assert availability[0]["employeeId"] == "mem_xu"
    assert availability[0]["overlapStartDate"] == "2026-12-24"
    assert "note" not in availability[0]
    assert "decisionNote" not in availability[0]
    owner_history = client.get("/api/workspaces/ws_nebula/leave-requests?employeeId=mem_xu").json()
    assert owner_history[0]["note"] == "Private appointment details"
    assert owner_history[0]["decisionNote"] == "Private manager note"
    manager_history = client.get("/api/workspaces/ws_nebula/leave-requests?managerId=mem_zhou").json()
    assert manager_history[0]["note"] == "Private appointment details"
    assert manager_history[0]["decisionNote"] == "Private manager note"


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


def test_half_day_overlap_cancellation_and_ics_dates(tmp_path: Path) -> None:
    client = TestClient(create_app(str(tmp_path / "leave.sqlite3")))
    request_url = "/api/workspaces/ws_nebula/leave-requests"

    def create(day_part: str, start: str, end: str) -> dict[str, str]:
        response = client.post(
            request_url,
            json={
                "employeeId": "mem_xu",
                "startDate": start,
                "endDate": end,
                "dayPart": day_part,
                "note": "Focused leave check",
            },
        )
        assert response.status_code == 201
        return response.json()

    def approve(request: dict[str, str]) -> None:
        response = client.post(
            f"{request_url}/{request['id']}/decision",
            json={"managerId": "mem_zhou", "decision": "approved", "decisionNote": "Approved"},
        )
        assert response.status_code == 200

    morning = create("am", "2026-12-24", "2026-12-24")
    assert morning["durationDays"] == 0.5
    approve(morning)
    afternoon_pending = create("pm", "2026-12-24", "2026-12-24")
    morning_pending = create("am", "2026-12-24", "2026-12-24")

    other_manager_requests = client.get(f"{request_url}?managerId=mem_chen")
    assert other_manager_requests.status_code == 200
    assert other_manager_requests.json() == []
    wrong_manager_decision = client.post(
        f"{request_url}/{afternoon_pending['id']}/decision",
        json={"managerId": "mem_chen", "decision": "approved", "decisionNote": "Should not decide"},
    )
    assert wrong_manager_decision.status_code == 403

    manager_inbox = client.get(f"{request_url}?managerId=mem_zhou").json()
    requests_by_id = {request["id"]: request for request in manager_inbox}
    assert requests_by_id[afternoon_pending["id"]]["overlappingApproved"] == []
    assert [request["id"] for request in requests_by_id[morning_pending["id"]]["overlappingApproved"]] == [morning["id"]]

    full_day = create("full", "2026-12-25", "2026-12-26")
    approve(full_day)
    ics = client.get(
        "/api/workspaces/ws_nebula/leave-availability.ics?startDate=2026-12-24&endDate=2026-12-26"
    )
    assert ics.status_code == 200
    assert f"UID:{morning['id']}@orgflow-studio" in ics.text
    assert "SUMMARY:许星河 - Morning Half-Day" in ics.text
    assert "X-ORGFlow-DAYPART:AM" in ics.text
    assert "DTSTART;VALUE=DATE:20261224" in ics.text
    assert "DTEND;VALUE=DATE:20261225" in ics.text
    assert "DTSTART;VALUE=DATE:20261225" in ics.text
    assert "DTEND;VALUE=DATE:20261227" in ics.text
    assert afternoon_pending["id"] not in ics.text
    assert morning_pending["id"] not in ics.text

    cancelled = client.delete(f"{request_url}/{morning['id']}?employeeId=mem_xu")
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelled"
    employee_history = client.get(f"{request_url}?employeeId=mem_xu").json()
    assert next(request for request in employee_history if request["id"] == morning["id"])["status"] == "cancelled"
    updated_ics = client.get(
        "/api/workspaces/ws_nebula/leave-availability.ics?startDate=2026-12-24&endDate=2026-12-26"
    )
    assert f"UID:{morning['id']}@orgflow-studio" not in updated_ics.text


def test_concurrent_leave_submissions_use_independent_connections(tmp_path: Path) -> None:
    client = TestClient(create_app(str(tmp_path / "leave.sqlite3")))
    ready = threading.Barrier(6)

    def submit(day: int):
        ready.wait()
        return client.post(
            "/api/workspaces/ws_nebula/leave-requests",
            json={
                "employeeId": "mem_xu",
                "startDate": f"2027-01-{day:02d}",
                "endDate": f"2027-01-{day:02d}",
            },
        )

    with ThreadPoolExecutor(max_workers=6) as workers:
        responses = list(workers.map(submit, range(1, 7)))

    assert [response.status_code for response in responses] == [201] * 6
    inbox = client.get("/api/workspaces/ws_nebula/leave-requests?managerId=mem_zhou")
    assert inbox.status_code == 200
    assert len(inbox.json()) == 6


def test_pending_leave_requests_are_scoped_and_filterable(tmp_path: Path) -> None:
    client = TestClient(create_app(str(tmp_path / "leave.sqlite3")))
    request_url = "/api/workspaces/ws_nebula/leave-requests"

    def create(employee_id: str, start_date: str, end_date: str) -> dict[str, str]:
        response = client.post(
            request_url,
            json={
                "employeeId": employee_id,
                "startDate": start_date,
                "endDate": end_date,
                "note": f"Leave for {employee_id}",
            },
        )
        assert response.status_code == 201
        return response.json()

    pending_xu = create("mem_xu", "2026-12-24", "2026-12-26")
    approved_xu = create("mem_xu", "2026-12-22", "2026-12-24")
    client.post(
        f"{request_url}/{approved_xu['id']}/decision",
        json={"managerId": "mem_zhou", "decision": "approved", "decisionNote": "Approved"},
    )
    declined_xu = create("mem_xu", "2027-01-02", "2027-01-02")
    client.post(
        f"{request_url}/{declined_xu['id']}/decision",
        json={"managerId": "mem_zhou", "decision": "declined", "decisionNote": "Declined"},
    )
    cancelled_xu = create("mem_xu", "2027-01-03", "2027-01-03")
    client.delete(f"{request_url}/{cancelled_xu['id']}?employeeId=mem_xu")
    pending_chen = create("mem_chen", "2026-12-25", "2026-12-25")

    manager_inbox = client.get(f"{request_url}/pending?managerId=mem_zhou")
    assert manager_inbox.status_code == 200
    assert [request["id"] for request in manager_inbox.json()] == [pending_xu["id"]]
    assert manager_inbox.json()[0]["assignedManagerId"] == "mem_zhou"
    assert [request["id"] for request in manager_inbox.json()[0]["overlappingApproved"]] == [approved_xu["id"]]

    assert [
        request["id"]
        for request in client.get(
            f"{request_url}/pending?managerId=mem_zhou&employeeId=mem_xu"
        ).json()
    ] == [pending_xu["id"]]
    assert [
        request["id"]
        for request in client.get(
            f"{request_url}/pending?managerId=mem_zhou&departmentId=dept_nb_rd"
        ).json()
    ] == [pending_xu["id"]]
    assert [
        request["id"]
        for request in client.get(
            f"{request_url}/pending?managerId=mem_zhou&teamId=dept_nb_rd&startDate=2026-12-26&endDate=2026-12-26"
        ).json()
    ] == [pending_xu["id"]]
    assert client.get(
        f"{request_url}/pending?managerId=mem_zhou&startDate=2026-12-27&endDate=2026-12-27"
    ).json() == []

    admin_inbox = client.get(f"{request_url}/pending?managerId=mem_lin")
    assert {request["id"] for request in admin_inbox.json()} == {pending_xu["id"], pending_chen["id"]}
    assert client.get(f"{request_url}/pending?managerId=mem_chen").json() == []

    approved_from_pending = client.post(
        f"{request_url}/{pending_xu['id']}/decision",
        json={"managerId": "mem_zhou", "decision": "approved", "decisionNote": "Approved"},
    )
    assert approved_from_pending.status_code == 200
    assert approved_from_pending.json()["status"] == "approved"


def test_pending_leave_requests_validate_filters_and_permissions(tmp_path: Path) -> None:
    client = TestClient(create_app(str(tmp_path / "leave.sqlite3")))
    request_url = "/api/workspaces/ws_nebula/leave-requests/pending"
    client.post(
        "/api/workspaces/ws_nebula/leave-requests",
        json={"employeeId": "mem_xu", "startDate": "2026-12-24", "endDate": "2026-12-24"},
    )

    assert client.get(request_url).status_code == 422
    assert client.get(f"{request_url}?managerId=mem_xu").status_code == 403
    assert client.get(
        f"{request_url}?managerId=mem_zhou&startDate=2026-12-26&endDate=2026-12-24"
    ).status_code == 422
    assert client.get(
        f"{request_url}?managerId=mem_zhou&employeeId=mem_tang"
    ).status_code == 403
    assert client.get(
        f"{request_url}?managerId=mem_zhou&departmentId=dept_missing"
    ).status_code == 404
    assert client.get(
        f"{request_url}?managerId=mem_zhou&departmentId=dept_nb_rd&teamId=dept_nb_sc"
    ).status_code == 422
