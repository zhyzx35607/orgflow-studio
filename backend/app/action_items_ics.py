"""RFC 5545 rendering for action items with due dates."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import UTC, date, datetime, timedelta
from typing import Any


def render_action_items_ics(tasks: Iterable[Mapping[str, Any]]) -> str:
    """Render dated action items as all-day calendar events."""
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//OrgFlow Studio//Action Items//EN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
    ]
    for task in tasks:
        due_date = str(task.get("dueDate") or "").strip()
        if not due_date:
            continue

        start = date.fromisoformat(due_date)
        event_lines = [
            "BEGIN:VEVENT",
            f"UID:{task['id']}@orgflow-studio",
            f"DTSTAMP:{stamp}",
            f"DTSTART;VALUE=DATE:{start:%Y%m%d}",
            f"DTEND;VALUE=DATE:{(start + timedelta(days=1)):%Y%m%d}",
            f"SUMMARY:{_escape_text(task['title'])}",
        ]
        assignee_name = task.get("assigneeName")
        if assignee_name:
            event_lines.append(f"DESCRIPTION:{_escape_text(f'负责人：{assignee_name}')}")
        event_lines.append("END:VEVENT")
        lines.extend(event_lines)

    lines.append("END:VCALENDAR")
    return "\r\n".join(part for line in lines for part in _fold_line(line)) + "\r\n"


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


def _fold_line(line: str) -> list[str]:
    encoded = line.encode("utf-8")
    chunks: list[bytes] = []
    continuation = False
    while len(encoded) > (74 if continuation else 75):
        split = 74 if continuation else 75
        while encoded[split] & 0xC0 == 0x80:
            split -= 1
        chunks.append(encoded[:split])
        encoded = encoded[split:]
        continuation = True
    chunks.append(encoded)
    return [chunk.decode("utf-8") if index == 0 else f" {chunk.decode('utf-8')}"
            for index, chunk in enumerate(chunks)]
