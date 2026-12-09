import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { App } from './App';
import { defaultGateway } from './services/gateway';

afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.unstubAllGlobals();
});

const localToday = () => {
  const value = new Date();
  return `${value.getFullYear()}-${String(value.getMonth() + 1).padStart(2, '0')}-${String(value.getDate()).padStart(2, '0')}`;
};

const addDays = (value: string, count: number) => {
  const date = new Date(`${value}T00:00:00`);
  date.setDate(date.getDate() + count);
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(date.getDate()).padStart(2, '0')}`;
};

it('wires task scheduling through timeline navigation and respects the read-only member role', async () => {
  vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new Error('离线测试')));
  HTMLElement.prototype.scrollIntoView = vi.fn();
  defaultGateway.setMode('local');
  defaultGateway.resetLocalDemoData();

  const { container } = render(<App />);
  fireEvent.click(await screen.findByRole('button', { name: '项目日历' }));
  await screen.findByRole('region', { name: '项目日历' });

  const unscheduledPanel = screen.getByRole('region', { name: '未排期任务' });
  const unscheduled = await within(unscheduledPanel).findByRole('button', { name: /确认上线清单/ });
  fireEvent.click(unscheduled);
  const timePanel = await screen.findByRole('region', { name: /工时记录/ });
  fireEvent.click(within(timePanel).getByRole('button', { name: /开始计时/ }));
  await within(timePanel).findByRole('button', { name: '停止并保存' });

  fireEvent.click(screen.getByRole('button', { name: /Form Studio 设计器/ }));
  fireEvent.click(screen.getByRole('button', { name: /项目日历/ }));
  await screen.findByRole('region', { name: '项目日历' });
  fireEvent.click(await within(screen.getByRole('region', { name: '未排期任务' }))
    .findByRole('button', { name: /确认上线清单/ }));
  const restoredTimePanel = await screen.findByRole('region', { name: /工时记录/ });
  await within(restoredTimePanel).findByRole('button', { name: '停止并保存' });
  fireEvent.change(within(restoredTimePanel).getByLabelText('停止计时工作说明'), {
    target: { value: '验证项目页计时恢复' },
  });
  fireEvent.click(within(restoredTimePanel).getByRole('button', { name: '停止并保存' }));
  await within(restoredTimePanel).findByText('计时已停止并保存。');

  fireEvent.click(screen.getByRole('button', { name: /打开原任务/ }));

  const task = await defaultGateway.listProjectTasks('ws_nebula').then((tasks) => tasks[0]);
  const taskRow = await waitFor(() => {
    const row = document.getElementById(`project-task-${task.id}`);
    expect(row).toBeTruthy();
    return row as HTMLElement;
  });
  expect(within(taskRow).getByRole('button', { name: '调整任务日期' })).toBeTruthy();
  fireEvent.click(within(taskRow).getByRole('button', { name: '调整任务日期' }));

  const startDate = addDays(localToday(), 1);
  const endDate = addDays(localToday(), 3);
  fireEvent.change(within(taskRow).getByLabelText(`开始日期 ${task.title}`), { target: { value: startDate } });
  fireEvent.change(within(taskRow).getByLabelText(`结束日期 ${task.title}`), { target: { value: endDate } });
  fireEvent.click(within(taskRow).getByRole('button', { name: '保存排期' }));

  await screen.findByText('任务排期已保存。');
  await waitFor(async () => {
    expect((await defaultGateway.listProjectTasks('ws_nebula')).find(({ id }) => id === task.id))
      .toMatchObject({ startDate, endDate });
    expect(taskRow.textContent).toContain(`任务排期：${startDate} 至 ${endDate}`);
  });

  fireEvent.change(screen.getByLabelText('当前成员'), { target: { value: 'mem_xu' } });
  const readonlyRow = await waitFor(() => {
    const row = document.getElementById(`project-task-${task.id}`) as HTMLElement;
    expect(within(row).getByRole('button', { name: '查看排期' })).toBeTruthy();
    return row;
  });
  fireEvent.click(within(readonlyRow).getByRole('button', { name: '查看排期' }));
  expect((within(readonlyRow).getByLabelText(`开始日期 ${task.title}`) as HTMLInputElement).disabled).toBe(true);
  expect(within(readonlyRow).queryByRole('button', { name: '保存排期' })).toBeNull();
  expect(within(readonlyRow).getByText('当前账号仅有查看权限，无法调整任务日期。')).toBeTruthy();

  fireEvent.click(screen.getByRole('button', { name: '项目日历' }));
  await screen.findByText('当前账号仅有查看权限，无法调整任务日期。');
  const scheduledBar = await screen.findByRole('button', {
    name: new RegExp(`${task.title}，.*${startDate} 至 ${endDate}`),
  });
  expect((scheduledBar as HTMLButtonElement).draggable).toBe(false);
  fireEvent.click(scheduledBar);
  expect(screen.getByRole('region', { name: '任务详情' }).textContent).toContain(`排期日期：${startDate} 至 ${endDate}`);
  expect(screen.queryByLabelText('排期开始日期')).toBeNull();

  const taskDetails = screen.getByRole('region', { name: '任务详情' });
  fireEvent.click(within(taskDetails).getByRole('button', { name: /打开原任务/ }));
  await screen.findByRole('button', { name: '查看排期' });
  expect(container.querySelector(`#project-task-${task.id}`)).toBeTruthy();
}, 60000);
