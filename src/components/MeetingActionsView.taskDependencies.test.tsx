import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { createDefaultSeedBundle } from '../data/seedData';
import { defaultGateway } from '../services/gateway';
import { MeetingActionsView } from './MeetingActionsView';

afterEach(() => {
  cleanup();
  localStorage.clear();
});

it('saves an edited prerequisite and updates its task row readiness immediately', async () => {
  HTMLElement.prototype.scrollIntoView = vi.fn();
  defaultGateway.setMode('local');
  defaultGateway.resetLocalDemoData();
  const members = createDefaultSeedBundle().members.filter((member) => member.workspaceId === 'ws_nebula');
  const currentActor = members.find((member) => member.id === 'mem_lin')!;
  const sourcePassage = '检查第一阶段完成情况。';
  const project = await defaultGateway.createMeeting('ws_nebula', {
    title: '任务依赖集成测试项目',
    meetingDate: '2099-01-01',
    notes: sourcePassage,
    createdBy: currentActor.id,
  });
  const [prerequisite, followUp] = await defaultGateway.createProjectTasks(
    'ws_nebula',
    project.id,
    currentActor.id,
    [
      { title: '前置依赖集成测试', assigneeId: currentActor.id, dueDate: '2099-01-01', sourcePassage },
      { title: '后续依赖集成测试', assigneeId: currentActor.id, dueDate: '2099-01-01', sourcePassage },
    ],
  );

  render(<MeetingActionsView
    workspaceId="ws_nebula"
    members={members}
    currentActor={currentActor}
    canEditTaskSchedule
    timeEntries={[]}
    onStartTimeEntry={vi.fn(async () => {})}
    onStopTimeEntry={vi.fn(async () => {})}
    onCreateTimeEntry={vi.fn(async () => {})}
    onUpdateTimeEntry={vi.fn(async () => {})}
    onDeleteTimeEntry={vi.fn(async () => {})}
    onRefreshTimeEntries={vi.fn(async () => {})}
  />);

  fireEvent.click(await screen.findByRole('button', { name: /项目任务列表/ }));
  fireEvent.change(screen.getByLabelText('筛选项目'), { target: { value: project.id } });
  const followUpTitle = await screen.findByText(followUp.title);
  const row = followUpTitle.closest('[data-testid="project-task"]') as HTMLElement;
  fireEvent.click(within(row).getByRole('button', { name: '编辑任务' }));
  const dependencies = within(row).getByLabelText('前置任务') as HTMLSelectElement;
  const prerequisiteOption = Array.from(dependencies.options).find((option) => option.value === prerequisite.id)!;
  prerequisiteOption.selected = true;
  fireEvent.change(dependencies);
  fireEvent.click(within(row).getByRole('button', { name: '保存任务' }));

  const readiness = within(row).getByTestId('task-readiness');
  await waitFor(() => expect(readiness.textContent).toBe('阻塞中，等待前置任务'));
  const predecessorLink = within(row).getByRole('button', { name: `${prerequisite.title} · 未完成` });
  expect(row.textContent).toContain('阻塞中，等待前置任务');
  expect(row.textContent).toContain('未完成前置：1 项');
  fireEvent.click(predecessorLink);
  expect(HTMLElement.prototype.scrollIntoView).toHaveBeenCalled();

  const prerequisiteRow = (await screen.findByText(prerequisite.title)).closest('[data-testid="project-task"]') as HTMLElement;
  fireEvent.click(within(prerequisiteRow).getByRole('button', { name: '标记为已完成' }));
  await waitFor(() => expect(readiness.textContent).toBe('可开始'));
  expect(within(row).getByRole('button', { name: `${prerequisite.title} · 已完成` })).toBeTruthy();
  expect(row.textContent).toContain('未完成前置：0 项');
  await expect(defaultGateway.listProjectTasks('ws_nebula')).resolves.toEqual(
    expect.arrayContaining([expect.objectContaining({ id: followUp.id, dependsOnTaskIds: [prerequisite.id] })]),
  );

  fireEvent.click(within(row).getByRole('button', { name: '编辑任务' }));
  fireEvent.click(within(row).getByRole('button', { name: `移除前置任务 ${prerequisite.title}` }));
  fireEvent.click(within(row).getByRole('button', { name: '保存任务' }));
  await waitFor(() => expect(readiness.textContent).toBe('可开始'));
  expect(row.textContent).toContain('前置任务：无');
  await expect(defaultGateway.listProjectTasks('ws_nebula')).resolves.toEqual(
    expect.arrayContaining([expect.objectContaining({ id: followUp.id, dependsOnTaskIds: [] })]),
  );
}, 30_000);

it('explains and blocks a task dependency selection that would create a cycle', async () => {
  HTMLElement.prototype.scrollIntoView = vi.fn();
  defaultGateway.setMode('local');
  defaultGateway.resetLocalDemoData();
  const members = createDefaultSeedBundle().members.filter((member) => member.workspaceId === 'ws_nebula');
  const currentActor = members.find((member) => member.id === 'mem_lin')!;
  const sourcePassage = '确认任务依赖关系。';
  const project = await defaultGateway.createMeeting('ws_nebula', {
    title: '任务依赖循环提示测试项目',
    meetingDate: '2099-01-01',
    notes: sourcePassage,
    createdBy: currentActor.id,
  });
  const [prerequisite, followUp] = await defaultGateway.createProjectTasks(
    'ws_nebula',
    project.id,
    currentActor.id,
    ['已有前置任务', '待编辑任务'].map((title) => ({
      title,
      assigneeId: currentActor.id,
      dueDate: '2099-01-01',
      sourcePassage,
    })),
  );
  await defaultGateway.updateProjectTask('ws_nebula', prerequisite.id, currentActor.id, {
    dependsOnTaskIds: [followUp.id],
  });

  render(<MeetingActionsView
    workspaceId="ws_nebula"
    members={members}
    currentActor={currentActor}
    canEditTaskSchedule
    timeEntries={[]}
    onStartTimeEntry={vi.fn(async () => {})}
    onStopTimeEntry={vi.fn(async () => {})}
    onCreateTimeEntry={vi.fn(async () => {})}
    onUpdateTimeEntry={vi.fn(async () => {})}
    onDeleteTimeEntry={vi.fn(async () => {})}
    onRefreshTimeEntries={vi.fn(async () => {})}
  />);

  fireEvent.click(await screen.findByRole('button', { name: /项目任务列表/ }));
  fireEvent.change(screen.getByLabelText('筛选项目'), { target: { value: project.id } });
  const followUpRow = (await screen.findByText(followUp.title)).closest('[data-testid="project-task"]') as HTMLElement;
  fireEvent.click(within(followUpRow).getByRole('button', { name: '编辑任务' }));
  const dependencies = within(followUpRow).getByLabelText('前置任务') as HTMLSelectElement;
  Array.from(dependencies.options).find((option) => option.value === prerequisite.id)!.selected = true;
  fireEvent.change(dependencies);

  expect(within(followUpRow).getByRole('alert').textContent).toContain('这些前置任务会形成循环');
  expect(within(followUpRow).getByRole('button', { name: '保存任务' })).toHaveProperty('disabled', true);
  await expect(defaultGateway.listProjectTasks('ws_nebula')).resolves.toEqual(
    expect.arrayContaining([expect.objectContaining({ id: followUp.id, dependsOnTaskIds: [] })]),
  );
}, 30_000);
