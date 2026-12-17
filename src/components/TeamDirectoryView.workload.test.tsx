import { useState } from 'react';
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { createTeamDirectoryProfiles } from '../data/teamDirectory';
import { ProjectTask, WorkspaceMember } from '../types/domain';
import { TeamDirectoryView } from './TeamDirectoryView';

function localDateString(value: Date): string {
  return `${value.getFullYear()}-${String(value.getMonth() + 1).padStart(2, '0')}-${String(value.getDate()).padStart(2, '0')}`;
}

function relativeDateString(days: number): string {
  const value = new Date();
  value.setDate(value.getDate() + days);
  return localDateString(value);
}

const members: WorkspaceMember[] = [
  {
    id: 'member_alex', workspaceId: 'ws_workload', departmentId: 'dept_eng',
    name: 'Alex Chen', title: 'Engineer', email: 'alex@example.test', roleIds: [],
  },
  {
    id: 'member_sam', workspaceId: 'ws_workload', departmentId: 'dept_eng',
    name: 'Sam Lee', title: 'Designer', email: 'sam@example.test', roleIds: [],
  },
];

const dueDate = new Date();
dueDate.setDate(dueDate.getDate() + 3);

const tasks: ProjectTask[] = [
  {
    id: 'task_release_plan', workspaceId: 'ws_workload', meetingId: 'project_roadmap',
    title: 'Review release plan', assigneeId: 'member_alex', assigneeName: 'Alex Chen',
    meetingTitle: 'Product roadmap', dueDate: localDateString(dueDate),
    sourcePassage: 'Release planning', status: 'open', dependsOnTaskIds: [],
    createdAt: '2026-12-01T09:00:00.000Z', updatedAt: '2026-12-01T09:00:00.000Z',
  },
  {
    id: 'task_design_review', workspaceId: 'ws_workload', meetingId: 'project_design',
    title: 'Review design proposal', assigneeId: 'member_sam', assigneeName: 'Sam Lee',
    meetingTitle: 'Design review', dueDate: localDateString(dueDate),
    sourcePassage: 'Design planning', status: 'open', dependsOnTaskIds: [],
    createdAt: '2026-12-01T09:00:00.000Z', updatedAt: '2026-12-01T09:00:00.000Z',
  },
];

function renderDirectory(workloadTasks: ProjectTask[] = tasks) {
  const onWorkloadSelectProject = vi.fn();
  const onWorkloadSelectMember = vi.fn();
  const onWorkloadRefresh = vi.fn();
  const onOpenWorkloadTask = vi.fn();

  const Harness = () => {
    const [selectedProjectId, setSelectedProjectId] = useState('all');
    const [selectedMemberId, setSelectedMemberId] = useState('');

    return (
      <TeamDirectoryView
        workspaceId="ws_workload"
        profiles={createTeamDirectoryProfiles(members, [])}
        workloadMembers={members}
        workloadTasks={workloadTasks}
        workloadSelectedProjectId={selectedProjectId}
        onWorkloadSelectProject={(projectId) => {
          onWorkloadSelectProject(projectId);
          setSelectedProjectId(projectId);
        }}
        workloadSelectedMemberId={selectedMemberId}
        onWorkloadSelectMember={(memberId) => {
          onWorkloadSelectMember(memberId);
          setSelectedMemberId(memberId);
        }}
        workloadLoading={false}
        workloadError=""
        onWorkloadRefresh={onWorkloadRefresh}
        onOpenWorkloadTask={onOpenWorkloadTask}
      />
    );
  };

  window.history.replaceState(null, '', '#directory/ws_workload');
  render(<Harness />);

  return { onWorkloadSelectProject, onWorkloadSelectMember, onWorkloadRefresh, onOpenWorkloadTask };
}

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  window.history.replaceState(null, '', '/');
});

it('starts in the directory and preserves its search while switching workload views', () => {
  renderDirectory();

  expect(screen.getByRole('button', { name: '成员目录', pressed: true })).toBeTruthy();
  expect(screen.getByRole('button', { name: '任务负载', pressed: false })).toBeTruthy();
  expect(screen.queryByRole('heading', { name: '成员任务负载' })).toBeNull();

  fireEvent.change(screen.getByLabelText('Search teammates'), { target: { value: 'alex' } });
  expect(screen.getAllByRole('listitem')).toHaveLength(1);
  expect(within(screen.getByRole('list', { name: 'Directory results' })).getByText('Alex Chen')).toBeTruthy();

  fireEvent.click(screen.getByRole('button', { name: '任务负载' }));

  expect(screen.getByRole('button', { name: '任务负载', pressed: true })).toBeTruthy();
  expect(screen.getByRole('button', { name: '成员目录', pressed: false })).toBeTruthy();
  expect(screen.queryByLabelText('Search teammates')).toBeNull();
  expect(screen.queryByRole('button', { name: '导出 SVG' })).toBeNull();
  expect(screen.getByRole('heading', { name: 'Alex Chen' })).toBeTruthy();
  expect(screen.getByRole('heading', { name: 'Sam Lee' })).toBeTruthy();

  fireEvent.click(screen.getByRole('button', { name: '成员目录' }));

  expect(screen.getByRole('button', { name: '成员目录', pressed: true })).toBeTruthy();
  expect(screen.getByLabelText('Search teammates')).toHaveProperty('value', 'alex');
  expect(screen.getAllByRole('listitem')).toHaveLength(1);
  expect(within(screen.getByRole('list', { name: 'Directory results' })).getByText('Alex Chen')).toBeTruthy();
  expect(screen.getByRole('button', { name: '导出 SVG' })).toBeTruthy();
  expect(screen.queryByRole('heading', { name: '成员任务负载' })).toBeNull();
});

