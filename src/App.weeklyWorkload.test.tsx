import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { App } from './App';
import { getWeekRange } from './components/weeklyWorkload';
import { defaultGateway } from './services/gateway';

afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

const localToday = () => {
  const date = new Date();
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(date.getDate()).padStart(2, '0')}`;
};

const addDays = (value: string, count: number) => {
  const date = new Date(`${value}T00:00:00`);
  date.setDate(date.getDate() + count);
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(date.getDate()).padStart(2, '0')}`;
};

const prepareLocalApp = () => {
  vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new Error('离线测试')));
  HTMLElement.prototype.scrollIntoView = vi.fn();
  defaultGateway.setMode('local');
  return defaultGateway.resetLocalDemoData();
};

it('preserves member selection across assignment filters and shares the all-members selection between workload views', async () => {
  const seed = prepareLocalApp();
  const [task] = await defaultGateway.listProjectTasks('ws_nebula');
  const unassignedTask = {
    ...task,
    id: 'unassigned_future',
    title: '未来待分配任务',
    assigneeId: '',
    assigneeName: '',
    dueDate: addDays(localToday(), 35),
  };
  vi.spyOn(defaultGateway, 'listProjectTasks').mockResolvedValue([
    { ...task, dueDate: localToday() },
    unassignedTask,
    { ...unassignedTask, id: 'unassigned_other_project', meetingId: 'other_project', meetingTitle: '其他项目', title: '其他项目待分配任务' },
    { ...unassignedTask, id: 'unassigned_completed', title: '已完成待分配任务', status: 'completed' },
  ]);

  render(<App />);
  fireEvent.click(await screen.findByRole('button', { name: '成员周负载' }));
  const weekly = await screen.findByRole('region', { name: '成员周负载' });
  await within(weekly).findAllByTestId('weekly-workload-member');
  fireEvent.change(within(weekly).getByLabelText('按项目筛选'), { target: { value: task.meetingId } });
  fireEvent.change(within(weekly).getByLabelText('按成员筛选'), { target: { value: task.assigneeId } });
  expect(within(weekly).getAllByTestId('weekly-workload-member')).toHaveLength(1);
  expect(within(weekly).getByRole('heading', { name: task.assigneeName })).toBeTruthy();

  fireEvent.change(within(weekly).getByLabelText('按分配状态筛选'), { target: { value: 'unassigned' } });
  const memberFilter = within(weekly).getByLabelText('按成员筛选') as HTMLSelectElement;
  expect(memberFilter.disabled).toBe(true);
  expect(memberFilter.value).toBe(task.assigneeId);
  expect(memberFilter.getAttribute('aria-describedby')).toBe('weekly-workload-member-filter-help');
  expect(within(weekly).queryAllByTestId('weekly-workload-member')).toHaveLength(0);
  const unassigned = within(weekly).getByRole('region', { name: '未分配任务' });
  expect(within(unassigned).getAllByRole('button')).toHaveLength(1);
  expect(within(unassigned).getByRole('button', { name: /未来待分配任务/ })).toBeTruthy();
  expect(within(unassigned).getByText('所选项目中的未完成未分配任务：1 项')).toBeTruthy();

  fireEvent.change(within(weekly).getByLabelText('按分配状态筛选'), { target: { value: 'assigned' } });
  expect(memberFilter.disabled).toBe(false);
  expect(memberFilter.value).toBe(task.assigneeId);
  expect(within(weekly).getAllByTestId('weekly-workload-member')).toHaveLength(1);
  expect(within(weekly).getByRole('button', { name: /打开任务详情：确认上线清单/ })).toBeTruthy();
  expect(within(weekly).queryByRole('region', { name: '未分配任务' })).toBeNull();

  fireEvent.change(within(weekly).getByLabelText('按分配状态筛选'), { target: { value: 'unassigned' } });
  fireEvent.click(screen.getByRole('button', { name: '成员任务负载' }));
  const assignee = await screen.findByRole('region', { name: '成员任务负载' });
  expect(within(assignee).getByLabelText('按成员筛选')).toHaveProperty('value', task.assigneeId);
  fireEvent.change(within(assignee).getByLabelText('按成员筛选'), { target: { value: 'all' } });
  fireEvent.click(screen.getByRole('button', { name: '成员周负载' }));

  const restoredWeekly = await screen.findByRole('region', { name: '成员周负载' });
  expect(within(restoredWeekly).getByLabelText('按成员筛选')).toHaveProperty('value', 'all');
  expect(within(restoredWeekly).getByLabelText('按分配状态筛选')).toHaveProperty('value', 'unassigned');
  expect(within(restoredWeekly).getByLabelText('按项目筛选')).toHaveProperty('value', task.meetingId);
  fireEvent.change(within(restoredWeekly).getByLabelText('按分配状态筛选'), { target: { value: 'all' } });
  await waitFor(() => {
    expect(within(restoredWeekly).getAllByTestId('weekly-workload-member'))
      .toHaveLength(seed.members.filter(({ workspaceId }) => workspaceId === 'ws_nebula').length);
  });
  expect(within(restoredWeekly).queryByText('未找到所选成员。')).toBeNull();
  expect(within(restoredWeekly).getByRole('region', { name: '未分配任务' })).toBeTruthy();
}, 60000);

