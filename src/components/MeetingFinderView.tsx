import React, { useMemo, useState } from 'react';
import { CalendarClock, Check, Clock3, Download, UsersRound } from 'lucide-react';
import { TeamDirectoryProfile } from '../data/teamDirectory';
import { findMeetingSlots, MeetingSlot } from '../engine/meetingFinder';
import { defaultGateway } from '../services/gateway';
import { WorkspaceMember } from '../types/domain';
import './MeetingFinderView.css';

interface MeetingFinderViewProps {
  workspaceId: string;
  profiles: TeamDirectoryProfile[];
  organizer: Pick<WorkspaceMember, 'id' | 'name' | 'email'>;
}

interface ConfirmedInvitation {
  proposalKey: string;
  meetingId?: string;
  meetingDate: string;
  invitation?: string;
}

function dateInputValue(date: Date): string {
  const year = date.getFullYear();
  const month = String(date.getMonth() + 1).padStart(2, '0');
  const day = String(date.getDate()).padStart(2, '0');
  return `${year}-${month}-${day}`;
}

function addDays(date: Date, days: number): Date {
  const next = new Date(date);
  next.setDate(next.getDate() + days);
  return next;
}

function formatUtc(date: string): string {
  return new Date(date).toISOString().replace(/[-:]/g, '').replace(/\.\d{3}Z$/, 'Z');
}

function dateInTimeZone(date: string, timeZone: string): string {
  const parts = new Intl.DateTimeFormat('en-CA', {
    timeZone,
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
  }).formatToParts(new Date(date));
  const values = Object.fromEntries(parts.map(({ type, value }) => [type, value]));
  return `${values.year}-${values.month}-${values.day}`;
}

function escapeIcs(value: string): string {
  return value.replace(/\\/g, '\\\\').replace(/\r?\n/g, '\\n').replace(/,/g, '\\,').replace(/;/g, '\\;');
}

function foldIcsLine(line: string): string {
  const encoder = new TextEncoder();
  const folded: string[] = [];
  let current = '';
  let byteLength = 0;

  for (const character of line) {
    const characterBytes = encoder.encode(character).length;
    if (byteLength + characterBytes > 75 && current) {
      folded.push(current);
      current = ' ';
      byteLength = 1;
    }
    current += character;
    byteLength += characterBytes;
  }

  folded.push(current);
  return folded.join('\r\n');
}

function localRange(slot: MeetingSlot, attendeeId: string): string {
  const attendeeTime = slot.attendeeTimes.find((item) => item.attendeeId === attendeeId);
  if (!attendeeTime) return '';
  const endDate = attendeeTime.start.date === attendeeTime.end.date
    ? ''
    : `${attendeeTime.end.date} `;
  return `${attendeeTime.start.date} ${attendeeTime.start.time}–${endDate}${attendeeTime.end.time}`;
}

function makeInvitationMessage(
  slot: MeetingSlot,
  attendees: TeamDirectoryProfile[],
  durationMinutes: number,
): string {
  const localTimes = attendees.map((attendee) => {
    const time = slot.attendeeTimes.find((item) => item.attendeeId === attendee.id);
    const excluded = time && !time.includedInSearch ? ' (excluded from working-hours match)' : '';
    return `${attendee.name}: ${localRange(slot, attendee.id)} ${time?.start.zoneLabel ?? ''}${excluded}`;
  });
  return [
    'Meeting proposal',
    `Duration: ${durationMinutes} minutes`,
    ...localTimes,
    '',
    'Suggested from profile working hours. Calendar availability has not been checked.',
    'Please reply to confirm or suggest another time.',
  ].join('\n');
}

