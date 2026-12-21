import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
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
  const daysUntilSunday = (7 - new Date(`${localToday()}T00:00:00`).getDay()) % 7;
  const dueDate = addDays(localToday(), Math.min(5, daysUntilSunday));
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
  await waitFor(() => expect(screen.getAllByTestId('timeline-unscheduled-task')).toHaveLength(3));
  fireEvent.change(screen.getByLabelText('按负责人筛选'), { target: { value: 'mem_zhou' } });
  expect(screen.getAllByTestId('timeline-unscheduled-task')).toHaveLength(2);
  expect(within(screen.getByLabelText('未排期任务')).getByText('待排期任务')).toBeTruthy();
  fireEvent.change(screen.getByLabelText('按负责人筛选'), { target: { value: 'all' } });

  const today = localToday();
  const dataTransfer = {
    getData: (format: string) => ['application/x-orgflow-task', 'text/plain'].includes(format) ? created[0].id : '',
  };
  const calendarTask = within(screen.getByLabelText('任务日历')).getByRole('button', { name: '待排期任务' });
  const calendarTaskRow = calendarTask.closest<HTMLElement>('.timeline-task-row');
  expect(calendarTaskRow).toBeTruthy();
  fireEvent.drop(within(calendarTaskRow!).getByLabelText(`${today} 排期放置区`), { dataTransfer });
  const taskBar = await screen.findByRole('button', { name: new RegExp(`待排期任务，周牧野，截止 ${dueDate}，排期 ${today}`) });
  expect(screen.getByLabelText('任务截止日期')).toHaveProperty('value', dueDate);
  expect(screen.getByLabelText('详情前置任务')).toBeTruthy();
  fireEvent.click(taskBar);
  fireEvent.change(screen.getByLabelText('排期结束日期'), { target: { value: addDays(today, 2) } });
  fireEvent.click(screen.getByRole('button', { name: '保存任务' }));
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
}, 30000);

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
  fireEvent.click(screen.getByRole('button', { name: '保存任务' }));
  await screen.findByRole('status');
  const taskBar = await screen.findByRole('button', { name: new RegExp(`${taskTitle}，林知夏，截止 ${dueDate}`) });
  expect(taskBar.className).toContain('due-soon');
  await waitFor(async () => {
    expect((await defaultGateway.listProjectTasks('ws_nebula')).find(({ id }) => id === task.id)?.dueDate).toBe(dueDate);
  });

  fireEvent.click(screen.getByRole('button', { name: '打开原任务' }));
  expect(onOpenOriginalTask).toHaveBeenCalledWith(task.id);
}, 30000);

it('keeps the current week when scheduling a task with a distant unchanged deadline', async () => {
  defaultGateway.setMode('local');
  defaultGateway.resetLocalDemoData();
  const members = createDefaultSeedBundle().members.filter((member) => member.workspaceId === 'ws_nebula');
  const currentActor = members.find((member) => member.id === 'mem_lin')!;
  const today = localToday();
  const dueDate = addDays(today, 20);
  const [task] = await defaultGateway.createProjectTasks('ws_nebula', 'meeting_platform_launch_sync', currentActor.id, [
    { title: '远期截止排期任务', assigneeId: currentActor.id, dueDate, sourcePassage: '周牧野将在 2026-12-11 前确认上线清单。' },
  ]);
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
    onOpenOriginalTask={vi.fn()}
  />);

  const unscheduledTask = (await screen.findAllByTestId('timeline-unscheduled-task'))
    .find((button) => button.textContent?.includes(task.title));
  expect(unscheduledTask).toBeTruthy();
  fireEvent.click(unscheduledTask!);
  fireEvent.change(screen.getByLabelText('排期开始日期'), { target: { value: today } });
  fireEvent.change(screen.getByLabelText('排期结束日期'), { target: { value: addDays(today, 1) } });
  fireEvent.click(screen.getByRole('button', { name: '保存任务' }));

  const taskBar = await screen.findByRole('button', {
    name: new RegExp(`${task.title}，林知夏，截止 ${dueDate}，排期 ${today} 至 ${addDays(today, 1)}`),
  });
  expect(taskBar).toBeTruthy();
}, 30000);

