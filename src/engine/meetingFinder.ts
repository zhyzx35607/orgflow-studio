export type Weekday = 0 | 1 | 2 | 3 | 4 | 5 | 6;

export interface WeeklyWorkingHour {
  dayOfWeek: number;
  startTime: string;
  endTime: string;
  enabled: boolean;
}

export interface MeetingAttendee {
  id: string;
  name: string;
  timezone: string;
  workingHours: WeeklyWorkingHour[];
}

export interface FindMeetingSlotsInput {
  attendees: MeetingAttendee[];
  startDate: string;
  endDate: string;
  organizerTimeZone: string;
  durationMinutes: number;
  intervalMinutes?: number;
  limit?: number;
  excludedAttendeeIds?: string[];
}

export interface LocalMeetingTime {
  date: string;
  time: string;
  zoneLabel: string;
}

export interface MeetingSlotAttendeeTime {
  attendeeId: string;
  attendeeName: string;
  timezone: string;
  includedInSearch: boolean;
  workingMinutes: number;
  fullyInWorkingHours: boolean;
  start: LocalMeetingTime;
  end: LocalMeetingTime;
}

export interface MeetingSlot {
  startUtc: string;
  endUtc: string;
  workingHoursMatch: boolean;
  sharedWorkingMinutes: number;
  attendeeTimes: MeetingSlotAttendeeTime[];
}

export interface MeetingSlotSearchResult {
  hasSharedWorkingHoursSlot: boolean;
  slots: MeetingSlot[];
}

interface InstantRange {
  start: number;
  end: number;
}

interface TimeZoneOffsetWindow extends InstantRange {
  offsetMilliseconds: number;
}

interface LocalDateTime {
  year: number;
  month: number;
  day: number;
  hour: number;
  minute: number;
}

const localPartsFormatters = new Map<string, Intl.DateTimeFormat>();
const offsetFormatters = new Map<string, Intl.DateTimeFormat>();

const localPartsFormatter = (timeZone: string) => {
  let formatter = localPartsFormatters.get(timeZone);
  if (!formatter) {
    formatter = new Intl.DateTimeFormat('en-CA', {
      timeZone,
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
      hour: '2-digit',
      minute: '2-digit',
      second: '2-digit',
      hourCycle: 'h23',
    });
    localPartsFormatters.set(timeZone, formatter);
  }
  return formatter;
};

const offsetFormatter = (timeZone: string) => {
  let formatter = offsetFormatters.get(timeZone);
  if (!formatter) {
    formatter = new Intl.DateTimeFormat('en', {
      timeZone,
      timeZoneName: 'shortOffset',
    });
    offsetFormatters.set(timeZone, formatter);
  }
  return formatter;
};

function readLocalParts(instant: number, formatter: Intl.DateTimeFormat): LocalDateTime & { second: number } {
  const parts = Object.fromEntries(formatter.formatToParts(new Date(instant)).map(({ type, value }) => [type, value]));
  return {
    year: Number(parts.year),
    month: Number(parts.month),
    day: Number(parts.day),
    hour: Number(parts.hour),
    minute: Number(parts.minute),
    second: Number(parts.second),
  };
}

function localPartsAsUtc(parts: LocalDateTime & { second?: number }): number {
  return Date.UTC(parts.year, parts.month - 1, parts.day, parts.hour, parts.minute, parts.second ?? 0);
}

function sameLocalDateTime(left: LocalDateTime & { second?: number }, right: LocalDateTime): boolean {
  return left.year === right.year && left.month === right.month && left.day === right.day
    && left.hour === right.hour && left.minute === right.minute && (left.second ?? 0) === 0;
}

function timeZoneOffsetAt(instant: number, formatter: Intl.DateTimeFormat): number {
  const wholeSecond = Math.floor(instant / 1000) * 1000;
  return localPartsAsUtc(readLocalParts(wholeSecond, formatter)) - wholeSecond;
}

