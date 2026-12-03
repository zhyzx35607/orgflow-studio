from pathlib import Path

from fastapi.testclient import TestClient

from backend.app.main import create_app


def test_meeting_action_linkage_filter_persistence_and_export(tmp_path: Path) -> None:
    db_path = tmp_path / "meeting-actions.sqlite3"
    notes = "Ravi will send the revised launch checklist by Friday."
    meeting_body = {
        "title": "Launch planning",
        "meetingDate": "2026-12-03",
        "notes": f"Decisions:\n{notes}",
        "createdBy": "mem_lin",
    }

    with TestClient(create_app(str(db_path))) as client:
        meeting_response = client.post("/api/workspaces/ws_nebula/meetings", json=meeting_body)
        assert meeting_response.status_code == 201
        meeting = meeting_response.json()

        action_response = client.post(
            f"/api/workspaces/ws_nebula/meetings/{meeting['id']}/actions",
            json={
                "title": "Send the revised launch checklist",
                "assigneeId": "mem_chen",
                "dueDate": "2026-12-11",
                "sourcePassage": notes,
                "actorId": "mem_lin",
            },
        )
        assert action_response.status_code == 201
        action = action_response.json()
        assert action["meetingId"] == meeting["id"]
        assert action["sourcePassage"] == notes
        assert action["status"] == "open"

        assignee_actions = client.get(
            "/api/workspaces/ws_nebula/meeting-actions?assigneeId=mem_chen"
        ).json()
        other_member_actions = client.get(
            "/api/workspaces/ws_nebula/meeting-actions?assigneeId=mem_lin"
        ).json()
        assert action["id"] in {item["id"] for item in assignee_actions}
        assert action["id"] not in {item["id"] for item in other_member_actions}

        rejected_completion = client.patch(
            f"/api/workspaces/ws_nebula/meeting-actions/{action['id']}",
            json={"actorId": "mem_lin", "status": "completed"},
        )
        assert rejected_completion.status_code == 403

        complete_response = client.patch(
            f"/api/workspaces/ws_nebula/meeting-actions/{action['id']}",
            json={"actorId": "mem_chen", "status": "completed"},
        )
        assert complete_response.status_code == 200
        assert complete_response.json()["status"] == "completed"

    with TestClient(create_app(str(db_path))) as restarted_client:
        persisted_meeting = restarted_client.get(
            f"/api/workspaces/ws_nebula/meetings/{meeting['id']}"
        ).json()
        persisted_action = next(
            item for item in persisted_meeting["actions"] if item["id"] == action["id"]
        )
        assert persisted_action["status"] == "completed"
        assert persisted_action["sourcePassage"] == notes

        export = restarted_client.get(
            f"/api/workspaces/ws_nebula/meetings/{meeting['id']}/export.md"
        )
        assert export.status_code == 200
        assert "## Meeting notes" in export.text
        assert notes in export.text
        assert "## Completed actions" in export.text
        assert "- [x] Send the revised launch checklist" in export.text
        assert "## Outstanding actions\n\nNone" in export.text
