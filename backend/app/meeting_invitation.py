"""RFC 5545 invitation rendering for confirmed meetings."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


def _parse_utc(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def canonical_utc(value: str | None) -> str | None:
    if not value:
        return None
    return _parse_utc(value).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _escape_text(value: str) -> str:
    return (
        str(value)
        .replace("\\", "\\\\")
        .replace("\r\n", "\n")
        .replace("\r", "\n")
        .replace("\n", "\\n")
        .replace(",", "\\,")
        .replace(";", "\\;")
    )


def _escape_param(value: str) -> str:
    # RFC 6868 caret escaping is used inside quoted parameter values.
    return str(value).replace("^", "^^").replace("\"", "^'").replace("\n", "^n")


def _fold_line(line: str) -> list[str]:
    encoded = line.encode("utf-8")
    chunks: list[bytes] = []
    prefix = ""
    while len(encoded) > 75:
        split = 75 - len(prefix)
        while split > 0 and (encoded[split] & 0xC0) == 0x80:
            split -= 1
        chunks.append(encoded[:split])
        encoded = encoded[split:]
        prefix = " "
    chunks.append(encoded)
    return [(" " if index else "") + chunk.decode("utf-8") for index, chunk in enumerate(chunks)]


def _local_detail(attendee: dict[str, Any], start: datetime, end: datetime) -> str:
    zone_name = attendee.get("timeZone") or attendee.get("timezone") or "UTC"
    try:
        zone = ZoneInfo(zone_name)
    except (ZoneInfoNotFoundError, ValueError, TypeError):
        zone_name = "UTC"
        zone = UTC
    local_start = start.astimezone(zone)
    local_end = end.astimezone(zone)
    def fmt(value: datetime) -> str:
        offset = value.strftime("%z")
        offset = f"{offset[:3]}:{offset[3:]}" if len(offset) == 5 else "+00:00"
        return f"{value:%Y-%m-%d %H:%M} (UTC{offset})"

    name = attendee.get("name") or attendee.get("email") or attendee.get("id", "Attendee")
    email = attendee.get("email", "")
    identity = f"{name} <{email}>" if email else str(name)
    suffix = " (excluded from scoring)" if attendee.get("excludedFromScoring") else ""
    return f"{identity}{suffix} — {fmt(local_start)} – {fmt(local_end)} [{zone_name}]"


def render_meeting_ics(meeting: dict[str, Any]) -> str:
    start = _parse_utc(meeting["startUtc"])
    end = _parse_utc(meeting["endUtc"])
    organizer = meeting.get("organizer") or {}
    attendees = meeting.get("attendees") or []
    organizer_zone = meeting.get("organizerTimeZone") or "UTC"
    description = meeting.get("description") or ""
    notes = meeting.get("notes") or ""
    if notes and notes != description:
        description = f"{description}\n\n{notes}" if description else notes
    local_lines = ["Participant local times:"]
    local_lines.extend(_local_detail(attendee, start, end) for attendee in attendees)
    if attendees:
        description = f"{description}\n\n" if description else ""
        description += "\n".join(local_lines)
    uid = f"{meeting['workspaceId']}.{meeting['id']}@orgflow-studio"
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//OrgFlow Studio//Meeting Invitation//EN",
        "CALSCALE:GREGORIAN",
        "METHOD:REQUEST",
        f"X-WR-TIMEZONE:{_escape_text(organizer_zone)}",
        f"X-ORGFLOW-ORGANIZER-TIMEZONE:{_escape_text(organizer_zone)}",
        "BEGIN:VEVENT",
        f"UID:{uid}",
        f"DTSTAMP:{stamp}",
        "STATUS:CONFIRMED",
        "SEQUENCE:0",
        f"DTSTART:{start:%Y%m%dT%H%M%SZ}",
        f"DTEND:{end:%Y%m%dT%H%M%SZ}",
        f"SUMMARY:{_escape_text(meeting.get('title', 'Meeting'))}",
    ]
    if meeting.get("location"):
        lines.append(f"LOCATION:{_escape_text(meeting['location'])}")
    if description:
        lines.append(f"DESCRIPTION:{_escape_text(description)}")
    if organizer.get("email"):
        cn = _escape_param(organizer.get("name") or organizer["email"])
        lines.append(f"ORGANIZER;CN=\"{cn}\":mailto:{organizer['email']}")
    for attendee in attendees:
        if not attendee.get("email"):
            continue
        cn = _escape_param(attendee.get("name") or attendee["email"])
        zone = attendee.get("timeZone") or attendee.get("timezone")
        params = [f"CN=\"{cn}\"", "ROLE=REQ-PARTICIPANT", "RSVP=TRUE"]
        if zone:
            params.append(f"X-ORGFLOW-TIMEZONE=\"{_escape_param(zone)}\"")
        lines.append(f"ATTENDEE;{';'.join(params)}:mailto:{attendee['email']}")
    lines.append("END:VEVENT")
    lines.append("END:VCALENDAR")
    return "\r\n".join(part for line in lines for part in _fold_line(line)) + "\r\n"


def decode_json(value: str | None, fallback: Any) -> Any:
    if not value:
        return fallback
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return fallback
