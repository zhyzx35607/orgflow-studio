import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { createDefaultSeedBundle } from '../data/seedData';
import { defaultGateway } from '../services/gateway';
import { MeetingActionsView } from './MeetingActionsView';

afterEach(() => {
  cleanup();
  localStorage.clear();
});

it('filters ready and blocked tasks as prerequisites change without changing dependent task status', async () => {
  HTMLElement.prototype.scrollIntoView = vi.fn();
  defaultGateway.setMode('local');
  defaultGateway.resetLocalDemoData();
  const members = createDefaultSeedBundle().members.filter((member) => member.workspaceId === 'ws_nebula');
  const currentActor = members.find((member) => member.id === 'mem_lin')!;
  const sourcePassage = '完成项目阶段任务。';
  const project = await defaultGateway.createMeeting('ws_nebula', {
    title: '任务开始状态筛选测试项目',
    meetingDate: '2099-01-01',
    notes: sourcePassage,
    createdBy: currentActor.id,
  });
  const [design, development, acceptance] = await defaultGateway.createProjectTasks(
    'ws_nebula',
    project.id,
    currentActor.id,
    ['设计', '开发', '验收'].map((title) => ({
      title,
      assigneeId: currentActor.id,
      dueDate: '2099-01-01',
      sourcePassage,
    })),
  );
  await defaultGateway.updateProjectTask('ws_nebula', development.id, currentActor.id, { dependsOnTaskIds: [design.id] });
  await defaultGateway.updateProjectTask('ws_nebula', acceptance.id, currentActor.id, { dependsOnTaskIds: [development.id] });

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
  const readinessFilter = screen.getByLabelText('按开始状态筛选');

  fireEvent.change(readinessFilter, { target: { value: 'ready' } });
  expect(await screen.findByText(design.title)).toBeTruthy();
  expect(screen.queryByText(development.title)).toBeNull();
  expect(screen.queryByText(acceptance.title)).toBeNull();
  expect(within(screen.getByText(design.title).closest('[data-testid="project-task"]') as HTMLElement)
    .getByTestId('task-readiness').textContent).toBe('可开始');

  fireEvent.change(readinessFilter, { target: { value: 'waiting' } });
  expect(await screen.findByText(development.title)).toBeTruthy();
  expect(screen.getByText(acceptance.title)).toBeTruthy();
  expect(screen.queryByText(design.title)).toBeNull();

  fireEvent.change(readinessFilter, { target: { value: 'all' } });
  const designRow = (await screen.findByText(design.title)).closest('[data-testid="project-task"]') as HTMLElement;
  fireEvent.click(within(designRow).getByRole('button', { name: '标记为已完成' }));
  await waitFor(async () => expect((await defaultGateway.listProjectTasks('ws_nebula'))
    .find((task) => task.id === design.id)?.status).toBe('completed'));

  fireEvent.change(readinessFilter, { target: { value: 'ready' } });
  expect(await screen.findByText(development.title)).toBeTruthy();
  expect(screen.queryByText(acceptance.title)).toBeNull();
  await waitFor(async () => expect((await defaultGateway.listProjectTasks('ws_nebula'))
    .filter((task) => [development.id, acceptance.id].includes(task.id))
    .every((task) => task.status === 'open')).toBe(true));

  fireEvent.change(readinessFilter, { target: { value: 'all' } });
  const developmentRow = (await screen.findByText(development.title)).closest('[data-testid="project-task"]') as HTMLElement;
  fireEvent.click(within(developmentRow).getByRole('button', { name: '标记为已完成' }));
  await waitFor(async () => expect((await defaultGateway.listProjectTasks('ws_nebula'))
    .find((task) => task.id === development.id)?.status).toBe('completed'));
  fireEvent.change(readinessFilter, { target: { value: 'ready' } });
  expect(await screen.findByText(acceptance.title)).toBeTruthy();
  expect(screen.queryByText(development.title)).toBeNull();
  await expect(defaultGateway.listProjectTasks('ws_nebula')).resolves.toEqual(
    expect.arrayContaining([expect.objectContaining({ id: acceptance.id, status: 'open' })]),
  );
}, 30_000);
