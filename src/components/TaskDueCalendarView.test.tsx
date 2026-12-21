import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import '@testing-library/jest-dom/vitest';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { ProjectTask } from '../types/domain';
import { TaskDueCalendarView } from './TaskDueCalendarView';

const originalCreateObjectURL = Object.getOwnPropertyDescriptor(URL, 'createObjectURL');
const createObjectURL = vi.fn((_blob: Blob) => 'blob:task-due-calendar');
let downloadedLink: HTMLAnchorElement | undefined;

const makeTask = (overrides: Partial<ProjectTask> & Pick<ProjectTask, 'id' | 'title' | 'dueDate'>): ProjectTask => {
  const { id, title, dueDate, ...rest } = overrides;
  return {
    id,
    workspaceId: 'workspace_test',
    meetingId: 'meeting_test',
    title,
    assigneeId: 'member_test',
    assigneeName: '林晓',
    meetingTitle: '任务日历测试',
    dueDate,
    sourcePassage: '',
    status: 'open',
    dependsOnTaskIds: [],
    createdAt: '2026-12-01T00:00:00.000Z',
    updatedAt: '2026-12-01T00:00:00.000Z',
    ...rest,
  };
};

beforeEach(() => {
  vi.useFakeTimers({ toFake: ['Date'] });
  vi.setSystemTime(new Date(2026, 11, 16, 12));
  createObjectURL.mockClear();
  downloadedLink = undefined;
  Object.defineProperty(URL, 'createObjectURL', { configurable: true, value: createObjectURL });
  vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) {
    downloadedLink = this;
  });
});

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  if (originalCreateObjectURL) Object.defineProperty(URL, 'createObjectURL', originalCreateObjectURL);
  else Reflect.deleteProperty(URL, 'createObjectURL');
  vi.restoreAllMocks();
});

async function readBlob(blob: Blob): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result));
    reader.onerror = () => reject(reader.error);
    reader.readAsText(blob);
  });
}

it('groups dated tasks in the week view, marks status by local date, and opens a task when clicked', () => {
  const tasks = [
    makeTask({ id: 'overdue', title: '逾期任务', dueDate: '2026-12-15' }),
    makeTask({ id: 'today', title: '今日任务', dueDate: '2026-12-16' }),
    makeTask({ id: 'three-days', title: '三日内任务', dueDate: '2026-12-19' }),
    makeTask({ id: 'later', title: '后续任务', dueDate: '2026-12-20' }),
    makeTask({ id: 'completed', title: '已完成任务', dueDate: '2026-12-16', status: 'completed' }),
    makeTask({ id: 'no-date', title: '无日期任务', dueDate: '' }),
    makeTask({ id: 'invalid-date', title: '无效日期任务', dueDate: '2026-02-30' }),
  ];
  const onOpenTask = vi.fn();
  render(<TaskDueCalendarView tasks={tasks} loading={false} error="" onOpenTask={onOpenTask} />);

  const calendar = screen.getByRole('grid', { name: '任务截止日历' });
  expect(calendar.querySelectorAll('[role="gridcell"]')).toHaveLength(7);
  expect(calendar.querySelector('[data-task-id="overdue"]')).toHaveClass('task-calendar-event-overdue');
  expect(calendar.querySelector('[data-task-id="today"]')).toHaveClass('task-calendar-event-upcoming');
  expect(calendar.querySelector('[data-task-id="three-days"]')).toHaveClass('task-calendar-event-upcoming');
  expect(calendar.querySelector('[data-task-id="later"]')).toHaveClass('task-calendar-event-open');
  expect(calendar.querySelector('[data-task-id="completed"]')).toHaveClass('task-calendar-event-completed');
  expect(calendar.querySelector('[data-task-id="no-date"]')).toBeNull();
  expect(calendar.querySelector('[data-task-id="invalid-date"]')).toBeNull();

  const todayEvent = screen.getByRole('button', { name: /^打开任务：今日任务/ });
  expect(todayEvent).toHaveAttribute('data-task-id', 'today');
  fireEvent.click(todayEvent);
  expect(onOpenTask).toHaveBeenCalledWith('today');

  expect(screen.getByRole('button', { name: '上一周' })).toBeTruthy();
  fireEvent.click(screen.getByRole('button', { name: '下一周' }));
  expect(screen.queryByRole('button', { name: /^打开任务：今日任务/ })).toBeNull();
  fireEvent.click(screen.getByRole('button', { name: '本周' }));
  expect(screen.getByRole('button', { name: /^打开任务：今日任务/ })).toBeTruthy();
});

