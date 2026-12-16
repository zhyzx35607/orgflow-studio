import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import '@testing-library/jest-dom/vitest';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { ProjectTask } from '../types/domain';
import { TaskDueCalendarView } from './TaskDueCalendarView';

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
  vi.useFakeTimers();
  vi.setSystemTime(new Date(2026, 11, 16, 12));
});

afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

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