it('moves the calendar when a task deadline changes beyond the current view', async () => {
  defaultGateway.setMode('local');
  defaultGateway.resetLocalDemoData();
  const members = createDefaultSeedBundle().members.filter((member) => member.workspaceId === 'ws_nebula');
  const currentActor = members.find((member) => member.id === 'mem_lin')!;
  const today = localToday();
  const taskTitle = '跨视图截止日期任务';
  const [task] = await defaultGateway.createProjectTasks('ws_nebula', 'meeting_platform_launch_sync', currentActor.id, [
    { title: taskTitle, assigneeId: currentActor.id, dueDate: today, sourcePassage: '周牧野将在 2026-12-11 前确认上线清单。' },
  ]);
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
    onOpenOriginalTask={vi.fn()}
  />);

  fireEvent.click(await screen.findByRole('button', {
    name: `${taskTitle}，林知夏，截止 ${today}，进行中`,
  }));
  const dueDate = addDays(today, 20);
  fireEvent.change(screen.getByLabelText('任务截止日期'), { target: { value: dueDate } });
  fireEvent.click(screen.getByRole('button', { name: '保存任务' }));

  expect(await screen.findByRole('button', {
    name: `${taskTitle}，林知夏，截止 ${dueDate}，进行中`,
  })).toBeTruthy();
  expect((await defaultGateway.listProjectTasks('ws_nebula')).find(({ id }) => id === task.id)?.dueDate).toBe(dueDate);
}, 30000);

it('edits predecessor links from task details and reflects readiness after saving', async () => {
  defaultGateway.setMode('local');
  defaultGateway.resetLocalDemoData();
  const seed = createDefaultSeedBundle();
  const members = seed.members.filter((member) => member.workspaceId === 'ws_nebula');
  const currentActor = members.find((member) => member.id === 'mem_lin')!;
  const [predecessor, task] = await defaultGateway.createProjectTasks('ws_nebula', 'meeting_platform_launch_sync', currentActor.id, [
    { title: '详情前置任务', assigneeId: currentActor.id, dueDate: addDays(localToday(), 1), sourcePassage: '周牧野将在 2026-12-11 前确认上线清单。' },
    { title: '详情依赖任务', assigneeId: currentActor.id, dueDate: addDays(localToday(), 1), sourcePassage: '周牧野将在 2026-12-11 前确认上线清单。' },
  ]);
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
    onOpenOriginalTask={vi.fn()}
  />);

  const unscheduledTask = (await screen.findAllByTestId('timeline-unscheduled-task'))
    .find((button) => button.textContent?.includes(task.title));
  expect(unscheduledTask).toBeTruthy();
  fireEvent.click(unscheduledTask!);
  const predecessorSelect = screen.getByLabelText('详情前置任务');
  fireEvent.change(predecessorSelect, { target: { value: [predecessor.id] } });
  expect(screen.getByText('前置任务 · 未完成 1 项：')).toBeTruthy();
  fireEvent.click(screen.getByRole('button', { name: '保存任务' }));

  await screen.findByText('开始条件：等待前置任务');
  expect((await defaultGateway.listProjectTasks('ws_nebula')).find(({ id }) => id === task.id)?.dependsOnTaskIds)
    .toEqual([predecessor.id]);
  await defaultGateway.updateProjectTask('ws_nebula', predecessor.id, currentActor.id, { status: 'completed' });
  fireEvent.click(screen.getByRole('button', { name: '刷新' }));
  await screen.findByText('开始条件：可开始');
  expect(await screen.findByText('前置任务 · 未完成 0 项：')).toBeTruthy();
}, 30000);

