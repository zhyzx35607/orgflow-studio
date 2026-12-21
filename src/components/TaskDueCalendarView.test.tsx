import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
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

it('groups dated tasks by local date, opens inline details, and keeps explicit original-task navigation', () => {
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
  expect(onOpenTask).not.toHaveBeenCalled();
  const details = screen.getByRole('region', { name: '任务详情' });
  expect(within(details).getByRole('heading', { name: '今日任务' })).toBeTruthy();
  expect(details).toHaveTextContent('截止日期：2026-12-16');
  fireEvent.click(within(details).getByRole('button', { name: '打开原任务' }));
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

const openScheduleEditor = (title: string) => {
  fireEvent.click(screen.getByRole('button', { name: new RegExp(`^打开任务：${title}`) }));
  const details = screen.getByRole('region', { name: '任务详情' });
  fireEvent.click(within(details).getByRole('button', { name: '调整任务日期' }));
  return details;
};

const changeSchedule = (details: HTMLElement, title: string, startDate: string, endDate: string) => {
  fireEvent.change(within(details).getByLabelText(`开始日期 ${title}`), { target: { value: startDate } });
  fireEvent.change(within(details).getByLabelText(`结束日期 ${title}`), { target: { value: endDate } });
};

it.each([
  { description: 'single-day', startDate: '2026-12-17', endDate: '2026-12-17' },
  { description: 'multi-day', startDate: '2026-12-14', endDate: '2026-12-19' },
])('saves a $description schedule inline and reflects the returned task without opening the original page', async ({ startDate, endDate }) => {
  const task = makeTask({
    id: 'reschedule',
    title: '日历内改期任务',
    dueDate: '2026-12-16',
    startDate: '2026-12-15',
    endDate: '2026-12-16',
  });
  const onSaveTaskSchedule = vi.fn().mockResolvedValue(undefined);
  const onOpenTask = vi.fn();
  const props = { loading: false, error: '', canEditTaskSchedule: true, onSaveTaskSchedule, onOpenTask };
  const { rerender } = render(<TaskDueCalendarView tasks={[task]} {...props} />);

  const details = openScheduleEditor(task.title);
  expect(within(details).getByLabelText(`开始日期 ${task.title}`)).toHaveValue('2026-12-15');
  expect(within(details).getByLabelText(`结束日期 ${task.title}`)).toHaveValue('2026-12-16');
  changeSchedule(details, task.title, startDate, endDate);
  fireEvent.click(within(details).getByRole('button', { name: '保存排期' }));

  await waitFor(() => {
    expect(onSaveTaskSchedule).toHaveBeenCalledTimes(1);
    expect(onSaveTaskSchedule).toHaveBeenCalledWith(task.id, startDate, endDate);
  });
  await within(details).findByRole('status');
  rerender(<TaskDueCalendarView tasks={[{ ...task, startDate, endDate, dueDate: endDate }]} {...props} />);

  expect(details).toHaveTextContent(`任务排期：${startDate} 至 ${endDate}`);
  expect(details).toHaveTextContent(`截止日期：${endDate}`);
  expect(within(details).getByRole('status')).toHaveTextContent('任务排期已保存。');
  expect(within(details).queryByLabelText(`开始日期 ${task.title}`)).toBeNull();
  const calendar = screen.getByRole('grid', { name: '任务截止日历' });
  const event = within(calendar).getByRole('button', { name: new RegExp(`^打开任务：${task.title}`) });
  expect(event.closest('[role="gridcell"]')).toHaveAttribute('data-date', endDate);
  expect(onOpenTask).not.toHaveBeenCalled();
});

it.each([
  { period: '周视图', startDate: '2026-12-28', endDate: '2026-12-30', cellCount: 7 },
  { period: '月视图', startDate: '2027-01-11', endDate: '2027-01-14', cellCount: 35 },
])('follows a saved task outside the visible $period without changing the selected view', async ({ period, startDate, endDate, cellCount }) => {
  const task = makeTask({ id: 'outside-range', title: '移出当前视图任务', dueDate: '2026-12-16' });
  const onSaveTaskSchedule = vi.fn().mockResolvedValue(undefined);
  const props = { loading: false, error: '', canEditTaskSchedule: true, onSaveTaskSchedule, onOpenTask: vi.fn() };
  const { rerender } = render(<TaskDueCalendarView tasks={[task]} {...props} />);
  fireEvent.click(screen.getByRole('button', { name: period }));
  expect(screen.getByRole('grid', { name: '任务截止日历' }).querySelector(`[data-date="${endDate}"]`)).toBeNull();

  const details = openScheduleEditor(task.title);
  changeSchedule(details, task.title, startDate, endDate);
  fireEvent.click(within(details).getByRole('button', { name: '保存排期' }));
  await within(details).findByRole('status');
  rerender(<TaskDueCalendarView tasks={[{ ...task, startDate, endDate, dueDate: endDate }]} {...props} />);

  expect(screen.getByRole('button', { name: period })).toHaveAttribute('aria-pressed', 'true');
  const calendar = screen.getByRole('grid', { name: '任务截止日历' });
  expect(calendar.querySelectorAll('[role="gridcell"]')).toHaveLength(cellCount);
  expect(within(calendar).getByRole('button', { name: new RegExp(`^打开任务：${task.title}`) })
    .closest('[role="gridcell"]')).toHaveAttribute('data-date', endDate);
  expect(onSaveTaskSchedule).toHaveBeenCalledWith(task.id, startDate, endDate);
  expect(props.onOpenTask).not.toHaveBeenCalled();
});

it('clears only schedule dates and retains the task deadline and its calendar position', async () => {
  const task = makeTask({
    id: 'clear-schedule', title: '清空排期任务', dueDate: '2026-12-16', startDate: '2026-12-15', endDate: '2026-12-16',
  });
  const onSaveTaskSchedule = vi.fn().mockResolvedValue(undefined);
  const props = { loading: false, error: '', canEditTaskSchedule: true, onSaveTaskSchedule, onOpenTask: vi.fn() };
  const { rerender } = render(<TaskDueCalendarView tasks={[task]} {...props} />);

  const details = openScheduleEditor(task.title);
  changeSchedule(details, task.title, '', '');
  fireEvent.click(within(details).getByRole('button', { name: '保存排期' }));
  await within(details).findByRole('status');
  rerender(<TaskDueCalendarView tasks={[{ ...task, startDate: null, endDate: null }]} {...props} />);

  expect(onSaveTaskSchedule).toHaveBeenCalledTimes(1);
  expect(onSaveTaskSchedule).toHaveBeenCalledWith(task.id, null, null);
  expect(details).toHaveTextContent('任务排期：未安排');
  expect(details).toHaveTextContent('截止日期：2026-12-16');
  const calendar = screen.getByRole('grid', { name: '任务截止日历' });
  expect(within(calendar).getByRole('button', { name: new RegExp(`^打开任务：${task.title}`) })
    .closest('[role="gridcell"]')).toHaveAttribute('data-date', task.dueDate);
});

it('discards cancelled schedule drafts and restores persisted dates when editing again', () => {
  const task = makeTask({
    id: 'cancel', title: '取消改期任务', dueDate: '2026-12-16', startDate: '2026-12-15', endDate: '2026-12-16',
  });
  const onSaveTaskSchedule = vi.fn().mockResolvedValue(undefined);
  render(<TaskDueCalendarView tasks={[task]} loading={false} error="" canEditTaskSchedule
    onSaveTaskSchedule={onSaveTaskSchedule} onOpenTask={vi.fn()} />);

  const details = openScheduleEditor(task.title);
  changeSchedule(details, task.title, '2026-12-18', '2026-12-20');
  fireEvent.click(within(details).getByRole('button', { name: '取消' }));

  expect(onSaveTaskSchedule).not.toHaveBeenCalled();
  expect(details).toHaveTextContent('任务排期：2026-12-15 至 2026-12-16');
  expect(details).toHaveTextContent('截止日期：2026-12-16');
  expect(within(details).queryByLabelText(`开始日期 ${task.title}`)).toBeNull();
  fireEvent.click(within(details).getByRole('button', { name: '调整任务日期' }));
  expect(within(details).getByLabelText(`开始日期 ${task.title}`)).toHaveValue('2026-12-15');
  expect(within(details).getByLabelText(`结束日期 ${task.title}`)).toHaveValue('2026-12-16');
  fireEvent.click(within(details).getByRole('button', { name: '关闭任务详情' }));
  expect(screen.queryByRole('region', { name: '任务详情' })).toBeNull();
});

it.each([
  { startDate: '2026-12-17', endDate: '', message: '请同时填写开始日期和结束日期，或同时清空。' },
  { startDate: '', endDate: '2026-12-17', message: '请同时填写开始日期和结束日期，或同时清空。' },
  { startDate: '2026-12-18', endDate: '2026-12-17', message: '结束日期不能早于开始日期。' },
])('rejects invalid schedule $startDate to $endDate without saving or losing the draft', ({ startDate, endDate, message }) => {
  const task = makeTask({ id: 'invalid-schedule', title: '校验排期任务', dueDate: '2026-12-16' });
  const onSaveTaskSchedule = vi.fn().mockResolvedValue(undefined);
  render(<TaskDueCalendarView tasks={[task]} loading={false} error="" canEditTaskSchedule
    onSaveTaskSchedule={onSaveTaskSchedule} onOpenTask={vi.fn()} />);

  const details = openScheduleEditor(task.title);
  changeSchedule(details, task.title, startDate, endDate);
  fireEvent.click(within(details).getByRole('button', { name: '保存排期' }));

  expect(within(details).getByRole('alert')).toHaveTextContent(message);
  expect(within(details).getByLabelText(`开始日期 ${task.title}`)).toHaveValue(startDate);
  expect(within(details).getByLabelText(`结束日期 ${task.title}`)).toHaveValue(endDate);
  expect(onSaveTaskSchedule).not.toHaveBeenCalled();
});

it('keeps schedule drafts after a failed save and retries the same dates successfully', async () => {
  const task = makeTask({ id: 'retry', title: '保存失败重试任务', dueDate: '2026-12-16' });
  const onSaveTaskSchedule = vi.fn()
    .mockRejectedValueOnce(new Error('网络暂时不可用，请重试。'))
    .mockResolvedValueOnce(undefined);
  render(<TaskDueCalendarView tasks={[task]} loading={false} error="" canEditTaskSchedule
    onSaveTaskSchedule={onSaveTaskSchedule} onOpenTask={vi.fn()} />);

  const details = openScheduleEditor(task.title);
  changeSchedule(details, task.title, '2026-12-17', '2026-12-19');
  fireEvent.click(within(details).getByRole('button', { name: '保存排期' }));

  expect(await within(details).findByRole('alert')).toHaveTextContent('任务排期未保存：网络暂时不可用，请重试。');
  expect(within(details).getByLabelText(`开始日期 ${task.title}`)).toHaveValue('2026-12-17');
  expect(within(details).getByLabelText(`结束日期 ${task.title}`)).toHaveValue('2026-12-19');
  expect(details).toHaveTextContent('截止日期：2026-12-16');
  expect(details).toHaveTextContent('任务排期：未安排');
  expect(within(details).getByRole('button', { name: '保存排期' })).toBeEnabled();
  fireEvent.click(within(details).getByRole('button', { name: '保存排期' }));

  expect(await within(details).findByRole('status')).toHaveTextContent('任务排期已保存。');
  expect(onSaveTaskSchedule).toHaveBeenCalledTimes(2);
  expect(onSaveTaskSchedule).toHaveBeenNthCalledWith(1, task.id, '2026-12-17', '2026-12-19');
  expect(onSaveTaskSchedule).toHaveBeenNthCalledWith(2, task.id, '2026-12-17', '2026-12-19');
  expect(within(details).queryByRole('alert')).toBeNull();
});

it('prevents duplicate submissions and conflicting edits while a schedule save is pending', async () => {
  const task = makeTask({ id: 'pending', title: '正在保存任务', dueDate: '2026-12-16' });
  let resolveSave: () => void = () => undefined;
  const onSaveTaskSchedule = vi.fn(() => new Promise<void>((resolve) => { resolveSave = resolve; }));
  render(<TaskDueCalendarView tasks={[task]} loading={false} error="" canEditTaskSchedule
    onSaveTaskSchedule={onSaveTaskSchedule} onOpenTask={vi.fn()} />);

  const details = openScheduleEditor(task.title);
  changeSchedule(details, task.title, '2026-12-17', '2026-12-18');
  fireEvent.click(within(details).getByRole('button', { name: '保存排期' }));

  expect(within(details).getByRole('button', { name: '正在保存…' })).toBeDisabled();
  expect(within(details).getByRole('button', { name: '取消' })).toBeDisabled();
  expect(within(details).getByRole('button', { name: '关闭任务详情' })).toBeDisabled();
  expect(within(details).getByLabelText(`开始日期 ${task.title}`)).toBeDisabled();
  expect(within(details).getByLabelText(`结束日期 ${task.title}`)).toBeDisabled();
  fireEvent.click(within(details).getByRole('button', { name: '正在保存…' }));
  expect(onSaveTaskSchedule).toHaveBeenCalledTimes(1);

  resolveSave();
  expect(await within(details).findByRole('status')).toHaveTextContent('任务排期已保存。');
});

it('keeps task details and original navigation available to a read-only member but never exposes schedule editing', () => {
  const task = makeTask({ id: 'readonly', title: '只读任务', dueDate: '2026-12-16' });
  const onSaveTaskSchedule = vi.fn().mockResolvedValue(undefined);
  const onOpenTask = vi.fn();
  render(<TaskDueCalendarView tasks={[task]} loading={false} error="" canEditTaskSchedule={false}
    onSaveTaskSchedule={onSaveTaskSchedule} onOpenTask={onOpenTask} />);

  fireEvent.click(screen.getByRole('button', { name: /^打开任务：只读任务/ }));
  const details = screen.getByRole('region', { name: '任务详情' });
  expect(details).toHaveTextContent('当前账号仅有查看权限，无法调整任务日期。');
  expect(within(details).queryByRole('button', { name: '调整任务日期' })).toBeNull();
  expect(within(details).queryByLabelText(`开始日期 ${task.title}`)).toBeNull();
  fireEvent.click(within(details).getByRole('button', { name: '打开原任务' }));
  expect(onOpenTask).toHaveBeenCalledTimes(1);
  expect(onOpenTask).toHaveBeenCalledWith(task.id);
  expect(onSaveTaskSchedule).not.toHaveBeenCalled();
});
