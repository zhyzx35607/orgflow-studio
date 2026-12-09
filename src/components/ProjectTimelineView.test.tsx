import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { createDefaultSeedBundle } from '../data/seedData';
import { defaultGateway } from '../services/gateway';
import { ProjectTimelineView } from './ProjectTimelineView';

afterEach(() => {
  cleanup();
  localStorage.clear();
});

const addDays = (date: string, days: number) => {
  const value = new Date(`${date}T00:00:00`);
  value.setDate(value.getDate() + days);
  return `${value.getFullYear()}-${String(value.getMonth() + 1).padStart(2, '0')}-${String(value.getDate()).padStart(2, '0')}`;
};
const localToday = () => {
  const value = new Date();
  return `${value.getFullYear()}-${String(value.getMonth() + 1).padStart(2, '0')}-${String(value.getDate()).padStart(2, '0')}`;
};

it('schedules an existing unscheduled project task by dragging, saves exact dates, and renders it read-only without edit permission', async () => {
  defaultGateway.setMode('local');
  defaultGateway.resetLocalDemoData();
  const seed = createDefaultSeedBundle();
  const members = seed.members.filter((member) => member.workspaceId === 'ws_nebula');
  const currentActor = members.find((member) => member.id === 'mem_lin')!;
  const dueDate = addDays(localToday(), 5);
  const created = await defaultGateway.createProjectTasks('ws_nebula', 'meeting_platform_launch_sync', currentActor.id, [
    { title: '待排期任务', assigneeId: 'mem_zhou', dueDate, sourcePassage: '周牧野将在 2026-12-11 前确认上线清单。' },
    { title: '第二条任务', assigneeId: 'mem_lin', dueDate, sourcePassage: '周牧野将在 2026-12-11 前确认上线清单。' },
  ]);
  const editable = (canEdit: boolean) => <ProjectTimelineView
    workspaceId="ws_nebula"
    members={members}
    currentActor={currentActor}
    canEdit={canEdit}
    timeEntries={[]}
    onStartTimeEntry={vi.fn(async () => {})}
    onStopTimeEntry={vi.fn(async () => {})}
    onCreateTimeEntry={vi.fn(async () => {})}
    onUpdateTimeEntry={vi.fn(async () => {})}
    onDeleteTimeEntry={vi.fn(async () => {})}
    onRefreshTimeEntries={vi.fn(async () => {})}
    onOpenOriginalTask={vi.fn()}
  />;
  const view = render(editable(true));
  expect(await screen.findByLabelText('未排期任务')).toBeTruthy();
  // The demo dataset already contains one unscheduled task for this project.
  expect(screen.getAllByTestId('timeline-unscheduled-task')).toHaveLength(3);
  fireEvent.change(screen.getByLabelText('按负责人筛选'), { target: { value: 'mem_zhou' } });
  expect(screen.getAllByTestId('timeline-unscheduled-task')).toHaveLength(2);
  expect(screen.getByText('待排期任务')).toBeTruthy();
  fireEvent.change(screen.getByLabelText('按负责人筛选'), { target: { value: 'all' } });

  const today = localToday();
  const dataTransfer = {
    getData: (format: string) => format === 'text/plain' ? created[0].id : created[0].id,
  };
  fireEvent.drop(screen.getByLabelText(`${today} 排期放置区`), { dataTransfer });
  const taskBar = await screen.findByRole('button', { name: new RegExp(`待排期任务，周牧野，截止 ${dueDate}，排期 ${today}`) });
  fireEvent.click(taskBar);
  fireEvent.change(screen.getByLabelText('排期结束日期'), { target: { value: addDays(today, 2) } });
  fireEvent.click(screen.getByRole('button', { name: '保存日期' }));
  await screen.findByRole('status');
  await waitFor(async () => {
    const tasks = await defaultGateway.listProjectTasks('ws_nebula');
    expect(tasks.find((task) => task.id === created[0].id)).toMatchObject({ startDate: today, endDate: addDays(today, 2) });
  });

  view.rerender(editable(false));
  fireEvent.click(screen.getByRole('button', { name: new RegExp(`待排期任务，周牧野，截止 ${dueDate}`) }));
  expect(screen.queryByLabelText('排期开始日期')).toBeNull();
  expect(screen.getByText('当前账号仅有查看权限，无法调整任务日期。')).toBeTruthy();
  expect(screen.getByRole('region', { name: '任务详情' }).textContent).toContain(`排期日期：${today} 至 ${addDays(today, 2)}`);
});

it('updates a task deadline from the calendar detail and opens its original task', async () => {
  defaultGateway.setMode('local');
  defaultGateway.resetLocalDemoData();
  const seed = createDefaultSeedBundle();
  const members = seed.members.filter((member) => member.workspaceId === 'ws_nebula');
  const currentActor = members.find((member) => member.id === 'mem_lin')!;
  const taskTitle = '日历截止日期测试任务';
  const [task] = await defaultGateway.createProjectTasks('ws_nebula', 'meeting_platform_launch_sync', currentActor.id, [
    { title: taskTitle, assigneeId: currentActor.id, dueDate: addDays(localToday(), 7), sourcePassage: '周牧野将在 2026-12-11 前确认上线清单。' },
  ]);
  const onOpenOriginalTask = vi.fn();
  render(<ProjectTimelineView
    workspaceId="ws_nebula"
    members={members}
    currentActor={currentActor}
    canEdit
    timeEntries={[]}
    onStartTimeEntry={vi.fn(async () => {})}
    onStopTimeEntry={vi.fn(async () => {})}
    onCreateTimeEntry={vi.fn(async () => {})}
    onUpdateTimeEntry={vi.fn(async () => {})}
    onDeleteTimeEntry={vi.fn(async () => {})}
    onRefreshTimeEntries={vi.fn(async () => {})}
    onOpenOriginalTask={onOpenOriginalTask}
  />);

  fireEvent.click(await screen.findByRole('button', { name: new RegExp(taskTitle) }));
  const dueDate = addDays(localToday(), 2);
  fireEvent.change(screen.getByLabelText('任务截止日期'), { target: { value: dueDate } });
  fireEvent.click(screen.getByRole('button', { name: '保存日期' }));
  await screen.findByRole('status');
  const taskBar = await screen.findByRole('button', { name: new RegExp(`${taskTitle}，林知夏，截止 ${dueDate}`) });
  expect(taskBar.className).toContain('due-soon');
  await waitFor(async () => {
    expect((await defaultGateway.listProjectTasks('ws_nebula')).find(({ id }) => id === task.id)?.dueDate).toBe(dueDate);
  });

  fireEvent.click(screen.getByRole('button', { name: '打开原任务' }));
  expect(onOpenOriginalTask).toHaveBeenCalledWith(task.id);
});
