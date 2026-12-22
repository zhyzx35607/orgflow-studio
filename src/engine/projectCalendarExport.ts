import { Meeting, ProjectTask } from '../types/domain';
import { buildMilestoneCalendar, MilestoneCalendarFilters, ProjectMilestone } from './milestoneCalendar';

export interface ProjectCalendarResult {
  milestones: ProjectMilestone[];
  dueTasks: ProjectTask[];
}

interface ProjectCalendarExportOptions {
  workspaceId: string;
  projects: Meeting[];
  tasks: ProjectTask[];
  filters: MilestoneCalendarFilters;
  baseUrl: string;
  now?: Date;
}

function escapeIcsText(value: string): string {
  return value
    .replace(/\\/g, '\\\\')
    .replace(/\r\n|\r|\n/g, '\\n')
    .replace(/,/g, '\\,')
    .replace(/;/g, '\\;');
}

function foldIcsLine(line: string): string[] {
  const encoder = new TextEncoder();
  const folded: string[] = [];
  let chunk = '';
  let octets = 0;
  let continuation = false;
  for (const character of line) {
    const characterOctets = encoder.encode(character).length;
    const limit = continuation ? 74 : 75;
    if (octets + characterOctets > limit) {
      folded.push(`${continuation ? ' ' : ''}${chunk}`);
      chunk = character;
      octets = characterOctets;
      continuation = true;
    } else {
      chunk += character;
      octets += characterOctets;
    }
  }
  folded.push(`${continuation ? ' ' : ''}${chunk}`);
  return folded;
}

function isCalendarDate(value: string): boolean {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value) || value.startsWith('0000-')) return false;
  const parsed = new Date(`${value}T00:00:00.000Z`);
  return !Number.isNaN(parsed.getTime()) && parsed.toISOString().slice(0, 10) === value;
}

function formatUtcDateTime(value: Date): string {
  return value.toISOString().replace(/[-:]/g, '').replace(/\.\d{3}Z$/, 'Z');
}

function utcCalendarDateTime(value: string): string | null {
  const match = /^(\d{4}-\d{2}-\d{2})T(\d{2}):(\d{2})(?::(\d{2})(?:\.\d+)?)?(Z|[+-](\d{2}):?(\d{2}))$/.exec(value);
  if (!match || !isCalendarDate(match[1]) || Number(match[2]) > 23 || Number(match[3]) > 59 ||
    Number(match[4] ?? 0) > 59 || Number(match[6] ?? 0) > 23 || Number(match[7] ?? 0) > 59) return null;
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime()) || parsed.getUTCFullYear() < 1 || parsed.getUTCFullYear() > 9999) return null;
  return formatUtcDateTime(parsed);
}

function nextCalendarDate(value: string): string | null {
  const nextDate = new Date(new Date(`${value}T00:00:00.000Z`).getTime() + 86_400_000);
  return nextDate.getUTCFullYear() <= 9999 ? nextDate.toISOString().slice(0, 10).replace(/-/g, '') : null;
}

function detailUrl(baseUrl: string, workspaceId: string, meetingId: string, taskId?: string): string {
  const url = new URL(baseUrl);
  const parameters = new URLSearchParams({ workspace: workspaceId, project: meetingId });
  if (taskId) parameters.set('task', taskId);
  url.hash = parameters.toString();
  return url.toString();
}

function eventLines(
  meeting: Pick<Meeting, 'workspaceId' | 'id' | 'title' | 'startUtc' | 'endUtc'>,
  title: string,
  itemId: string,
  type: 'milestone' | 'task',
  date: string,
  baseUrl: string,
  stamp: string,
  taskId?: string,
): string[] {
  const startUtc = type === 'milestone' ? utcCalendarDateTime(meeting.startUtc ?? '') : null;
  const endUtc = type === 'milestone' ? utcCalendarDateTime(meeting.endUtc ?? '') : null;
  const endDateTime = startUtc && endUtc && endUtc > startUtc ? endUtc : null;
  const endDate = nextCalendarDate(date);
  const projectTitle = meeting.title || meeting.id;
  const uid = [meeting.workspaceId, meeting.id, type, itemId].map(encodeURIComponent).join(':') + '@orgflow-studio';
  const link = detailUrl(baseUrl, meeting.workspaceId, meeting.id, taskId);
  return [
    'BEGIN:VEVENT',
    `UID:${uid}`,
    `DTSTAMP:${stamp}`,
    ...(startUtc ? [
      `DTSTART:${startUtc}`,
      ...(endDateTime ? [`DTEND:${endDateTime}`] : []),
    ] : [
      `DTSTART;VALUE=DATE:${date.replace(/-/g, '')}`,
      ...(endDate ? [`DTEND;VALUE=DATE:${endDate}`] : []),
    ]),
    `SUMMARY:${escapeIcsText(`${projectTitle} · ${title}`)}`,
    `URL:${link}`,
    `DESCRIPTION:${escapeIcsText(`项目：${projectTitle}\n事项：${title}\n详情：${link}`)}`,
    'END:VEVENT',
  ];
}

export function buildProjectCalendarIcs(calendar: ProjectCalendarResult, baseUrl: string, now = new Date()): string {
  const stamp = formatUtcDateTime(now);
  const lines = [
    'BEGIN:VCALENDAR',
    'VERSION:2.0',
    'PRODID:-//OrgFlow Studio//Project Calendar//ZH',
    'CALSCALE:GREGORIAN',
  ];
  for (const milestone of calendar.milestones) {
    const { project, totalTasks, completedTasks } = milestone;
    if (totalTasks > 0 && completedTasks === totalTasks) continue;
    if (!isCalendarDate(project.meetingDate)) continue;
    lines.push(...eventLines(project, '里程碑', project.id, 'milestone', project.meetingDate, baseUrl, stamp));
  }
  for (const task of calendar.dueTasks) {
    if (task.status !== 'open' || !isCalendarDate(task.dueDate)) continue;
    const project = { workspaceId: task.workspaceId, id: task.meetingId, title: task.meetingTitle };
    lines.push(...eventLines(project, task.title, task.id, 'task', task.dueDate, baseUrl, stamp, task.id));
  }
  lines.push('END:VCALENDAR');
  return `${lines.flatMap(foldIcsLine).join('\r\n')}\r\n`;
}

export function buildProjectCalendarExport({
  workspaceId, projects, tasks, filters, baseUrl, now,
}: ProjectCalendarExportOptions): { calendar: string; eventCount: number } {
  const scopedProjects = projects.filter((project) => project.workspaceId === workspaceId);
  const projectsById = new Map(scopedProjects.map((project) => [project.id, project]));
  const scopedTasks = tasks
    .filter((task) => task.workspaceId === workspaceId && projectsById.has(task.meetingId))
    .map((task) => ({ ...task, meetingTitle: projectsById.get(task.meetingId)!.title }));
  const invalidRange = Boolean(
    (filters.startDate && !isCalendarDate(filters.startDate)) ||
    (filters.endDate && !isCalendarDate(filters.endDate)),
  );
  const result = invalidRange
    ? { milestones: [], dueTasks: [] }
    : buildMilestoneCalendar(scopedProjects, scopedTasks, filters);
  const calendar = buildProjectCalendarIcs(result, baseUrl, now);
  return { calendar, eventCount: calendar.split('BEGIN:VEVENT\r\n').length - 1 };
}