it('opens the original task from a weekly summary and reloads edits while retaining the selected week and filters', async () => {
  prepareLocalApp();
  const [task] = await defaultGateway.listProjectTasks('ws_nebula');
  const nextWeekStart = addDays(getWeekRange(localToday()).startDate, 7);
  await defaultGateway.updateProjectTask('ws_nebula', task.id, 'mem_lin', { dueDate: nextWeekStart });

  render(<App />);
  fireEvent.click(await screen.findByRole('button', { name: '成员周负载' }));
  const weekly = await screen.findByRole('region', { name: '成员周负载' });
  await within(weekly).findAllByTestId('weekly-workload-member');
  fireEvent.click(within(weekly).getByRole('button', { name: '下一周' }));
  fireEvent.change(within(weekly).getByLabelText('按项目筛选'), { target: { value: task.meetingId } });
  fireEvent.change(within(weekly).getByLabelText('按分配状态筛选'), { target: { value: 'assigned' } });
  fireEvent.change(within(weekly).getByLabelText('按成员筛选'), { target: { value: task.assigneeId } });
  const weekLabel = within(weekly).getByRole('navigation', { name: '选择周次' }).textContent;
  expect(within(weekly).getByLabelText(`${task.assigneeName}的任务统计`).textContent).toContain('本周 1 项待办');
  fireEvent.click(within(weekly).getByRole('button', { name: /打开任务详情：确认上线清单/ }));

  const taskRow = await waitFor(() => {
    const row = document.getElementById(`project-task-${task.id}`);
    expect(row).toBeTruthy();
    return row as HTMLElement;
  });
  fireEvent.click(within(taskRow).getByRole('button', { name: '编辑任务' }));
  const updatedDueDate = addDays(nextWeekStart, 3);
  fireEvent.change(within(taskRow).getByLabelText('任务负责人'), { target: { value: 'mem_xu' } });
  fireEvent.change(within(taskRow).getByLabelText(`任务截止日期 ${task.title}`), { target: { value: updatedDueDate } });
  fireEvent.click(within(taskRow).getByRole('button', { name: '保存任务' }));
  await screen.findByText('任务已保存。');
  expect((await defaultGateway.listProjectTasks('ws_nebula')).find(({ id }) => id === task.id))
    .toMatchObject({ assigneeId: 'mem_xu', dueDate: updatedDueDate });
  fireEvent.click(screen.getByRole('button', { name: '返回成员周负载查看最新统计' }));

  const restoredWeekly = await screen.findByRole('region', { name: '成员周负载' });
  expect(within(restoredWeekly).getByRole('navigation', { name: '选择周次' }).textContent).toBe(weekLabel);
  expect(within(restoredWeekly).getByLabelText('按项目筛选')).toHaveProperty('value', task.meetingId);
  expect(within(restoredWeekly).getByLabelText('按分配状态筛选')).toHaveProperty('value', 'assigned');
  expect(within(restoredWeekly).getByLabelText('按成员筛选')).toHaveProperty('value', task.assigneeId);
  await waitFor(() => {
    expect(within(restoredWeekly).getByLabelText(`${task.assigneeName}的任务统计`).textContent).toContain('全部 0 项待办');
  });
  fireEvent.change(within(restoredWeekly).getByLabelText('按成员筛选'), { target: { value: 'mem_xu' } });
  expect(within(restoredWeekly).getByLabelText('许星河的任务统计').textContent).toContain('本周 1 项待办');
  expect(within(restoredWeekly).getByLabelText('许星河的任务统计').textContent).toContain('本周截止 1 项');
  const [, month, day] = updatedDueDate.split('-');
  expect(within(restoredWeekly).getByRole('button', {
    name: `打开任务详情：${task.title}，项目：${task.meetingTitle}，截止 · ${Number(month)}月${Number(day)}日`,
  })).toBeTruthy();
}, 60000);
