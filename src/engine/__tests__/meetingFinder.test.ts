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
      start: { date: '2026-03-08', time: '01:00', zoneLabel: 'GMT-5' },
      end: { date: '2026-03-08', time: '03:00', zoneLabel: 'GMT-4' },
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
