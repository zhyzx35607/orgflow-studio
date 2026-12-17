from __future__ import annotations

import re
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, Field, field_validator, model_validator

InstantRange = tuple[datetime, datetime]


def validate_timezone(value: str) -> str:
    try:
        ZoneInfo(value)
    except (ZoneInfoNotFoundError, ValueError) as error:
        raise ValueError("请使用有效的 IANA 时区，例如 Asia/Shanghai") from error
    return value


class WeeklyWorkingHour(BaseModel):
    dayOfWeek: int = Field(ge=0, le=6)
    startTime: str
    endTime: str
    enabled: bool = True

    @field_validator("startTime", "endTime")
    @classmethod
    def valid_clock(cls, value: str) -> str:
        if not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", value):
            raise ValueError("工作时间须使用 HH:mm 格式")
        return value


class MeetingAttendee(BaseModel):
    id: str
    name: str = ""
    timezone: str
    workingHours: list[WeeklyWorkingHour]

    _valid_timezone = field_validator("timezone")(validate_timezone)


class FindMeetingPayload(BaseModel):
    attendees: list[MeetingAttendee] = Field(min_length=1)
    startDate: date
    endDate: date
    organizerTimeZone: str
    durationMinutes: int = Field(gt=0)
    intervalMinutes: int = Field(default=30, gt=0)
    limit: int = Field(default=8, ge=0)
    excludedAttendeeIds: list[str] = Field(default_factory=list)

    _valid_timezone = field_validator("organizerTimeZone")(validate_timezone)

    @model_validator(mode="after")
    def valid_date_range(self) -> FindMeetingPayload:
        if self.endDate < self.startDate:
            raise ValueError("查找结束日期不能早于开始日期")
        return self


def offset_segments(
    start: datetime, end: datetime, zone: ZoneInfo
) -> list[tuple[datetime, datetime, timedelta]]:
    segments = []
    segment_start = start
    cursor = start
    offset = start.astimezone(zone).utcoffset()
    while cursor < end:
        checkpoint = min(cursor + timedelta(hours=6), end)
        if checkpoint.astimezone(zone).utcoffset() != offset:
            lower, upper = cursor, checkpoint
            while upper - lower > timedelta(seconds=1):
                middle = lower + timedelta(seconds=int((upper - lower).total_seconds()) // 2)
                if middle.astimezone(zone).utcoffset() == offset:
                    lower = middle
                else:
                    upper = middle
            segments.append((segment_start, upper, offset))
            segment_start = upper
            cursor = upper
            offset = upper.astimezone(zone).utcoffset()
        else:
            cursor = checkpoint
    segments.append((segment_start, end, offset))
    return segments


def merge_windows(windows: list[InstantRange]) -> list[InstantRange]:
    merged: list[InstantRange] = []
    for start, end in sorted(windows):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(end, merged[-1][1]))
        else:
            merged.append((start, end))
    return merged


def working_windows(
    attendee: MeetingAttendee, start: datetime, end: datetime
) -> list[InstantRange]:
    zone = ZoneInfo(attendee.timezone)
    segments = offset_segments(start, end, zone)
    cursor = start.astimezone(zone).date() - timedelta(days=1)
    last_date = end.astimezone(zone).date()
    windows = []
    while cursor <= last_date:
        weekday = (cursor.weekday() + 1) % 7
        for hours in attendee.workingHours:
            if not hours.enabled or hours.dayOfWeek != weekday or hours.startTime == hours.endTime:
                continue
            local_start = datetime.combine(cursor, time.fromisoformat(hours.startTime))
            end_date = cursor + timedelta(days=hours.endTime < hours.startTime)
            local_end = datetime.combine(end_date, time.fromisoformat(hours.endTime))
            for segment_start, segment_end, offset in segments:
                window_start = max(segment_start, (local_start - offset).replace(tzinfo=UTC))
                window_end = min(segment_end, (local_end - offset).replace(tzinfo=UTC))
                if window_end > window_start:
                    windows.append((window_start, window_end))
        cursor += timedelta(days=1)
    return merge_windows(windows)


