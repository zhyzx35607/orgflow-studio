from __future__ import annotations

import re
import sqlite3
from pathlib import Path

from app.main import create_app
from fastapi.testclient import TestClient


def unfolded_lines(calendar: str) -> list[str]:
    assert calendar.startswith("BEGIN:VCALENDAR\r\n")
    assert calendar.endswith("END:VCALENDAR\r\n")
    assert "\n" not in calendar.replace("\r\n", "")
    assert "\r" not in calendar.replace("\r\n", "")
    assert all(len(line.encode("utf-8")) <= 75 for line in calendar.split("\r\n"))
    return re.sub(r"\r\n[ \t]", "", calendar).split("\r\n")


def test_confirmed_meeting_export_preserves_invitation_details_and_stable_uid(
    tmp_path: Path,
) -> None:
    with TestClient(create_app(str(tmp_path / "meeting-invitation.sqlite3"))) as client:
        created = client.post(
            "/api/workspaces/ws_nebula/meetings",
            json={
                "title": '跨时区评审, 发布; "方案"',
                "meetingDate": "2027-03-28",
                "notes": "纪要内容, 附带; 标点。",
                "createdBy": "mem_lin",
                "startUtc": "2027-03-28T00:30:00+00:00",
                "endUtc": "2027-03-28T01:30:00+00:00",
                "organizerTimeZone": "Asia/Shanghai",
                "attendees": [{
                    "id": "mem_zhou",
                    "name": "客户端提供的姓名",
                    "timeZone": "Europe/London",
                    "excludedFromScoring": True,
                }],
                "location": "线上会议, 研发组; Room \\ A",
                "description": "议程, 路径 \\ 与符号; 第一行\n第二行包含较长的中文内容，确保 UTF-8 多字节折行保持完整。",
            },
        )
        assert created.status_code == 201
        meeting = created.json()
        meeting_id = meeting["id"]
        assert meeting["startUtc"] == "2027-03-28T00:30:00.000Z"
        assert meeting["endUtc"] == "2027-03-28T01:30:00.000Z"
        assert meeting["organizer"] == {
            "id": "mem_lin",
            "name": "林知夏",
            "email": "lin.zhixia@nebula.example",
        }
        assert meeting["attendees"] == [{
            "id": "mem_zhou",
            "name": "周牧野",
            "email": "zhou.muye@nebula.example",
            "timeZone": "Europe/London",
            "excludedFromScoring": True,
        }]

        export_path = f"/api/workspaces/ws_nebula/meetings/{meeting_id}/export.ics"
        first_export = client.get(export_path)
        second_export = client.get(export_path)
        assert first_export.status_code == 200
        assert first_export.headers["content-type"].startswith("text/calendar")
        lines = unfolded_lines(first_export.text)
        assert "METHOD:REQUEST" in lines
        assert "STATUS:CONFIRMED" in lines
        assert "X-WR-TIMEZONE:Asia/Shanghai" in lines
        assert "X-ORGFLOW-ORGANIZER-TIMEZONE:Asia/Shanghai" in lines
        assert "DTSTART:20270328T003000Z" in lines
        assert "DTEND:20270328T013000Z" in lines
        assert f"UID:ws_nebula.{meeting_id}@orgflow-studio" in lines
        assert any(line.startswith("SUMMARY:跨时区评审\\, 发布\\; \"方案\"") for line in lines)
        assert any(line.startswith("LOCATION:线上会议\\, 研发组\\; Room") for line in lines)
        description = next(line.removeprefix("DESCRIPTION:") for line in lines if line.startswith("DESCRIPTION:"))
        assert "议程\\, 路径 \\\\ 与符号\\; 第一行\\n第二行" in description
        assert "纪要内容\\, 附带\\; 标点。" in description
        assert "周牧野 <zhou.muye@nebula.example> (excluded from scoring)" in description
        assert "2027-03-28 00:30 (UTC+00:00)" in description
        assert "2027-03-28 02:30 (UTC+01:00) [Europe/London]" in description
        assert "ORGANIZER;CN=\"林知夏\":mailto:lin.zhixia@nebula.example" in lines
        assert any(
            line.startswith('ATTENDEE;CN="周牧野";ROLE=REQ-PARTICIPANT;RSVP=TRUE;X-ORGFLOW-TIMEZONE="Europe/London"')
            for line in lines
        )
        second_lines = unfolded_lines(second_export.text)
        first_uid = next(line for line in lines if line.startswith("UID:"))
        second_uid = next(line for line in second_lines if line.startswith("UID:"))
        assert first_uid == second_uid


def test_old_meeting_rows_survive_schema_migration_and_export_markdown(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "legacy-meetings.sqlite3"
    with sqlite3.connect(db_path) as connection:
        connection.execute(
            """
            CREATE TABLE meetings (
                id TEXT PRIMARY KEY,
                workspace_id TEXT NOT NULL,
                title TEXT NOT NULL,
                meeting_date TEXT NOT NULL,
                notes TEXT NOT NULL,
                created_by TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        connection.execute(
            """
            INSERT INTO meetings
                (id, workspace_id, title, meeting_date, notes, created_by, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "meeting_legacy",
                "ws_nebula",
                "旧会议",
                "2026-12-01",
                "保留的会议纪要",
                "mem_lin",
                "2026-11-30T00:00:00Z",
                "2026-11-30T00:00:00Z",
            ),
        )

    with TestClient(create_app(str(db_path))) as client:
        meeting = client.get("/api/workspaces/ws_nebula/meetings/meeting_legacy")
        assert meeting.status_code == 200
        assert meeting.json()["title"] == "旧会议"
        assert meeting.json()["startUtc"] is None
        assert meeting.json()["attendees"] == []

        calendar = client.get(
            "/api/workspaces/ws_nebula/meetings/meeting_legacy/export.ics"
        )
        assert calendar.status_code == 409

        markdown = client.get(
            "/api/workspaces/ws_nebula/meetings/meeting_legacy/export.md"
        )
        assert markdown.status_code == 200
        assert "# 旧会议" in markdown.text
        assert "保留的会议纪要" in markdown.text