it('filters workload by project and assignee, resets filters, and forwards task and refresh callbacks', () => {
  const { onWorkloadSelectProject, onWorkloadSelectMember, onWorkloadRefresh, onOpenWorkloadTask } = renderDirectory();

  fireEvent.click(screen.getByRole('button', { name: '任务负载' }));

  expect(screen.getByRole('heading', { name: '成员任务负载' })).toBeTruthy();
  expect(screen.getByLabelText('按项目筛选')).toBeTruthy();
  expect(screen.getByLabelText('按成员筛选')).toBeTruthy();
  expect(screen.getByLabelText('Alex Chen的任务统计').textContent).toContain('1 项未完成');
  expect(screen.getByLabelText('Alex Chen的任务统计').textContent).toContain('1 项近期到期（含逾期）');
  expect(screen.getByLabelText('Sam Lee的任务统计').textContent).toContain('1 项未完成');

  fireEvent.change(screen.getByLabelText('按项目筛选'), { target: { value: 'project_roadmap' } });
  expect(onWorkloadSelectProject).toHaveBeenLastCalledWith('project_roadmap');
  expect(screen.getByLabelText('按项目筛选')).toHaveProperty('value', 'project_roadmap');
  expect(screen.getByLabelText('Alex Chen的任务统计').textContent).toContain('1 项未完成');
  expect(screen.getByLabelText('Sam Lee的任务统计').textContent).toContain('0 项未完成');
  expect(screen.queryByRole('button', { name: /打开任务详情：Review design proposal/ })).toBeNull();

  fireEvent.change(screen.getByLabelText('按成员筛选'), { target: { value: 'member_alex' } });
  expect(onWorkloadSelectMember).toHaveBeenCalledWith('member_alex');
  expect(screen.queryByRole('heading', { name: 'Sam Lee' })).toBeNull();

  fireEvent.click(screen.getByRole('button', { name: /打开任务详情：Review release plan/ }));
  expect(onOpenWorkloadTask).toHaveBeenCalledOnce();
  expect(onOpenWorkloadTask).toHaveBeenCalledWith('task_release_plan');

  fireEvent.change(screen.getByLabelText('按成员筛选'), { target: { value: 'all' } });
  expect(onWorkloadSelectMember).toHaveBeenLastCalledWith('');
  expect(screen.getByLabelText('按成员筛选')).toHaveProperty('value', 'all');
  expect(screen.getByRole('heading', { name: 'Alex Chen' })).toBeTruthy();
  expect(screen.getByRole('heading', { name: 'Sam Lee' })).toBeTruthy();

  fireEvent.change(screen.getByLabelText('按项目筛选'), { target: { value: 'all' } });
  expect(onWorkloadSelectProject).toHaveBeenLastCalledWith('all');
  expect(screen.getByLabelText('Sam Lee的任务统计').textContent).toContain('1 项未完成');
  expect(screen.getByRole('button', { name: /打开任务详情：Review design proposal/ })).toBeTruthy();

  fireEvent.click(screen.getByRole('button', { name: '刷新成员任务负载' }));
  expect(onWorkloadRefresh).toHaveBeenCalledOnce();
});

it('counts only open tasks and shows overdue through the inclusive fourteen-day deadline in date order', () => {
  vi.useFakeTimers({ toFake: ['Date'] });
  vi.setSystemTime(new Date(2026, 11, 17, 12));
  const taskVariants: Partial<ProjectTask>[] = [
    { id: 'task_horizon', title: 'Prepare fortnight report', dueDate: relativeDateString(14) },
    { id: 'task_later', title: 'Plan next month', dueDate: relativeDateString(15) },
    { id: 'task_overdue', title: 'Follow up overdue item', dueDate: relativeDateString(-1) },
    { id: 'task_undated', title: 'Triage backlog', dueDate: '' },
    { id: 'task_today', title: 'Confirm current priorities', dueDate: relativeDateString(0) },
    { id: 'task_completed', title: 'Finished launch', dueDate: relativeDateString(-2), status: 'completed' },
    { id: 'task_unassigned', title: 'Assign an owner', dueDate: relativeDateString(0), assigneeId: '', assigneeName: '' },
  ];
  renderDirectory(taskVariants.map((changes) => ({ ...tasks[0], ...changes })));

  fireEvent.click(screen.getByRole('button', { name: '任务负载' }));

  const stats = screen.getByLabelText('Alex Chen的任务统计');
  expect(stats.textContent).toContain('5 项未完成');
  expect(stats.textContent).toContain('3 项近期到期（含逾期）');
  expect(stats.textContent).toContain('其中 1 项已逾期');
  expect(screen.getByLabelText('Sam Lee的任务统计').textContent).toContain('0 项未完成');

  const taskList = screen.getByRole('list', { name: 'Alex Chen近期到期任务' });
  expect(within(taskList).getAllByRole('button')).toEqual([
    within(taskList).getByRole('button', { name: /打开任务详情：Follow up overdue item/ }),
    within(taskList).getByRole('button', { name: /打开任务详情：Confirm current priorities/ }),
    within(taskList).getByRole('button', { name: /打开任务详情：Prepare fortnight report/ }),
  ]);
  expect(within(taskList).getAllByText(/^已逾期 ·/)).toHaveLength(1);
  for (const title of ['Plan next month', 'Triage backlog', 'Finished launch', 'Assign an owner']) {
    expect(screen.queryByRole('button', { name: new RegExp(`打开任务详情：${title}`) })).toBeNull();
  }
});