function localDateTimeToInstant(local: LocalDateTime, timeZone: string): number {
  const formatter = localPartsFormatter(timeZone);
  const target = localPartsAsUtc(local);
  const offsets = new Set<number>();

  for (let hours = -36; hours <= 36; hours += 6) {
    const sample = target + hours * 60 * 60 * 1000;
    offsets.add(timeZoneOffsetAt(sample, formatter));
  }

  const candidates = [...offsets].map((offset) => target - offset);
  const exact = candidates
    .filter((candidate) => sameLocalDateTime(readLocalParts(candidate, formatter), local))
    .sort((left, right) => left - right);
  if (exact.length) return exact[0];

  // A wall time skipped by a spring-forward transition maps to the first valid
  // wall time after the gap, matching the usual compatible disambiguation.
  const afterGap = candidates
    .map((instant) => ({ instant, localValue: localPartsAsUtc(readLocalParts(instant, formatter)) }))
    .filter(({ localValue }) => localValue > target)
    .sort((left, right) => left.localValue - right.localValue || left.instant - right.instant);
  if (afterGap.length) return afterGap[0].instant;

  return candidates.sort((left, right) => right - left)[0];
}

function parseDate(value: string): { year: number; month: number; day: number } {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value);
  if (!match) throw new RangeError(`Invalid local date: ${value}`);
  const [, yearText, monthText, dayText] = match;
  const year = Number(yearText);
  const month = Number(monthText);
  const day = Number(dayText);
  const check = new Date(Date.UTC(year, month - 1, day));
  if (check.getUTCFullYear() !== year || check.getUTCMonth() !== month - 1 || check.getUTCDate() !== day) {
    throw new RangeError(`Invalid local date: ${value}`);
  }
  return { year, month, day };
}

function formatDate({ year, month, day }: { year: number; month: number; day: number }): string {
  return `${year.toString().padStart(4, '0')}-${month.toString().padStart(2, '0')}-${day.toString().padStart(2, '0')}`;
}

function addLocalDays(date: { year: number; month: number; day: number }, days: number) {
  const next = new Date(Date.UTC(date.year, date.month - 1, date.day + days));
  return { year: next.getUTCFullYear(), month: next.getUTCMonth() + 1, day: next.getUTCDate() };
}

function parseClock(value: string): number {
  const match = /^(\d{2}):(\d{2})$/.exec(value);
  if (!match) throw new RangeError(`Invalid working-hour time: ${value}`);
  const hours = Number(match[1]);
  const minutes = Number(match[2]);
  if (hours > 23 || minutes > 59) throw new RangeError(`Invalid working-hour time: ${value}`);
  return hours * 60 + minutes;
}

function buildTimeZoneOffsetWindows(
  formatter: Intl.DateTimeFormat,
  rangeStart: number,
  rangeEnd: number,
): TimeZoneOffsetWindow[] {
  const windows: TimeZoneOffsetWindow[] = [];
  const sampleStep = 6 * 60 * 60 * 1000;
  let windowStart = rangeStart;
  let offsetMilliseconds = timeZoneOffsetAt(rangeStart, formatter);

  for (let sampleStart = rangeStart; sampleStart < rangeEnd; sampleStart += sampleStep) {
    const sampleEnd = Math.min(sampleStart + sampleStep, rangeEnd);
    const nextOffset = timeZoneOffsetAt(sampleEnd, formatter);
    if (nextOffset === offsetMilliseconds) continue;

    let beforeTransition = sampleStart;
    let afterTransition = sampleEnd;
    while (afterTransition - beforeTransition > 1000) {
      const midpoint = Math.floor((beforeTransition + afterTransition) / 2000) * 1000;
      if (timeZoneOffsetAt(midpoint, formatter) === offsetMilliseconds) beforeTransition = midpoint;
      else afterTransition = midpoint;
    }

    windows.push({ start: windowStart, end: afterTransition, offsetMilliseconds });
    windowStart = afterTransition;
    offsetMilliseconds = nextOffset;
  }

  if (windowStart < rangeEnd) windows.push({ start: windowStart, end: rangeEnd, offsetMilliseconds });
  return windows;
}

