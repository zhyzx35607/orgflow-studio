from __future__ import annotations

import re
import sqlite3
from pathlib import Path

from app.action_items_ics import render_action_items_ics
from app.database import connect_db, init_schema_and_seed
from app.main import create_app
from fastapi.testclient import TestClient


def test_render_action_items_ics_skips_undated_items_and_uses_all_day_dates() -> None:
    calendar = render_action_items_ics([
        {
            "id": "task_1",
            "title": "整理反馈",
            "assigneeName": "林知夏",
            "dueDate": "2026-12-12",
        },
        {
            "id": "task_2",
            "title": "无截止事项",
            "assigneeName": "周牧野",
            "dueDate": "",
        },
    ])

    assert calendar.startswith("BEGIN:VCALENDAR\r\nVERSION:2.0\r\n")
    assert calendar.endswith("END:VCALENDAR\r\n")
    assert "UID:task_1@orgflow-studio\r\n" in calendar
    assert "DTSTART;VALUE=DATE:20261212\r\n" in calendar
    assert "DTEND;VALUE=DATE:20261213\r\n" in calendar
    assert "SUMMARY:整理反馈\r\n" in calendar
    assert "DESCRIPTION:负责人：林知夏\r\n" in calendar
    assert "task_2" not in calendar
    assert calendar.count("BEGIN:VEVENT") == 1
    assert re.search(r"DTSTAMP:\d{8}T\d{6}Z\r\n", calendar)


def test_render_action_items_ics_escapes_text_and_folds_utf8_lines() -> None:
    title = "事项,第一阶段;确认\\执行\n" + "重点" * 40
    calendar = render_action_items_ics([{
        "id": "task_long",
        "title": title,
        "assigneeName": "林,知夏;负责人\\组",
        "dueDate": "2026-12-24",
    }])
    unfolded_lines = calendar.replace("\r\n ", "").split("\r\n")

    assert any(line.startswith("SUMMARY:事项\\,第一阶段\\;确认\\\\执行\\n") for line in unfolded_lines)
    assert "DESCRIPTION:负责人：林\\,知夏\\;负责人\\\\组" in unfolded_lines
    assert all(len(line.encode("utf-8")) <= 75 for line in calendar.split("\r\n") if line)
    assert "BEGIN:VEVENT\r\n" in calendar
    assert "END:VEVENT\r\n" in calendar


def test_action_items_ics_export_uses_meeting_actions_and_requires_dated_action(
    tmp_path: Path,
) -> None:
    with TestClient(create_app(str(tmp_path / "action-items-export.sqlite3"))) as client:
        meeting = client.post(
            "/api/workspaces/ws_nebula/meetings",
            json={
                "title": "行动项日历",
                "meetingDate": "2026-12-17",
                "notes": "林知夏整理发布清单。周牧野复核上线计划。",
                "createdBy": "mem_lin",
            },
        ).json()
        export_path = (
            f"/api/workspaces/ws_nebula/meetings/{meeting['id']}"
            "/export/action-items.ics"
        )

        empty_export = client.get(export_path)
        assert empty_export.status_code == 409
        assert empty_export.json()["detail"] == "没有带截止日期的行动项可导出为日历。"

        undated_created = client.post(
            f"/api/workspaces/ws_nebula/meetings/{meeting['id']}/actions",
            json={
                "title": "同步团队",
                "assigneeId": "mem_zhou",
                "sourcePassage": "周牧野复核上线计划。",
                "actorId": "mem_lin",
            },
        )
        assert undated_created.status_code == 201
        assert undated_created.json()["dueDate"] is None
        stored_meeting = client.get(
            f"/api/workspaces/ws_nebula/meetings/{meeting['id']}"
        ).json()
        assert next(
            action for action in stored_meeting["actions"]
            if action["id"] == undated_created.json()["id"]
        )["dueDate"] is None
        undated_export = client.get(export_path)
        assert undated_export.status_code == 409
        assert undated_export.json()["detail"] == "没有带截止日期的行动项可导出为日历。"

        created = client.post(
            f"/api/workspaces/ws_nebula/meetings/{meeting['id']}/actions",
            json={
                "title": "整理发布清单",
                "assigneeId": "mem_lin",
                "dueDate": "2026-12-24",
                "sourcePassage": "林知夏整理发布清单。",
                "actorId": "mem_lin",
            },
        )
        assert created.status_code == 201

        export = client.get(export_path)
        assert export.status_code == 200
        assert "UID:" + created.json()["id"] + "@orgflow-studio\r\n" in export.text
        assert "DTSTART;VALUE=DATE:20261224\r\n" in export.text
        assert "DTEND;VALUE=DATE:20261225\r\n" in export.text
        assert "SUMMARY:整理发布清单\r\n" in export.text
        assert "DESCRIPTION:负责人：林知夏\r\n" in export.text

        missing_meeting = client.get(
            "/api/workspaces/ws_nebula/meetings/missing/export/action-items.ics"
        )
        assert missing_meeting.status_code == 404


def test_meeting_actions_migration_makes_due_date_nullable_and_preserves_rows(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "legacy-meeting-actions.sqlite3"
    with sqlite3.connect(db_path) as connection:
        connection.execute(
            """
            CREATE TABLE meeting_actions (
                id TEXT PRIMARY KEY,
                workspace_id TEXT NOT NULL,
                meeting_id TEXT NOT NULL,
                title TEXT NOT NULL,
                assignee_id TEXT NOT NULL,
                assignee_name TEXT NOT NULL,
                due_date TEXT NOT NULL,
                source_passage TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'open',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                completed_at TEXT
            )
            """
        )
        connection.execute(
            """
            INSERT INTO meeting_actions
                (id, workspace_id, meeting_id, title, assignee_id, assignee_name,
                 due_date, source_passage, status, created_at, updated_at, completed_at)
            VALUES ('legacy-action', 'ws_nebula', 'legacy-meeting', '历史行动项',
                    'mem_lin', '林知夏', '2026-12-24', '历史纪要原文', 'open',
                    '2026-12-17T00:00:00Z', '2026-12-17T00:00:00Z', NULL)
            """
        )

    connection = connect_db(db_path)
    try:
        init_schema_and_seed(connection)
        columns = {
            row["name"]: row for row in connection.execute("PRAGMA table_info(meeting_actions)")
        }
        migrated = connection.execute(
            "SELECT * FROM meeting_actions WHERE id = 'legacy-action'"
        ).fetchone()
        indexes = {
            row["name"] for row in connection.execute("PRAGMA index_list(meeting_actions)")
        }

        assert columns["due_date"]["notnull"] == 0
        assert migrated["title"] == "历史行动项"
        assert migrated["due_date"] == "2026-12-24"
        assert "meeting_actions_workspace_assignee" in indexes
        assert "meeting_actions_workspace_meeting" in indexes

        connection.execute(
            """
            INSERT INTO meeting_actions
                (id, workspace_id, meeting_id, title, assignee_id, assignee_name,
                 due_date, source_passage, created_at, updated_at)
            VALUES ('undated-action', 'ws_nebula', 'legacy-meeting', '无截止日期',
                    'mem_zhou', '周牧野', NULL, '迁移后原文',
                    '2026-12-17T00:00:00Z', '2026-12-17T00:00:00Z')
            """
        )
        connection.commit()
        undated = connection.execute(
            "SELECT due_date FROM meeting_actions WHERE id = 'undated-action'"
        ).fetchone()
        assert undated["due_date"] is None
    finally:
        connection.close()
