import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import '@testing-library/jest-dom/vitest';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { App } from './App';
import { defaultGateway } from './services/gateway';

beforeEach(() => {
  vi.useFakeTimers({ toFake: ['Date'] });
  vi.setSystemTime(new Date(2026, 11, 16, 12));
  vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new Error('离线测试')));
  HTMLElement.prototype.scrollIntoView = vi.fn();
  defaultGateway.setMode('local');
  defaultGateway.resetLocalDemoData();
});

afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  vi.useRealTimers();
});

const prepareTask = async () => {
  const [task] = await defaultGateway.listProjectTasks('ws_nebula');
  return defaultGateway.updateProjectTask('ws_nebula', task.id, 'mem_lin', {
    dueDate: '2026-12-16', startDate: '2026-12-15', endDate: '2026-12-16',
  });
};

const openCalendarTask = async (title: string) => {
  fireEvent.click(await screen.findByRole('button', { name: '任务日历' }));
  fireEvent.click(await screen.findByRole('button', { name: new RegExp(`^打开任务：${title}`) }));
  return screen.getByRole('region', { name: '任务详情' });
};

it.each([
  { description: 'single-day', startDate: '2026-12-18', endDate: '2026-12-18' },
  { description: 'multi-day outside the current month', startDate: '2027-01-11', endDate: '2027-01-14' },
])('atomically saves a $description calendar schedule and deadline through the App gateway', async ({ startDate, endDate }) => {
  const task = await prepareTask();
  const updateProjectTask = vi.spyOn(defaultGateway, 'updateProjectTask');
  render(<App />);
  const details = await openCalendarTask(task.title);
  expect(document.getElementById(`project-task-${task.id}`)).toBeNull();
  fireEvent.click(within(details).getByRole('button', { name: '调整任务日期' }));
  fireEvent.change(within(details).getByLabelText(`开始日期 ${task.title}`), { target: { value: startDate } });
  fireEvent.change(within(details).getByLabelText(`结束日期 ${task.title}`), { target: { value: endDate } });
  fireEvent.click(within(details).getByRole('button', { name: '保存排期' }));

  expect(await within(details).findByRole('status')).toHaveTextContent('任务排期已保存。');
  expect(updateProjectTask).toHaveBeenCalledTimes(1);
  expect(updateProjectTask).toHaveBeenCalledWith('ws_nebula', task.id, 'mem_lin', { startDate, endDate, dueDate: endDate });
  expect((await defaultGateway.listProjectTasks('ws_nebula')).find(({ id }) => id === task.id))
    .toMatchObject({ startDate, endDate, dueDate: endDate });
  expect(details).toHaveTextContent(`任务排期：${startDate} 至 ${endDate}`);
  expect(details).toHaveTextContent(`截止日期：${endDate}`);
  const calendar = screen.getByRole('grid', { name: '任务截止日历' });
  expect(within(calendar).getByRole('button', { name: new RegExp(`^打开任务：${task.title}`) })
    .closest('[role="gridcell"]')).toHaveAttribute('data-date', endDate);
  expect(document.getElementById(`project-task-${task.id}`)).toBeNull();

  fireEvent.click(within(details).getByRole('button', { name: '打开原任务' }));
  const originalTask = await waitFor(() => {
    const row = document.getElementById(`project-task-${task.id}`);
    expect(row).toBeTruthy();
    return row as HTMLElement;
  });
  expect(originalTask).toHaveTextContent(`任务排期：${startDate} 至 ${endDate}`);
  expect(originalTask).toHaveTextContent(endDate);
}, 60000);

it('clears a calendar schedule without overwriting the persisted deadline', async () => {
  const task = await prepareTask();
  const updateProjectTask = vi.spyOn(defaultGateway, 'updateProjectTask');
  render(<App />);
  const details = await openCalendarTask(task.title);
  fireEvent.click(within(details).getByRole('button', { name: '调整任务日期' }));
  fireEvent.change(within(details).getByLabelText(`开始日期 ${task.title}`), { target: { value: '' } });
  fireEvent.change(within(details).getByLabelText(`结束日期 ${task.title}`), { target: { value: '' } });
  fireEvent.click(within(details).getByRole('button', { name: '保存排期' }));

  expect(await within(details).findByRole('status')).toHaveTextContent('任务排期已保存。');
  expect(updateProjectTask).toHaveBeenCalledTimes(1);
  expect(updateProjectTask).toHaveBeenCalledWith('ws_nebula', task.id, 'mem_lin', { startDate: null, endDate: null });
  expect((await defaultGateway.listProjectTasks('ws_nebula')).find(({ id }) => id === task.id))
    .toMatchObject({ startDate: null, endDate: null, dueDate: task.dueDate });
  expect(details).toHaveTextContent('任务排期：未安排');
  expect(details).toHaveTextContent(`截止日期：${task.dueDate}`);
  const calendar = screen.getByRole('grid', { name: '任务截止日历' });
  expect(within(calendar).getByRole('button', { name: new RegExp(`^打开任务：${task.title}`) })
    .closest('[role="gridcell"]')).toHaveAttribute('data-date', task.dueDate);
}, 60000);

it('removes calendar editing after switching to a read-only actor while retaining task details and navigation', async () => {
  const task = await prepareTask();
  const updateProjectTask = vi.spyOn(defaultGateway, 'updateProjectTask');
  render(<App />);
  const details = await openCalendarTask(task.title);
  expect(within(details).getByRole('button', { name: '调整任务日期' })).toBeEnabled();
  fireEvent.change(screen.getByLabelText('当前成员'), { target: { value: 'mem_xu' } });
  await waitFor(() => expect(screen.queryByRole('region', { name: '任务详情' })).toBeNull());
  fireEvent.click(await screen.findByRole('button', { name: new RegExp(`^打开任务：${task.title}`) }));

  const readonlyDetails = screen.getByRole('region', { name: '任务详情' });
  expect(readonlyDetails).toHaveTextContent('当前账号仅有查看权限，无法调整任务日期。');
  expect(within(readonlyDetails).queryByRole('button', { name: '调整任务日期' })).toBeNull();
  expect(within(readonlyDetails).queryByLabelText(`开始日期 ${task.title}`)).toBeNull();
  fireEvent.click(within(readonlyDetails).getByRole('button', { name: '打开原任务' }));
  await waitFor(() => expect(document.getElementById(`project-task-${task.id}`)).toBeTruthy());
  expect(updateProjectTask).not.toHaveBeenCalled();
}, 60000);
