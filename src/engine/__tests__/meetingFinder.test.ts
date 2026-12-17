import { describe, expect, it } from 'vitest';
import { findMeetingSlots, MeetingAttendee } from '../meetingFinder';

const weekdays = (startTime: string, endTime: string) => Array.from({ length: 7 }, (_, dayOfWeek) => ({
  dayOfWeek,
  startTime,
  endTime,
  enabled: dayOfWeek >= 1 && dayOfWeek <= 5,
}));

describe('meeting slot finder', () => {
  it('finds a shared slot through a DST spring-forward transition and shows both local clocks', () => {
    const newYork: MeetingAttendee = {
      id: 'ny',
      name: 'New York',
      timezone: 'America/New_York',
      workingHours: [{ dayOfWeek: 0, startTime: '01:00', endTime: '04:00', enabled: true }],
    };

    const result = findMeetingSlots({
      attendees: [newYork],
      startDate: '2026-03-08',
      endDate: '2026-03-08',
      organizerTimeZone: 'America/New_York',
      durationMinutes: 60,
      intervalMinutes: 30,
      limit: 1,
    });

    expect(result.hasSharedWorkingHoursSlot).toBe(true);
    expect(result.slots[0].workingHoursMatch).toBe(true);
    expect(result.slots[0].attendeeTimes[0]).toMatchObject({
      timezone: 'America/New_York',
      start: { date: '2026-03-08', time: '01:00', zoneLabel: 'GMT-5' },
      end: { date: '2026-03-08', time: '03:00', zoneLabel: 'GMT-4' },
    });
  });

  it('includes both occurrences of a repeated working-hour interval without bridging the gap', () => {
    const newYork: MeetingAttendee = {
      id: 'ny',
      name: 'New York',
      timezone: 'America/New_York',
      workingHours: [{ dayOfWeek: 0, startTime: '01:15', endTime: '01:45', enabled: true }],
    };

    const result = findMeetingSlots({
      attendees: [newYork],
      startDate: '2026-11-01',
      endDate: '2026-11-01',
      organizerTimeZone: 'America/New_York',
      durationMinutes: 30,
      intervalMinutes: 15,
      limit: 100,
    });

    expect(result.slots.filter((slot) => slot.workingHoursMatch).map((slot) => slot.startUtc)).toEqual([
      '2026-11-01T05:15:00.000Z',
      '2026-11-01T06:15:00.000Z',
    ]);
    expect(result.slots.find((slot) => slot.startUtc === '2026-11-01T05:30:00.000Z')?.workingHoursMatch).toBe(false);
    expect(result.slots[1].attendeeTimes[0]).toMatchObject({
      start: { time: '01:15', zoneLabel: 'GMT-5' },
      end: { time: '01:45', zoneLabel: 'GMT-5' },
    });
  });

  it('keeps the existing portion of working hours that start in a spring-forward gap', () => {
    const newYork: MeetingAttendee = {
      id: 'ny',
      name: 'New York',
      timezone: 'America/New_York',
      workingHours: [{ dayOfWeek: 0, startTime: '02:30', endTime: '03:30', enabled: true }],
    };

    const result = findMeetingSlots({
      attendees: [newYork],
      startDate: '2026-03-08',
      endDate: '2026-03-08',
      organizerTimeZone: 'America/New_York',
      durationMinutes: 30,
      intervalMinutes: 30,
      limit: 1,
    });

    expect(result.hasSharedWorkingHoursSlot).toBe(true);
    expect(result.slots[0].startUtc).toBe('2026-03-08T07:00:00.000Z');
    expect(result.slots[0].attendeeTimes[0]).toMatchObject({
      start: { time: '03:00', zoneLabel: 'GMT-4' },
      end: { time: '03:30', zoneLabel: 'GMT-4' },
    });
  });

  it('uses attendee-local workdays when the organizer is across the international date line', () => {
    const kiritimati: MeetingAttendee = {
      id: 'kiritimati',
      name: 'Kiritimati',
      timezone: 'Pacific/Kiritimati',
      workingHours: [{ dayOfWeek: 3, startTime: '00:00', endTime: '01:00', enabled: true }],
    };

    const result = findMeetingSlots({
      attendees: [kiritimati],
      startDate: '2026-01-05',
      endDate: '2026-01-05',
      organizerTimeZone: 'Etc/GMT+12',
      durationMinutes: 60,
      intervalMinutes: 60,
      limit: 1,
    });

    expect(result.hasSharedWorkingHoursSlot).toBe(true);
    expect(result.slots[0].startUtc).toBe('2026-01-06T10:00:00.000Z');
    expect(result.slots[0].attendeeTimes[0].start).toMatchObject({
      date: '2026-01-07', time: '00:00', zoneLabel: 'GMT+14',
    });
  });

  it('includes an attendee-local overnight shift two dates before the organizer date', () => {
    const nightShift: MeetingAttendee = {
      id: 'night',
      name: 'Night shift',
      timezone: 'Etc/GMT+12',
      workingHours: [{ dayOfWeek: 6, startTime: '23:00', endTime: '01:00', enabled: true }],
    };

    const result = findMeetingSlots({
      attendees: [nightShift],
      startDate: '2026-01-05',
      endDate: '2026-01-05',
      organizerTimeZone: 'Pacific/Kiritimati',
      durationMinutes: 60,
      intervalMinutes: 60,
      limit: 1,
    });

    expect(result.hasSharedWorkingHoursSlot).toBe(true);
    expect(result.slots[0].startUtc).toBe('2026-01-04T11:00:00.000Z');
    expect(result.slots[0].attendeeTimes[0]).toMatchObject({
      start: { date: '2026-01-03', time: '23:00', zoneLabel: 'GMT-12' },
      end: { date: '2026-01-04', time: '00:00', zoneLabel: 'GMT-12' },
    });
  });

  it('uses the previous day window for overnight working hours', () => {
    const nightShift: MeetingAttendee = {
      id: 'night',
      name: 'Night shift',
      timezone: 'UTC',
      workingHours: [{ dayOfWeek: 0, startTime: '22:00', endTime: '06:00', enabled: true }],
    };

    const result = findMeetingSlots({
      attendees: [nightShift],
      startDate: '2026-01-12',
      endDate: '2026-01-12',
      organizerTimeZone: 'UTC',
      durationMinutes: 60,
      intervalMinutes: 60,
      limit: 1,
    });

    expect(result.hasSharedWorkingHoursSlot).toBe(true);
    expect(result.slots[0].attendeeTimes[0]).toMatchObject({
      start: { date: '2026-01-12', time: '00:00' },
      fullyInWorkingHours: true,
    });
  });

  it('merges overlapping overnight and next-day hours before marking full matches', () => {
    const overlappingHours: MeetingAttendee = {
      id: 'overnight',
      name: 'Overnight schedule',
      timezone: 'UTC',
      workingHours: [
        { dayOfWeek: 0, startTime: '22:00', endTime: '06:00', enabled: true },
        { dayOfWeek: 1, startTime: '00:00', endTime: '04:00', enabled: true },
      ],
    };

    const result = findMeetingSlots({
      attendees: [overlappingHours],
      startDate: '2026-01-11',
      endDate: '2026-01-12',
      organizerTimeZone: 'UTC',
      durationMinutes: 480,
      intervalMinutes: 60,
    });

    expect(result.slots.find((slot) => slot.startUtc === '2026-01-11T20:00:00.000Z')?.workingHoursMatch).toBe(false);
    expect(result.slots.find((slot) => slot.startUtc === '2026-01-11T22:00:00.000Z')?.workingHoursMatch).toBe(true);
  });

  it('reports no shared hours for disjoint workdays and keeps excluded attendees out of scoring', () => {
    const london: MeetingAttendee = {
      id: 'london', name: 'London', timezone: 'Europe/London', workingHours: weekdays('09:00', '17:00'),
    };
    const losAngeles: MeetingAttendee = {
      id: 'la', name: 'Los Angeles', timezone: 'America/Los_Angeles', workingHours: weekdays('09:00', '17:00'),
    };

    const result = findMeetingSlots({
      attendees: [london, losAngeles],
      startDate: '2026-01-05',
      endDate: '2026-01-05',
      organizerTimeZone: 'UTC',
      durationMinutes: 60,
      intervalMinutes: 30,
      limit: 1,
    });

    expect(result.hasSharedWorkingHoursSlot).toBe(false);
    expect(result.slots[0].workingHoursMatch).toBe(false);
    expect(result.slots[0].sharedWorkingMinutes).toBe(0);

    const withExclusion = findMeetingSlots({
      attendees: [london, losAngeles],
      startDate: '2026-01-05',
      endDate: '2026-01-05',
      organizerTimeZone: 'UTC',
      durationMinutes: 60,
      intervalMinutes: 30,
      limit: 1,
      excludedAttendeeIds: ['la'],
    });
    expect(withExclusion.hasSharedWorkingHoursSlot).toBe(true);
    expect(withExclusion.slots[0].attendeeTimes[1].includedInSearch).toBe(false);
  });
});
