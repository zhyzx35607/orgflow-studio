"""Date and iCalendar helpers for persisted team leave requests."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any


def requests_overlap(first: dict[str, Any], second: dict[str, Any]) -> bool:
    """Return whether two requests overlap, accounting for AM and PM leave."""
    first_start = date.fromisoformat(first["startDate"])
    first_end = date.fromisoformat(first["endDate"])
    second_start = date.fromisoformat(second["startDate"])
    second_end = date.fromisoformat(second["endDate"])
    overlap_start = max(first_start, second_start)
    overlap_end = min(first_end, second_end)
    if overlap_start > overlap_end:
        return False

    first_part = first.get("dayPart", "full")
    second_part = second.get("dayPart", "full")
    if overlap_start == overlap_end and first_part in {"am", "pm"} and second_part in {"am", "pm"}:
        return first_part == second_part
    return True


def render_ics(requests: list[dict[str, Any]]) -> str:
    """Render approved requests as RFC 5545 all-day or half-day events."""
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//OrgFlow Studio//Team Leave Calendar//EN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
    ]
    for request in requests:
        start = date.fromisoformat(request["startDate"])
        end = date.fromisoformat(request["endDate"])
        part = request.get("dayPart", "full")
        name = _escape_ics_text(request["employeeName"])
        part_label = {"am": "Morning Half-Day", "pm": "Afternoon Half-Day"}.get(part)
        summary = f"{name} - {part_label or 'Leave'}"
        lines.extend((
            "BEGIN:VEVENT",
            f"UID:{request['id']}@orgflow-studio",
            f"DTSTAMP:{stamp}",
            f"SUMMARY:{summary}",
            *([f"X-ORGFlow-DAYPART:{part.upper()}"] if part in {"am", "pm"} else []),
            f"DTSTART;VALUE=DATE:{start.strftime('%Y%m%d')}",
            f"DTEND;VALUE=DATE:{(end + timedelta(days=1)).strftime('%Y%m%d')}",
        ))
        lines.append("END:VEVENT")
    lines.append("END:VCALENDAR")
    return "\r\n".join(lines) + "\r\n"


def _escape_ics_text(value: str) -> str:
    return value.replace("\\", "\\\\").replace("\n", "\\n").replace(",", "\\,").replace(";", "\\;")
