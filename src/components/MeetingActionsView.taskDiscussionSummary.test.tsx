import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { createDefaultSeedBundle } from '../data/seedData';
import { defaultGateway } from '../services/gateway';
import { MeetingActionsView } from './MeetingActionsView';

afterEach(() => {
  cleanup();
  localStorage.clear();
});

it('shows the latest comment activity and count, and opens its discussion from the task list', async () => {
  HTMLElement.prototype.scrollIntoView = vi.fn();
  defaultGateway.setMode('local');
  defaultGateway.resetLocalDemoData();
  const members = createDefaultSeedBundle().members.filter((member) => member.workspaceId === 'ws_nebula');
  const currentActor = members.find((member) => member.id === 'mem_lin')!;
  const project = await defaultGateway.createMeeting('ws_nebula', {
    title: '任务评论摘要测试项目',
    meetingDate: '2099-01-01',
    notes: '跟进项目评论摘要。',
    createdBy: currentActor.id,
  });
  const [task] = await defaultGateway.createProjectTasks('ws_nebula', project.id, currentActor.id, [
    { title: '评论摘要集成测试任务', assigneeId: currentActor.id, dueDate: '2099-01-01', sourcePassage: '跟进项目评论摘要。' },
  ]);
  const commentContent = '从任务列表打开这条评论。';
  await defaultGateway.createTaskComment('ws_nebula', task.id, currentActor.id, currentActor.name, commentContent);
  const taskWithComment = (await defaultGateway.listProjectTasks('ws_nebula', currentActor.id))
    .find((candidate) => candidate.id === task.id)!;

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
  const taskRow = (await screen.findByText(task.title)).closest('[data-testid="project-task"]') as HTMLElement;
  expect(within(taskRow).getByText(/最近评论：/)).toBeTruthy();
  expect(taskWithComment.commentCount).toBe(1);
  expect(taskWithComment.latestCommentAt).toBeTruthy();
  expect(taskRow.querySelector('time')?.dateTime).toBe(taskWithComment.latestCommentAt);

  fireEvent.click(within(taskRow).getByRole('button', { name: /讨论与附件，评论 1 条/ }));
  expect(await screen.findByText(commentContent)).toBeTruthy();
  expect(await screen.findByRole('region', { name: `${task.title}的评论与附件` })).toBeTruthy();
  await waitFor(() => expect(taskRow.textContent).toContain('1 条评论'));
}, 30_000);
