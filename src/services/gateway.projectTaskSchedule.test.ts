import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { ProjectTaskEdits } from '../types/domain';
import { OrgFlowGateway } from './gateway';

const gateway = new OrgFlowGateway();
const workspaceId = 'ws_nebula';
const taskId = 'project_task_seed_nebula';
const storageKey = 'orgflow_studio_meeting_actions_v1';

beforeEach(() => {
  gateway.setMode('local');
  gateway.resetLocalDemoData();
});

afterEach(() => {
  localStorage.clear();
  vi.restoreAllMocks();
});

it.each([
  ['2026-12-10', '2026-12-10'],
  ['2026-12-10', '2027-01-04'],
  ['2028-02-29', '2028-03-01'],
])('persists a valid task range %s through %s with its calendar deadline', async (startDate, endDate) => {
  const updated = await gateway.updateProjectTask(workspaceId, taskId, 'mem_lin', {
    startDate,
    endDate,
    dueDate: endDate,
  });

  expect(updated).toMatchObject({ startDate, endDate, dueDate: endDate });
  const reloaded = await new OrgFlowGateway().listProjectTasks(workspaceId);
  expect(reloaded.find((task) => task.id === taskId)).toMatchObject(updated);
});

it('merges a one-sided range edit with the existing task dates', async () => {
  await gateway.updateProjectTask(workspaceId, taskId, 'mem_lin', {
    startDate: '2026-12-10', endDate: '2026-12-12',
  });

  const updated = await gateway.updateProjectTask(workspaceId, taskId, 'mem_lin', {
    endDate: '2026-12-15',
  });

  expect(updated).toMatchObject({
    startDate: '2026-12-10', endDate: '2026-12-15', dueDate: '2026-12-11',
  });
});

const invalidEdits: Array<[string, ProjectTaskEdits]> = [
  ['missing end date', { startDate: '2026-12-10' }],
  ['missing start date', { endDate: '2026-12-10' }],
  ['reversed range', { startDate: '2026-12-12', endDate: '2026-12-10' }],
  ['impossible start date', { startDate: '2026-02-30', endDate: '2026-03-02' }],
  ['impossible end date', { startDate: '2026-02-01', endDate: '2026-02-29' }],
  ['malformed date', { startDate: '2026-2-01', endDate: '2026-12-10' }],
  ['empty date', { startDate: '', endDate: '' }],
  ['year zero', { startDate: '0000-01-01', endDate: '0000-01-02' }],
];

it.each(invalidEdits)('rejects %s without partially saving the calendar deadline', async (_label, edits) => {
  const original = localStorage.getItem(storageKey);

  await expect(gateway.updateProjectTask(workspaceId, taskId, 'mem_lin', {
    ...edits, dueDate: '2026-12-20',
  })).rejects.toThrow();

  expect(localStorage.getItem(storageKey)).toBe(original);
});

it.each<ProjectTaskEdits>([
  { startDate: null },
  { endDate: null },
  { startDate: '2026-12-13' },
  { endDate: '2026-12-09' },
])('validates the final merged range before saving %j', async (edits) => {
  await gateway.updateProjectTask(workspaceId, taskId, 'mem_lin', {
    startDate: '2026-12-10', endDate: '2026-12-12',
  });
  const original = localStorage.getItem(storageKey);

  await expect(gateway.updateProjectTask(workspaceId, taskId, 'mem_lin', {
    ...edits, dueDate: '2026-12-20',
  })).rejects.toThrow();

  expect(localStorage.getItem(storageKey)).toBe(original);
});

it('clears both dates without changing the existing calendar deadline', async () => {
  await gateway.updateProjectTask(workspaceId, taskId, 'mem_lin', {
    startDate: '2026-12-10', endDate: '2026-12-12',
  });

  const updated = await gateway.updateProjectTask(workspaceId, taskId, 'mem_lin', {
    startDate: null, endDate: null,
  });

  expect(updated).toMatchObject({ startDate: null, endDate: null, dueDate: '2026-12-11' });
});

it.each(['mem_zhou', 'mem_xu', 'mem_gu', 'missing_member'])(
  'does not let %s bypass schedule permissions or partially update the deadline',
  async (actorId) => {
    const original = localStorage.getItem(storageKey);

    await expect(gateway.updateProjectTask(workspaceId, taskId, actorId, {
      startDate: '2026-12-10', endDate: '2026-12-12', dueDate: '2026-12-12',
    })).rejects.toThrow('权限');

    expect(localStorage.getItem(storageKey)).toBe(original);
  },
);

it('preserves assigned-member status and deadline edits without clearing the range', async () => {
  await gateway.updateProjectTask(workspaceId, taskId, 'mem_lin', {
    startDate: '2026-12-10', endDate: '2026-12-12',
  });

  const updated = await gateway.updateProjectTask(workspaceId, taskId, 'mem_zhou', {
    status: 'completed', dueDate: '2026-12-14', startDate: undefined, endDate: undefined,
  });

  expect(updated).toMatchObject({
    status: 'completed', dueDate: '2026-12-14', startDate: '2026-12-10', endDate: '2026-12-12',
  });
});

it.each<ProjectTaskEdits>([
  { title: '未经授权的修改' },
  { assigneeId: 'mem_xu' },
  { sourcePassage: '未经授权的修改' },
  { checklistItems: ['未经授权的修改'] },
  { dependsOnTaskIds: [] },
  {},
])('does not let the assignee bypass task editing permissions with %j', async (edits) => {
  const original = localStorage.getItem(storageKey);

  await expect(gateway.updateProjectTask(workspaceId, taskId, 'mem_zhou', edits)).rejects.toThrow('权限');

  expect(localStorage.getItem(storageKey)).toBe(original);
});

it('uses the same real-date validation in the dedicated schedule method', async () => {
  const original = localStorage.getItem(storageKey);

  await expect(gateway.updateProjectTaskSchedule(
    workspaceId, taskId, 'mem_lin', '2026-02-30', '2026-03-02',
  )).rejects.toThrow('有效');

  expect(localStorage.getItem(storageKey)).toBe(original);
});

it('sends schedule and deadline changes in one existing backend PATCH request', async () => {
  const [task] = await gateway.listProjectTasks(workspaceId);
  const edits = { startDate: '2026-12-10', endDate: '2026-12-12', dueDate: '2026-12-12' };
  const updated = { ...task, ...edits };
  const request = vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response(JSON.stringify(updated), {
    status: 200, headers: { 'Content-Type': 'application/json' },
  }));
  gateway.setMode('fastapi');

  await expect(gateway.updateProjectTask(workspaceId, taskId, 'mem_lin', edits)).resolves.toEqual(updated);

  expect(request).toHaveBeenCalledTimes(1);
  expect(request).toHaveBeenCalledWith(`/api/workspaces/${workspaceId}/tasks/${taskId}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ actorId: 'mem_lin', ...edits }),
  });
});