it('marks blocked tasks in the schedule and opens predecessors, then clears the block when they complete', async () => {
  defaultGateway.setMode('local');
  defaultGateway.resetLocalDemoData();
  const seed = createDefaultSeedBundle();
  const members = seed.members.filter((member) => member.workspaceId === 'ws_nebula');
  const currentActor = members.find((member) => member.id === 'mem_lin')!;
  const [predecessor, task] = await defaultGateway.createProjectTasks('ws_nebula', 'meeting_platform_launch_sync', currentActor.id, [
    { title: '日历前置任务', assigneeId: currentActor.id, dueDate: localToday(), sourcePassage: '周牧野将在 2026-12-11 前确认上线清单。' },
    { title: '日历阻塞任务', assigneeId: currentActor.id, dueDate: localToday(), sourcePassage: '周牧野将在 2026-12-11 前确认上线清单。' },
  ]);
  await defaultGateway.updateProjectTask('ws_nebula', task.id, currentActor.id, { dependsOnTaskIds: [predecessor.id] });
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
    onOpenOriginalTask={vi.fn()}
  />);

  const blockedTaskBar = await screen.findByRole('button', { name: /日历阻塞任务，林知夏，截止 .*阻塞中，等待前置任务完成/ });
  expect(blockedTaskBar.className).toContain('blocked');
  const blockedTaskRow = blockedTaskBar.closest('.timeline-task-row') as HTMLElement;
  expect(within(blockedTaskRow).getByText('阻塞中')).toBeTruthy();
  fireEvent.click(within(blockedTaskRow).getByRole('button', { name: '前置：日历前置任务' }));
  expect(await screen.findByRole('heading', { name: '日历前置任务' })).toBeTruthy();

  fireEvent.click(blockedTaskBar);
  const dependencyLink = await screen.findByRole('button', { name: '日历前置任务 · 未完成' });
  expect(dependencyLink).toBeTruthy();
  expect(screen.getByText('开始条件：等待前置任务')).toBeTruthy();

  await defaultGateway.updateProjectTask('ws_nebula', predecessor.id, currentActor.id, { status: 'completed' });
  fireEvent.click(screen.getByRole('button', { name: '刷新' }));
  expect(await screen.findByText('开始条件：可开始')).toBeTruthy();
  expect(await screen.findByRole('button', { name: '日历前置任务 · 已完成' })).toBeTruthy();
  await waitFor(() => {
    expect(blockedTaskBar.className).not.toContain('blocked');
    expect(blockedTaskBar.getAttribute('aria-label')).not.toContain('阻塞中');
  });
}, 30000);

it('explains a dependency cycle as soon as the selection would create one', async () => {
  defaultGateway.setMode('local');
  defaultGateway.resetLocalDemoData();
  const members = createDefaultSeedBundle().members.filter((member) => member.workspaceId === 'ws_nebula');
  const currentActor = members.find((member) => member.id === 'mem_lin')!;
  const [firstTask, secondTask] = await defaultGateway.createProjectTasks('ws_nebula', 'meeting_platform_launch_sync', currentActor.id, [
    { title: '循环前置任务', assigneeId: currentActor.id, dueDate: addDays(localToday(), 1), sourcePassage: '周牧野将在 2026-12-11 前确认上线清单。' },
    { title: '循环目标任务', assigneeId: currentActor.id, dueDate: addDays(localToday(), 1), sourcePassage: '周牧野将在 2026-12-11 前确认上线清单。' },
  ]);
  await defaultGateway.updateProjectTask('ws_nebula', firstTask.id, currentActor.id, { dependsOnTaskIds: [secondTask.id] });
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
    onOpenOriginalTask={vi.fn()}
  />);

  const unscheduledPanel = screen.getByRole('region', { name: '未排期任务' });
  const targetTask = await within(unscheduledPanel).findByRole('group', { name: '未排期任务：循环目标任务' });
  expect(targetTask.textContent).toContain('林知夏 · 进行中');
  const targetButton = within(targetTask).getByRole('button', { name: '循环目标任务' });
  fireEvent.click(targetButton);
  fireEvent.change(screen.getByLabelText('详情前置任务'), { target: { value: [firstTask.id] } });
  expect(screen.getByRole('alert').textContent).toContain('这些前置任务会形成循环');
  expect(screen.getByRole('button', { name: '保存任务' })).toHaveProperty('disabled', true);
}, 30000);