function buildWorkingWindows(attendee: MeetingAttendee, rangeStart: number, rangeEnd: number): InstantRange[] {
  const formatter = localPartsFormatter(attendee.timezone);
  const first = addLocalDays(readLocalParts(rangeStart, formatter), -1);
  const last = readLocalParts(rangeEnd - 1, formatter);
  const offsetWindows = buildTimeZoneOffsetWindows(formatter, rangeStart, rangeEnd);
  const ranges: InstantRange[] = [];

  for (let cursor = first; formatDate(cursor) <= formatDate(last); cursor = addLocalDays(cursor, 1)) {
    const weekday = new Date(Date.UTC(cursor.year, cursor.month - 1, cursor.day)).getUTCDay() as Weekday;
    for (const hours of attendee.workingHours.filter((entry) => entry.enabled && entry.dayOfWeek === weekday)) {
      const startMinute = parseClock(hours.startTime);
      const endMinute = parseClock(hours.endTime);
      if (startMinute === endMinute) continue;
      const localStart = localPartsAsUtc({
        ...cursor,
        hour: Math.floor(startMinute / 60),
        minute: startMinute % 60,
      });
      const endDate = endMinute < startMinute ? addLocalDays(cursor, 1) : cursor;
      const localEnd = localPartsAsUtc({
        ...endDate,
        hour: Math.floor(endMinute / 60),
        minute: endMinute % 60,
      });

      // Intersect each offset separately so repeated wall times remain available
      // and skipped wall times contribute no working minutes.
      for (const window of offsetWindows) {
        const start = Math.max(window.start, localStart - window.offsetMilliseconds);
        const end = Math.min(window.end, localEnd - window.offsetMilliseconds);
        if (end > start) ranges.push({ start, end });
      }
    }
  }

  return mergeWindows(ranges);
}

function mergeWindows(windows: InstantRange[]): InstantRange[] {
  const merged: InstantRange[] = [];
  for (const window of windows.sort((left, right) => left.start - right.start)) {
    const previous = merged[merged.length - 1];
    if (previous && window.start <= previous.end) {
      previous.end = Math.max(previous.end, window.end);
    } else {
      merged.push({ ...window });
    }
  }
  return merged;
}

function overlapMinutes(start: number, end: number, windows: InstantRange[]): number {
  let total = 0;
  for (const window of windows) {
    if (window.start >= end) break;
    total += Math.max(0, Math.min(end, window.end) - Math.max(start, window.start));
  }
  return Math.floor(total / 60_000);
}

function intersectWindows(left: InstantRange[], right: InstantRange[]): InstantRange[] {
  const intersections: InstantRange[] = [];
  let leftIndex = 0;
  let rightIndex = 0;

  while (leftIndex < left.length && rightIndex < right.length) {
    const a = left[leftIndex];
    const b = right[rightIndex];
    const start = Math.max(a.start, b.start);
    const end = Math.min(a.end, b.end);
    if (end > start) intersections.push({ start, end });
    if (a.end < b.end) leftIndex += 1;
    else rightIndex += 1;
  }
  return intersections;
}

function formatLocalTime(instant: number, timeZone: string): LocalMeetingTime {
  const formatter = localPartsFormatter(timeZone);
  const parts = readLocalParts(instant, formatter);
  const zoneLabel = offsetFormatter(timeZone).formatToParts(new Date(instant))
    .find(({ type }) => type === 'timeZoneName')?.value ?? timeZone;
  return {
    date: formatDate(parts),
    time: `${parts.hour.toString().padStart(2, '0')}:${parts.minute.toString().padStart(2, '0')}`,
    zoneLabel,
  };
}

