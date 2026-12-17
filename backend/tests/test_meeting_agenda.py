from pathlib import Path

from fastapi.testclient import TestClient

from app.main import create_app


def test_meeting_agenda_crud_reorder_workspace_validation_and_persistence(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "meeting-agenda.sqlite3"
    meeting_body = {
        "title": "发布评审",
        "meetingDate": "2026-12-17",
        "notes": "确认发布范围。",
        "createdBy": "mem_lin",
    }

    with TestClient(create_app(str(db_path))) as client:
        created_meeting = client.post(
            "/api/workspaces/ws_nebula/meetings", json=meeting_body
        )
        assert created_meeting.status_code == 201
        meeting = created_meeting.json()
        meeting_id = meeting["id"]
        agenda_url = f"/api/workspaces/ws_nebula/meetings/{meeting_id}/agenda-items"
        assert meeting["agendaItems"] == []
        assert client.get(agenda_url).json() == []

        first_response = client.post(
            agenda_url,
            json={
                "title": "  风险检查  ",
                "ownerId": "mem_zhou",
                "estimatedMinutes": 20,
            },
        )
        second_response = client.post(
            agenda_url,
            json={"title": "确认发布时间", "ownerId": None, "estimatedMinutes": 0},
        )
        assert first_response.status_code == 201
        assert second_response.status_code == 201
        first_item = first_response.json()
        second_item = second_response.json()
        assert first_item == {
            "id": first_item["id"],
            "title": "风险检查",
            "ownerId": "mem_zhou",
            "ownerName": "周牧野",
            "estimatedMinutes": 20,
            "position": 0,
        }
        assert second_item["ownerId"] is None
        assert second_item["position"] == 1

        invalid_owner = client.post(
            agenda_url,
            json={"title": "越空间负责人", "ownerId": "mem_gu"},
        )
        assert invalid_owner.status_code == 403

        update_response = client.put(
            f"{agenda_url}/{first_item['id']}",
            json={
                "title": "复核风险清单",
                "ownerId": "mem_xu",
                "estimatedMinutes": 0,
            },
        )
        assert update_response.status_code == 200
        updated_item = update_response.json()
        assert updated_item["title"] == "复核风险清单"
        assert updated_item["ownerId"] == "mem_xu"
        assert updated_item["ownerName"] == "许星河"
        assert updated_item["estimatedMinutes"] == 0
        assert updated_item["position"] == 0

        reorder_url = f"{agenda_url}/reorder"
        invalid_reorders = [
            [second_item["id"], second_item["id"]],
            [second_item["id"]],
            [second_item["id"], "agenda_from_another_meeting"],
        ]
        for item_ids in invalid_reorders:
            response = client.put(reorder_url, json={"itemIds": item_ids})
            assert response.status_code == 422
        assert [item["id"] for item in client.get(agenda_url).json()] == [
            first_item["id"],
            second_item["id"],
        ]

        reordered = client.put(
            reorder_url,
            json={"itemIds": [second_item["id"], first_item["id"]]},
        )
        assert reordered.status_code == 200
        assert [item["id"] for item in reordered.json()] == [
            second_item["id"],
            first_item["id"],
        ]
        assert [item["position"] for item in reordered.json()] == [0, 1]

        other_meeting = client.post(
            "/api/workspaces/ws_nebula/meetings", json=meeting_body
        ).json()
        other_agenda_url = (
            f"/api/workspaces/ws_nebula/meetings/{other_meeting['id']}/agenda-items"
        )
        assert client.get(other_agenda_url).json() == []
        foreign_item_update = client.put(
            f"{other_agenda_url}/{first_item['id']}",
            json={"title": "不应修改", "ownerId": None, "estimatedMinutes": None},
        )
        assert foreign_item_update.status_code == 404
        foreign_item_delete = client.delete(f"{other_agenda_url}/{first_item['id']}")
        assert foreign_item_delete.status_code == 404
        assert client.get(f"/api/workspaces/ws_harbor/meetings/{meeting_id}").status_code == 404
        assert client.get(f"/api/workspaces/ws_harbor/meetings/{meeting_id}/agenda-items").status_code == 404

        deleted = client.delete(f"{agenda_url}/{second_item['id']}")
        assert deleted.status_code == 204
        assert [item["id"] for item in client.get(agenda_url).json()] == [first_item["id"]]

    with TestClient(create_app(str(db_path))) as restarted_client:
        meeting = restarted_client.get(
            f"/api/workspaces/ws_nebula/meetings/{meeting_id}"
        ).json()
        assert [item["id"] for item in meeting["agendaItems"]] == [first_item["id"]]
        assert meeting["agendaItems"][0]["position"] == 1


def test_meeting_agenda_markdown_exports_items_and_empty_state(tmp_path: Path) -> None:
    with TestClient(create_app(str(tmp_path / "meeting-agenda-export.sqlite3"))) as client:
        meeting = client.post(
            "/api/workspaces/ws_nebula/meetings",
            json={
                "title": "产品评审",
                "meetingDate": "2026-12-17",
                "notes": "评审纪要。",
                "createdBy": "mem_lin",
            },
        ).json()
        agenda_url = (
            f"/api/workspaces/ws_nebula/meetings/{meeting['id']}/agenda-items"
        )
        export_url = (
            f"/api/workspaces/ws_nebula/meetings/{meeting['id']}/export/agenda.md"
        )

        empty_export = client.get(export_url)
        assert empty_export.status_code == 200
        assert empty_export.headers["content-type"].startswith("text/markdown")
        assert "暂无议题" in empty_export.text
        assert "attachment; filename=" in empty_export.headers["content-disposition"]

        client.post(
            agenda_url,
            json={"title": "确认交付范围", "ownerId": "mem_chen", "estimatedMinutes": 15},
        )
        client.post(
            agenda_url,
            json={"title": "发布风险回顾", "ownerId": None, "estimatedMinutes": None},
        )
        items = client.get(agenda_url).json()
        reordered = client.put(
            f"{agenda_url}/reorder",
            json={"itemIds": [items[1]["id"], items[0]["id"]]},
        )
        assert reordered.status_code == 200

        export = client.get(export_url)
        assert "# 产品评审" in export.text
        assert "## Agenda" in export.text
        assert "- 发布风险回顾" in export.text
        assert "- 确认交付范围 — 陈予安 (15 min)" in export.text
        assert export.text.index("发布风险回顾") < export.text.index("确认交付范围")
