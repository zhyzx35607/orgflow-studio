import { expect, it } from 'vitest';
import { ProjectTask, WorkspaceMember } from '../types/domain';
import { buildWeeklyWorkloads, getWeekRange } from './weeklyWorkload';

const members: WorkspaceMember[] = [
  { id: 'member_a', workspaceId: 'ws_test', departmentId: 'dept_test', name: '林知夏', title: '', email: '', roleIds: [] },
  { id: 'member_b', workspaceId: 'ws_test', departmentId: 'dept_test', name: '周牧野', title: '', email: '', roleIds: [] },
];

const task = (values: Partial<ProjectTask> & Pick<ProjectTask, 'id' | 'assigneeId' | 'dueDate'>): ProjectTask => {
  const { id, assigneeId, dueDate, ...overrides } = values;
  return {
    id,
    workspaceId: 'ws_test',
    meetingId: 'project_test',
    title: id,
    assigneeId,
    assigneeName: '',
    meetingTitle: '测试项目',
    dueDate,
    sourcePassage: '',
    status: 'open',
    dependsOnTaskIds: [],
    createdAt: '',
    updatedAt: '',
    ...overrides,
  };
};

it('uses Monday through Sunday for the selected week', () => {
  expect(getWeekRange('2026-12-09')).toEqual({ startDate: '2026-12-07', endDate: '2026-12-13' });
  expect(getWeekRange('2026-12-13')).toEqual({ startDate: '2026-12-07', endDate: '2026-12-13' });
  expect(getWeekRange('2026-01-01')).toEqual({ startDate: '2025-12-29', endDate: '2026-01-04' });
});

it('counts open work, due work, overdue work, and unassigned tasks in the selected week', () => {
  const range = { startDate: '2026-12-07', endDate: '2026-12-13' };
  const tasks = [
    task({ id: 'due-sunday', assigneeId: 'member_a', dueDate: '2026-12-13' }),
    task({ id: 'spans-week', assigneeId: 'member_a', dueDate: '2026-12-15', startDate: '2026-12-13', endDate: '2026-12-15' }),
    task({ id: 'overdue', assigneeId: 'member_a', dueDate: '2026-12-06' }),
    task({ id: 'unassigned', assigneeId: '', dueDate: '2026-12-10' }),
    task({ id: 'unassigned-no-date', assigneeId: '', dueDate: '' }),
    task({ id: 'unassigned-outside-week', assigneeId: '', dueDate: '2026-12-20' }),
    task({ id: 'completed', assigneeId: 'member_b', dueDate: '2026-12-10', status: 'completed' }),
  ];

  const result = buildWeeklyWorkloads(tasks, members, range, '2026-12-10');
  const workload = result.workloads.find(({ member }) => member.id === 'member_a');

  expect(workload?.openTasks.map(({ id }) => id)).toEqual(['overdue', 'due-sunday', 'spans-week']);
  expect(workload?.weekTasks.map(({ id }) => id)).toEqual(['due-sunday', 'spans-week']);
  expect(workload?.dueTasks.map(({ id }) => id)).toEqual(['due-sunday']);
  expect(workload?.overdueTasks.map(({ id }) => id)).toEqual(['overdue']);
  expect(workload?.overdueCount).toBe(1);
  expect(result.unassignedTasks.map(({ id }) => id)).toEqual([
    'unassigned-no-date', 'unassigned', 'unassigned-outside-week',
  ]);
  expect(result.workloads.find(({ member }) => member.id === 'member_b')?.weekTasks).toEqual([]);

  const nextWeek = buildWeeklyWorkloads(tasks, members, { startDate: '2026-12-14', endDate: '2026-12-20' }, '2026-12-10');
  expect(nextWeek.workloads.find(({ member }) => member.id === 'member_a')?.overdueTasks).toEqual([]);
});
