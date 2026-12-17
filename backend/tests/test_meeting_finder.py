from __future__ import annotations

from pathlib import Path

import pytest
from app.main import create_app
from app.meeting_finder import FindMeetingPayload, find_meeting_slots
from fastapi.testclient import TestClient
from pydantic import ValidationError


def search_payload(
    meeting_date: str,
    attendee_zone: str,
    weekday: int,
    start: str,
    end: str,
    organizer_zone: str | None = None,
) -> dict:
    return {
        "startDate": meeting_date,
        "endDate": meeting_date,
        "organizerTimeZone": organizer_zone or attendee_zone,
        "durationMinutes": 30,
        "intervalMinutes": 15,
        "attendees": [{
            "id": "mem_lin",
            "name": "不能信任的请求姓名",
            "timezone": attendee_zone,
            "workingHours": [{
                "dayOfWeek": weekday,
                "startTime": start,
                "endTime": end,
                "enabled": True,
            }],
        }],
    }


def test_fall_back_preserves_both_disjoint_working_windows() -> None:
    result = find_meeting_slots(FindMeetingPayload(**search_payload(
        "2026-11-01", "America/New_York", 0, "01:15", "01:45"
    )))
    matching = [slot for slot in result["slots"] if slot["workingHoursMatch"]]
    assert [slot["startUtc"] for slot in matching] == [
        "2026-11-01T05:15:00.000Z", "2026-11-01T06:15:00.000Z"
    ]
    assert [slot["attendeeTimes"][0]["start"] for slot in matching] == [
        {"date": "2026-11-01", "time": "01:15", "zoneLabel": "GMT-4"},
        {"date": "2026-11-01", "time": "01:15", "zoneLabel": "GMT-5"},
    ]
    assert all(slot["sharedWorkingMinutes"] <= 30 for slot in result["slots"])


def test_spring_gap_keeps_existing_part_of_working_window() -> None:
    result = find_meeting_slots(FindMeetingPayload(**search_payload(
        "2026-03-08", "America/New_York", 0, "02:30", "03:30"
    )))
    first = result["slots"][0]
    assert first["workingHoursMatch"] is True
    assert first["startUtc"] == "2026-03-08T07:00:00.000Z"
    assert first["attendeeTimes"][0]["start"]["time"] == "03:00"
    assert first["attendeeTimes"][0]["end"]["time"] == "03:30"


@pytest.mark.parametrize(("organizer_zone", "attendee_zone", "weekday", "start", "end", "utc"), [
    ("Etc/GMT+12", "Pacific/Kiritimati", 3, "00:00", "00:30", "2026-01-06T10:00:00.000Z"),
    ("Pacific/Kiritimati", "Etc/GMT+12", 6, "23:30", "02:30", "2026-01-04T11:30:00.000Z"),
])
def test_extreme_timezones_include_attendee_dates_outside_organizer_range(
    organizer_zone: str, attendee_zone: str, weekday: int, start: str, end: str, utc: str
) -> None:
    payload = search_payload("2026-01-05", attendee_zone, weekday, start, end, organizer_zone)
    result = find_meeting_slots(FindMeetingPayload(**payload))
    assert result["hasSharedWorkingHoursSlot"] is True
    assert result["slots"][0]["startUtc"] == utc


def test_excluded_participant_remains_localized_without_affecting_score() -> None:
    payload = search_payload("2027-03-29", "Asia/Kolkata", 1, "09:00", "10:00")
    payload["excludedAttendeeIds"] = ["mem_lin"]
    result = find_meeting_slots(FindMeetingPayload(**payload))
    first = result["slots"][0]
    assert result["hasSharedWorkingHoursSlot"] is False
    assert first["sharedWorkingMinutes"] == 0
    assert first["attendeeTimes"][0]["timezone"] == "Asia/Kolkata"
    assert first["attendeeTimes"][0]["start"]["zoneLabel"] == "GMT+5:30"
    assert first["attendeeTimes"][0]["includedInSearch"] is False


@pytest.mark.parametrize(("field", "value"), [
    ("organizerTimeZone", "Not/A_Timezone"),
    ("endDate", "2026-03-07"),
    ("durationMinutes", 0),
    ("intervalMinutes", -1),
])
def test_invalid_search_input_is_rejected(field: str, value: object) -> None:
    payload = search_payload("2026-03-08", "America/New_York", 0, "09:00", "10:00")
    payload[field] = value
    with pytest.raises(ValidationError):
        FindMeetingPayload(**payload)


def test_find_route_uses_workspace_identity_and_rejects_foreign_members(tmp_path: Path) -> None:
    payload = search_payload("2027-03-29", "Asia/Shanghai", 1, "16:00", "18:00")
    with TestClient(create_app(str(tmp_path / "finder.sqlite3"))) as client:
        response = client.post("/api/workspaces/ws_nebula/meetings/find", json=payload)
        assert response.status_code == 200
        attendee = response.json()["slots"][0]["attendeeTimes"][0]
        assert attendee["attendeeName"] == "林知夏"
        assert attendee["timezone"] == "Asia/Shanghai"
        assert attendee["start"]["time"] == "16:00"
        payload["attendees"][0]["id"] = "foreign_member"
        assert client.post("/api/workspaces/ws_nebula/meetings/find", json=payload).status_code == 403
        assert client.post("/api/workspaces/missing/meetings/find", json=payload).status_code == 404