def intersect_windows(left: list[InstantRange], right: list[InstantRange]) -> list[InstantRange]:
    intersections = []
    left_index = right_index = 0
    while left_index < len(left) and right_index < len(right):
        left_start, left_end = left[left_index]
        right_start, right_end = right[right_index]
        start, end = max(left_start, right_start), min(left_end, right_end)
        if end > start:
            intersections.append((start, end))
        if left_end < right_end:
            left_index += 1
        else:
            right_index += 1
    return intersections


def overlap_minutes(start: datetime, end: datetime, windows: list[InstantRange]) -> int:
    return int(sum(
        max(0, (min(end, window_end) - max(start, window_start)).total_seconds())
        for window_start, window_end in windows
    ) // 60)


def fully_in_hours(start: datetime, end: datetime, windows: list[InstantRange]) -> bool:
    return any(window_start <= start and window_end >= end for window_start, window_end in windows)


def local_time(instant: datetime, zone_name: str) -> dict[str, str]:
    local = instant.astimezone(ZoneInfo(zone_name))
    offset_minutes = int(local.utcoffset().total_seconds() // 60)
    label = "GMT"
    if offset_minutes:
        hours, minutes = divmod(abs(offset_minutes), 60)
        label += f"{'+' if offset_minutes > 0 else '-'}{hours}"
        if minutes:
            label += f":{minutes:02d}"
    return {"date": local.date().isoformat(), "time": local.strftime("%H:%M"), "zoneLabel": label}


def find_meeting_slots(payload: FindMeetingPayload) -> dict[str, Any]:
    organizer_zone = ZoneInfo(payload.organizerTimeZone)
    range_start = datetime.combine(payload.startDate, time(), organizer_zone).astimezone(UTC)
    range_end = datetime.combine(
        payload.endDate + timedelta(days=1), time(), organizer_zone
    ).astimezone(UTC)
    all_windows = [working_windows(attendee, range_start, range_end) for attendee in payload.attendees]
    excluded = set(payload.excludedAttendeeIds)
    included_windows = [
        windows for attendee, windows in zip(payload.attendees, all_windows)
        if attendee.id not in excluded
    ]
    shared_windows = included_windows[0] if included_windows else []
    for windows in included_windows[1:]:
        shared_windows = intersect_windows(shared_windows, windows)

    candidates = []
    duration = timedelta(minutes=payload.durationMinutes)
    step = timedelta(minutes=payload.intervalMinutes)
    start = range_start
    while start + duration <= range_end:
        end = start + duration
        attendee_times = []
        for attendee, windows in zip(payload.attendees, all_windows):
            included = attendee.id not in excluded
            attendee_times.append({
                "attendeeId": attendee.id,
                "attendeeName": attendee.name,
                "timezone": attendee.timezone,
                "includedInSearch": included,
                "workingMinutes": overlap_minutes(start, end, windows) if included else 0,
                "fullyInWorkingHours": included and fully_in_hours(start, end, windows),
                "start": local_time(start, attendee.timezone),
                "end": local_time(end, attendee.timezone),
            })
        candidates.append({
            "startUtc": start.isoformat(timespec="milliseconds").replace("+00:00", "Z"),
            "endUtc": end.isoformat(timespec="milliseconds").replace("+00:00", "Z"),
            "workingHoursMatch": bool(included_windows) and fully_in_hours(start, end, shared_windows),
            "sharedWorkingMinutes": overlap_minutes(start, end, shared_windows),
            "attendeeTimes": attendee_times,
        })
        start += step
    candidates.sort(key=lambda slot: (
        -slot["sharedWorkingMinutes"],
        -sum(attendee["fullyInWorkingHours"] for attendee in slot["attendeeTimes"]),
        -sum(attendee["workingMinutes"] for attendee in slot["attendeeTimes"]),
        slot["startUtc"],
    ))
    return {
        "hasSharedWorkingHoursSlot": any(slot["workingHoursMatch"] for slot in candidates),
        "slots": candidates[:payload.limit],
    }