it('shows month-grid boundary dates and changes navigation controls with the selected period', () => {
  const tasks = [
    makeTask({ id: 'leading-day', title: '上月末任务', dueDate: '2026-11-30' }),
    makeTask({ id: 'trailing-day', title: '下月初任务', dueDate: '2027-01-03' }),
    makeTask({ id: 'next-month', title: '下月任务', dueDate: '2027-01-12' }),
  ];
  render(<TaskDueCalendarView tasks={tasks} loading={false} error="" onOpenTask={vi.fn()} />);

  fireEvent.click(screen.getByRole('button', { name: '月视图' }));
  const calendar = screen.getByRole('grid', { name: '任务截止日历' });
  expect(calendar.querySelectorAll('[role="gridcell"]')).toHaveLength(35);
  expect(within(calendar).getByRole('button', { name: /^打开任务：上月末任务/ })).toBeTruthy();
  expect(within(calendar).getByRole('button', { name: /^打开任务：下月初任务/ })).toBeTruthy();
  expect(within(calendar).queryByRole('button', { name: /^打开任务：下月任务/ })).toBeNull();
  expect(screen.getByRole('button', { name: '上个月' })).toBeTruthy();
  expect(screen.getByRole('button', { name: '下个月' })).toBeTruthy();
  expect(screen.getByRole('button', { name: '本月' })).toBeTruthy();

  fireEvent.click(screen.getByRole('button', { name: '下个月' }));
  expect(screen.getByText('2027年1月')).toBeTruthy();
  expect(screen.getByRole('button', { name: /^打开任务：下月任务/ })).toBeTruthy();
  fireEvent.click(screen.getByRole('button', { name: '上个月' }));
  expect(screen.getByText('2026年12月')).toBeTruthy();
});

it('announces loading and error feedback in Chinese', () => {
  render(<TaskDueCalendarView tasks={[]} loading error="暂时无法连接" onOpenTask={vi.fn()} />);

  expect(screen.getByRole('status')).toHaveTextContent('正在加载任务');
  expect(screen.getByRole('alert')).toHaveTextContent('加载任务失败：暂时无法连接');
});

it('exports only visible due dates as escaped, folded all-day ICS events', async () => {
  const dueDate = '2026-12-16';
  const title = '汇总,修复;路径\\清单\n第二行';
  const tasks = [
    makeTask({
      id: 'in-range',
      title,
      dueDate,
      startDate: '2026-12-10',
      endDate: '2026-12-18',
      sourcePassage: '长来源'.repeat(40),
    }),
    makeTask({ id: 'out-of-range', title: '下周任务', dueDate: '2026-12-21' }),
    makeTask({ id: 'undated', title: '无截止日期', dueDate: '' }),
    makeTask({ id: 'invalid', title: '无效日期', dueDate: '2026-02-30' }),
  ];
  render(<TaskDueCalendarView tasks={tasks} loading={false} error="" onOpenTask={vi.fn()} />);

  fireEvent.click(screen.getByRole('button', { name: '导出 ICS' }));

  expect(createObjectURL).toHaveBeenCalledOnce();
  const blob = createObjectURL.mock.calls[0][0];
  const calendar = await readBlob(blob);
  expect(blob.type).toBe('text/calendar;charset=utf-8');
  expect(downloadedLink?.download).toBe('任务截止日历.ics');
  expect(calendar).toContain('BEGIN:VCALENDAR\r\n');
  expect(calendar).toContain('END:VCALENDAR\r\n');
  expect(calendar).toContain('SUMMARY:汇总\\,修复\\;路径\\\\清单\\n第二行');
  expect(calendar).toContain('DTSTART;VALUE=DATE:20261216');
  expect(calendar).toContain('DTEND;VALUE=DATE:20261217');
  expect(calendar).toContain('任务 ID: in-range');
  expect(calendar).not.toContain('out-of-range');
  expect(calendar).not.toContain('undated');
  expect(calendar).not.toContain('invalid');
  expect(calendar.match(/BEGIN:VEVENT/g)).toHaveLength(1);
  expect(calendar).not.toMatch(/(?<!\r)\n/);
  expect(calendar.split('\r\n').every((line) => new TextEncoder().encode(line).length <= 75)).toBe(true);
  expect(screen.getByRole('status')).toHaveTextContent('已导出当前显示时段的 1 项任务。');
});