export const MeetingFinderView: React.FC<MeetingFinderViewProps> = ({ workspaceId, profiles, organizer }) => {
  const attendees = useMemo(
    () => profiles.filter((profile) => profile.workspaceId === workspaceId),
    [profiles, workspaceId],
  );
  const [selectedIds, setSelectedIds] = useState<string[]>(() => attendees.slice(0, 3).map((profile) => profile.id));
  const [excludedIds, setExcludedIds] = useState<string[]>([]);
  const [durationMinutes, setDurationMinutes] = useState(60);
  const [startDate, setStartDate] = useState(() => dateInputValue(new Date()));
  const [endDate, setEndDate] = useState(() => dateInputValue(addDays(new Date(), 14)));
  const [selectedSlotKey, setSelectedSlotKey] = useState('');
  const [shareStatus, setShareStatus] = useState('');
  const [downloadingInvitation, setDownloadingInvitation] = useState(false);
  const [confirmedInvitation, setConfirmedInvitation] = useState<ConfirmedInvitation | null>(null);
  const organizerTimeZone = Intl.DateTimeFormat().resolvedOptions().timeZone;

  const selectedAttendees = useMemo(
    () => attendees.filter((profile) => selectedIds.includes(profile.id)),
    [attendees, selectedIds],
  );
  const search = useMemo(() => {
    if (!selectedAttendees.length || !startDate || !endDate || endDate < startDate) return null;
    try {
      return findMeetingSlots({
        attendees: selectedAttendees.map((profile) => ({
          id: profile.id,
          name: profile.name,
          timezone: profile.timezone,
          workingHours: profile.workingHours,
        })),
        startDate,
        endDate,
        organizerTimeZone,
        durationMinutes,
        limit: 8,
        excludedAttendeeIds: excludedIds.filter((id) => selectedIds.includes(id)),
      });
    } catch (error) {
      return { error: error instanceof Error ? error.message : 'Unable to calculate meeting times.' };
    }
  }, [selectedAttendees, startDate, endDate, durationMinutes, excludedIds, selectedIds, organizerTimeZone]);

  const slots = search && 'slots' in search ? search.slots : [];
  const selectedSlot = slots.find((slot) => `${slot.startUtc}/${slot.endUtc}` === selectedSlotKey) ?? slots[0];
  const proposalAttendees = selectedAttendees;
  const proposalKey = selectedSlot ? JSON.stringify({
    startUtc: selectedSlot.startUtc,
    endUtc: selectedSlot.endUtc,
    durationMinutes,
    organizerId: organizer.id,
    organizerTimeZone,
    attendees: selectedAttendees.map(({ id, name, email, timezone }) => ({ id, name, email, timezone })),
  }) : '';
  const existingInvitation = confirmedInvitation?.proposalKey === proposalKey ? confirmedInvitation : null;
  const toggleId = (id: string, values: string[], setValues: React.Dispatch<React.SetStateAction<string[]>>) => {
    setValues(values.includes(id) ? values.filter((value) => value !== id) : [...values, id]);
    setSelectedSlotKey('');
    setShareStatus('');
  };

  const downloadCalendar = (invitation: string, fileName: string) => {
    const url = URL.createObjectURL(new Blob([invitation], { type: 'text/calendar;charset=utf-8' }));
    const link = document.createElement('a');
    link.href = url;
    link.download = fileName;
    link.click();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  };

  const downloadInvitation = async () => {
    if (!selectedSlot || downloadingInvitation) return;
    setDownloadingInvitation(true);
    setShareStatus('');
    const message = makeInvitationMessage(selectedSlot, selectedAttendees, durationMinutes);

    try {
      if (defaultGateway.getMode() === 'fastapi') {
        const meeting = existingInvitation?.meetingId
          ? { id: existingInvitation.meetingId, meetingDate: existingInvitation.meetingDate }
          : await defaultGateway.createMeeting(workspaceId, {
            title: 'Meeting proposal',
            meetingDate: dateInTimeZone(selectedSlot.startUtc, organizerTimeZone),
            notes: message,
            createdBy: organizer.id,
            startUtc: selectedSlot.startUtc,
            endUtc: selectedSlot.endUtc,
            organizerTimeZone,
            attendees: selectedSlot.attendeeTimes.map((time) => ({
              id: time.attendeeId,
              name: time.attendeeName,
              email: selectedAttendees.find((profile) => profile.id === time.attendeeId)?.email,
              timeZone: time.timezone,
              excludedFromScoring: !time.includedInSearch,
            })),
          });
        if (!existingInvitation?.meetingId) {
          setConfirmedInvitation({ proposalKey, meetingId: meeting.id, meetingDate: meeting.meetingDate });
        }
        const invitation = await defaultGateway.exportMeetingIcs(workspaceId, meeting.id);
        downloadCalendar(invitation, `meeting-proposal-${meeting.meetingDate}.ics`);
      } else if (existingInvitation?.invitation) {
        downloadCalendar(existingInvitation.invitation, `meeting-proposal-${existingInvitation.meetingDate}.ics`);
      } else {
        const attendeeLines = selectedAttendees.map((attendee) =>
          `ATTENDEE;CN=${escapeIcs(attendee.name)};RSVP=TRUE:mailto:${attendee.email}`,
        );
        const invitation = [
          'BEGIN:VCALENDAR',
          'VERSION:2.0',
          'PRODID:-//OrgFlow Studio//Meeting Finder//EN',
          'CALSCALE:GREGORIAN',
          'METHOD:REQUEST',
          'BEGIN:VEVENT',
          `UID:${crypto.randomUUID()}@orgflow-studio`,
          `DTSTAMP:${formatUtc(new Date().toISOString())}`,
          `DTSTART:${formatUtc(selectedSlot.startUtc)}`,
          `DTEND:${formatUtc(selectedSlot.endUtc)}`,
          `ORGANIZER;CN=${escapeIcs(organizer.name)}:mailto:${organizer.email}`,
          `SUMMARY:${escapeIcs('Meeting proposal')}`,
          `DESCRIPTION:${escapeIcs(message)}`,
          'STATUS:TENTATIVE',
          ...attendeeLines,
          'END:VEVENT',
          'END:VCALENDAR',
          '',
        ].map(foldIcsLine).join('\r\n');
        const meetingDate = selectedSlot.startUtc.slice(0, 10);
        setConfirmedInvitation({ proposalKey, meetingDate, invitation });
        downloadCalendar(invitation, `meeting-proposal-${meetingDate}.ics`);
      }
      setShareStatus('Invitation downloaded');
    } catch (error) {
      setShareStatus(error instanceof Error ? error.message : 'Unable to download meeting invitation.');
    } finally {
      setDownloadingInvitation(false);
    }
  };

  const copyMessage = async () => {
    if (!selectedSlot) return;
    try {
      await navigator.clipboard.writeText(makeInvitationMessage(selectedSlot, proposalAttendees, durationMinutes));
      setShareStatus('Invitation message copied');
    } catch {
      setShareStatus('Clipboard access is unavailable in this browser.');
    }
  };

  return (
    <section className="meeting-finder" aria-label="Meeting Finder">
      <header className="meeting-finder-heading">
        <div className="meeting-finder-heading-icon"><CalendarClock size={21} /></div>
        <div>
          <h2>Meeting Finder</h2>
          <p>Find a time that fits profile working hours across time zones.</p>
        </div>
      </header>

      <div className="meeting-finder-layout">
        <aside className="meeting-finder-panel meeting-finder-controls">
          <h3><UsersRound size={17} /> Attendees</h3>
          <div className="meeting-attendee-list">
            {attendees.map((profile) => {
              const selected = selectedIds.includes(profile.id);
              return (
                <div className={`meeting-attendee${selected ? ' is-selected' : ''}`} key={profile.id}>
                  <label className="meeting-attendee-select">
                    <input
                      type="checkbox"
                      aria-label={profile.name}
                      checked={selected}
                      onChange={() => toggleId(profile.id, selectedIds, setSelectedIds)}
                    />
                    <span className="meeting-attendee-name">{profile.name}</span>
                    <small>{profile.timezone}</small>
                  </label>
                  {selected && (
                    <label className="meeting-exclusion">
                      <input
                        type="checkbox"
                        aria-label={`Exclude ${profile.name}`}
                        checked={excludedIds.includes(profile.id)}
                        onChange={() => toggleId(profile.id, excludedIds, setExcludedIds)}
                      />
                      Exclude working hours
                    </label>
                  )}
                </div>
              );
            })}
          </div>

          <div className="meeting-search-options">
            <label>
              <span>Meeting duration</span>
              <select aria-label="Meeting duration" value={durationMinutes} onChange={(event) => setDurationMinutes(Number(event.target.value))}>
                {[30, 45, 60, 90, 120].map((minutes) => <option key={minutes} value={minutes}>{minutes} minutes</option>)}
              </select>
            </label>
            <label>
              <span>Start date</span>
              <input aria-label="Start date" type="date" value={startDate} onChange={(event) => setStartDate(event.target.value)} />
            </label>
            <label>
              <span>End date</span>
              <input aria-label="End date" type="date" value={endDate} min={startDate} onChange={(event) => setEndDate(event.target.value)} />
            </label>
          </div>
          <p className="meeting-timezone-note">Date range uses your browser timezone, {Intl.DateTimeFormat().resolvedOptions().timeZone}.</p>
        </aside>

        <div className="meeting-finder-results-column">
          <section className="meeting-finder-panel meeting-results-panel" aria-label="Suggested meeting times">
            <div className="meeting-results-heading">
              <div>
                <h3><Clock3 size={17} /> Suggested times</h3>
                <p>Working-hour matches use profile hours. Calendar availability is not verified.</p>
              </div>
              {selectedSlot && <span className="meeting-result-count">{slots.length} suggestions</span>}
            </div>

            {selectedAttendees.length === 0 && <p className="meeting-empty-state" role="status">Select at least one attendee to find times.</p>}
            {startDate && endDate < startDate && <p className="meeting-empty-state" role="alert">End date must be on or after the start date.</p>}
            {search && 'error' in search && <p className="meeting-empty-state" role="alert">{search.error}</p>}
            {search && 'hasSharedWorkingHoursSlot' in search && !search.hasSharedWorkingHoursSlot && (
              <p className="meeting-no-overlap" role="status">No shared working-hours slot exists in this date range. Listed times are off-hours compromises.</p>
            )}
            {search && 'hasSharedWorkingHoursSlot' in search && search.slots.length === 0 && (
              <p className="meeting-empty-state" role="status">No candidate times were found in this date range.</p>
            )}

            <div className="meeting-slot-list">
              {slots.map((slot, index) => {
                const key = `${slot.startUtc}/${slot.endUtc}`;
                const chosen = (selectedSlot?.startUtc === slot.startUtc);
                return (
                  <article className={`meeting-slot-card${chosen ? ' is-chosen' : ''}`} key={key}>
                    <button
                      type="button"
                      className="meeting-slot-select"
                      aria-label={`Select proposal ${slot.attendeeTimes[0]?.start.date ?? ''} ${slot.attendeeTimes[0]?.start.time ?? ''}`}
                      aria-pressed={chosen}
                      onClick={() => setSelectedSlotKey(key)}
                    >
                      <span className="meeting-slot-rank">{index + 1}</span>
                      <span className="meeting-slot-summary">
                        <strong>{slot.workingHoursMatch ? 'Working-hour match' : 'Off-hours compromise'}</strong>
                        <small>{slot.sharedWorkingMinutes} shared working-hour minutes</small>
                      </span>
                      {chosen && <Check size={18} aria-hidden="true" />}
                    </button>
                    <div className="meeting-slot-local-times">
                      {slot.attendeeTimes.map((time) => (
                        <div className={time.includedInSearch ? '' : 'is-excluded'} key={time.attendeeId}>
                          <span>{time.attendeeName}</span>
                          <strong>{localRange(slot, time.attendeeId)}</strong>
                          <small>{time.start.zoneLabel} · {time.timezone}{time.includedInSearch ? '' : ' · excluded from match'}</small>
                        </div>
                      ))}
                    </div>
                  </article>
                );
              })}
            </div>

            {selectedSlot && (
              <div className="meeting-proposal-actions">
                <button className="btn btn-primary" type="button" onClick={() => void downloadInvitation()} disabled={downloadingInvitation}>
                  <Download size={16} /> {existingInvitation ? 'Re-download ICS invitation' : 'Download ICS invitation'}
                </button>
                <button className="btn btn-outline" type="button" onClick={() => void copyMessage()}>
                  Copy invitation message
                </button>
                <span role="status" aria-live="polite">{shareStatus}</span>
              </div>
            )}
          </section>
        </div>
      </div>
    </section>
  );
};