export function findMeetingSlots(input: FindMeetingSlotsInput): MeetingSlotSearchResult {
  const {
    attendees,
    startDate,
    endDate,
    organizerTimeZone,
    durationMinutes,
    intervalMinutes = 30,
    limit = 8,
    excludedAttendeeIds = [],
  } = input;
  const first = parseDate(startDate);
  const last = parseDate(endDate);
  if (startDate > endDate) throw new RangeError('The meeting search start date must not follow the end date.');
  if (!Number.isInteger(durationMinutes) || durationMinutes <= 0) throw new RangeError('Meeting duration must be a positive number of minutes.');
  if (!Number.isInteger(intervalMinutes) || intervalMinutes <= 0) throw new RangeError('Search interval must be a positive number of minutes.');
  if (!Number.isInteger(limit) || limit < 0) throw new RangeError('Suggestion limit must be zero or greater.');

  const rangeStart = localDateTimeToInstant({ ...first, hour: 0, minute: 0 }, organizerTimeZone);
  const rangeEnd = localDateTimeToInstant({ ...addLocalDays(last, 1), hour: 0, minute: 0 }, organizerTimeZone);
  const includedAttendees = attendees.filter((attendee) => !excludedAttendeeIds.includes(attendee.id));
  const allWindows = attendees.map((attendee) => buildWorkingWindows(attendee, rangeStart, rangeEnd));
  const includedWindows = attendees
    .map((attendee, index) => ({ attendee, windows: allWindows[index] }))
    .filter(({ attendee }) => !excludedAttendeeIds.includes(attendee.id));

  let sharedWindows = includedWindows[0]?.windows ?? [];
  for (const attendeeWindows of includedWindows.slice(1)) {
    sharedWindows = intersectWindows(sharedWindows, attendeeWindows.windows);
  }

  const candidates: Array<MeetingSlot & { totalWorkingMinutes: number; fullyInHoursCount: number }> = [];
  const durationMs = durationMinutes * 60_000;
  const stepMs = intervalMinutes * 60_000;
  for (let start = rangeStart; start + durationMs <= rangeEnd; start += stepMs) {
    const end = start + durationMs;
    const attendeeTimes = attendees.map((attendee, index) => {
      const includedInSearch = !excludedAttendeeIds.includes(attendee.id);
      const workingMinutes = includedInSearch ? overlapMinutes(start, end, allWindows[index]) : 0;
      const fullyInWorkingHours = includedInSearch && allWindows[index].some(
        (window) => window.start <= start && window.end >= end,
      );
      return {
        attendeeId: attendee.id,
        attendeeName: attendee.name,
        timezone: attendee.timezone,
        includedInSearch,
        workingMinutes,
        fullyInWorkingHours,
        start: formatLocalTime(start, attendee.timezone),
        end: formatLocalTime(end, attendee.timezone),
      };
    });
    const sharedWorkingMinutes = includedAttendees.length
      ? overlapMinutes(start, end, sharedWindows)
      : 0;
    candidates.push({
      startUtc: new Date(start).toISOString(),
      endUtc: new Date(end).toISOString(),
      workingHoursMatch: includedAttendees.length > 0 && sharedWindows.some(
        (window) => window.start <= start && window.end >= end,
      ),
      sharedWorkingMinutes,
      attendeeTimes,
      totalWorkingMinutes: attendeeTimes
        .filter((attendee) => attendee.includedInSearch)
        .reduce((total, attendee) => total + attendee.workingMinutes, 0),
      fullyInHoursCount: attendeeTimes.filter((attendee) => attendee.fullyInWorkingHours).length,
    });
  }

  candidates.sort((left, right) => right.sharedWorkingMinutes - left.sharedWorkingMinutes
    || right.fullyInHoursCount - left.fullyInHoursCount
    || right.totalWorkingMinutes - left.totalWorkingMinutes
    || left.startUtc.localeCompare(right.startUtc));

  const slots = candidates.slice(0, limit).map((candidate) => ({
    startUtc: candidate.startUtc,
    endUtc: candidate.endUtc,
    workingHoursMatch: candidate.workingHoursMatch,
    sharedWorkingMinutes: candidate.sharedWorkingMinutes,
    attendeeTimes: candidate.attendeeTimes,
  }));
  return {
    hasSharedWorkingHoursSlot: candidates.some((candidate) => candidate.workingHoursMatch),
    slots,
  };
}