it('exports the full month grid and advances the exclusive end date across the year boundary', async () => {
  const tasks = [
    makeTask({ id: 'leading-day', title: '上月末任务', dueDate: '2026-11-30' }),
    makeTask({ id: 'year-end', title: '年末任务', dueDate: '2026-12-31' }),
    makeTask({ id: 'trailing-day', title: '下月初任务', dueDate: '2027-01-03' }),
    makeTask({ id: 'before-grid', title: '网格前任务', dueDate: '2026-11-29' }),
    makeTask({ id: 'after-grid', title: '网格后任务', dueDate: '2027-01-04' }),
  ];
  render(<TaskDueCalendarView tasks={tasks} loading={false} error="" onOpenTask={vi.fn()} />);

  fireEvent.click(screen.getByRole('button', { name: '月视图' }));
  fireEvent.click(screen.getByRole('button', { name: '导出 ICS' }));

  expect(createObjectURL).toHaveBeenCalledOnce();
  const calendar = await readBlob(createObjectURL.mock.calls[0][0]);
  expect(calendar.match(/BEGIN:VEVENT/g)).toHaveLength(3);
  expect(calendar).toContain('DTSTART;VALUE=DATE:20261130\r\nDTEND;VALUE=DATE:20261201');
  expect(calendar).toContain('DTSTART;VALUE=DATE:20261231\r\nDTEND;VALUE=DATE:20270101');
  expect(calendar).toContain('DTSTART;VALUE=DATE:20270103\r\nDTEND;VALUE=DATE:20270104');
  expect(calendar).not.toContain('before-grid');
  expect(calendar).not.toContain('after-grid');
  expect(screen.getByRole('status')).toHaveTextContent('已导出当前显示时段的 3 项任务。');
});

it('downloads a valid empty ICS calendar when the visible range has no tasks', async () => {
  const tasks = [makeTask({ id: 'next-week', title: '下周任务', dueDate: '2026-12-21' })];
  render(<TaskDueCalendarView tasks={tasks} loading={false} error="" onOpenTask={vi.fn()} />);

  fireEvent.click(screen.getByRole('button', { name: '导出 ICS' }));

  expect(createObjectURL).toHaveBeenCalledOnce();
  const blob = createObjectURL.mock.calls[0][0];
  const calendar = await readBlob(blob);
  expect(blob.type).toBe('text/calendar;charset=utf-8');
  expect(downloadedLink?.download).toBe('任务截止日历.ics');
  expect(calendar).toBe([
    'BEGIN:VCALENDAR',
    'VERSION:2.0',
    'PRODID:-//OrgFlow Studio//Task Due Calendar//ZH',
    'CALSCALE:GREGORIAN',
    'BEGIN:VTIMEZONE',
    'TZID:UTC',
    'BEGIN:STANDARD',
    'DTSTART:19700101T000000',
    'TZOFFSETFROM:+0000',
    'TZOFFSETTO:+0000',
    'END:STANDARD',
    'END:VTIMEZONE',
    'END:VCALENDAR',
    '',
  ].join('\r\n'));
  expect(screen.getByRole('status')).toHaveTextContent('当前显示时段没有任务，已下载空日历文件。');
});

it('disables ICS export while tasks are loading', () => {
  render(<TaskDueCalendarView tasks={[]} loading error="" onOpenTask={vi.fn()} />);

  const exportButton = screen.getByRole('button', { name: '导出 ICS' });
  expect(exportButton).toBeDisabled();
  fireEvent.click(exportButton);
  expect(createObjectURL).not.toHaveBeenCalled();
});

it('clears export feedback when the displayed calendar range changes', () => {
  render(<TaskDueCalendarView tasks={[]} loading={false} error="" onOpenTask={vi.fn()} />);

  const exportCalendar = () => {
    fireEvent.click(screen.getByRole('button', { name: '导出 ICS' }));
    expect(screen.getByRole('status')).toHaveTextContent('当前显示时段没有任务，已下载空日历文件。');
  };

  exportCalendar();
  fireEvent.click(screen.getByRole('button', { name: '下一周' }));
  expect(screen.queryByRole('status')).toBeNull();

  exportCalendar();
  fireEvent.click(screen.getByRole('button', { name: '本周' }));
  expect(screen.queryByRole('status')).toBeNull();

  exportCalendar();
  fireEvent.click(screen.getByRole('button', { name: '月视图' }));
  expect(screen.queryByRole('status')).toBeNull();

  exportCalendar();
  fireEvent.click(screen.getByRole('button', { name: '周视图' }));
  expect(screen.queryByRole('status')).toBeNull();
});
