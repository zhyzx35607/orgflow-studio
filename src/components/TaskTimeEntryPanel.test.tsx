import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import '@testing-library/jest-dom/vitest';
import { afterEach, expect, it, vi } from 'vitest';
import { ProjectTask, WorkspaceMember } from '../types/domain';
import { TaskTimeEntryPanel } from './TaskTimeEntryPanel';

afterEach(() => cleanup());

it('preserves manual-entry fields and reports the error when saving fails', async () => {
  const currentActor: WorkspaceMember = {
    id: 'member_test',
    workspaceId: 'workspace_test',
    departmentId: 'department_test',
    name: '测试成员',
    title: '测试角色',
    email: 'member@example.test',
    roleIds: [],
  };
  const task: ProjectTask = {
    id: 'task_test',
    workspaceId: 'workspace_test',
    meetingId: 'project_test',
    title: '测试任务',
    assigneeId: currentActor.id,
    assigneeName: currentActor.name,
    meetingTitle: '测试项目',
    dueDate: '2026-12-20',
    sourcePassage: '',
    status: 'open',
    dependsOnTaskIds: [],
    createdAt: '2026-12-01T00:00:00.000Z',
    updatedAt: '2026-12-01T00:00:00.000Z',
  };
  const onCreate = vi.fn(async () => {
    throw new Error('保存工时失败');
  });
  render(
    <TaskTimeEntryPanel
      workspaceId="workspace_test"
      task={task}
      currentActor={currentActor}
      entries={[]}
      onStart={vi.fn(async () => {})}
      onStop={vi.fn(async () => {})}
      onCreate={onCreate}
      onUpdate={vi.fn(async () => {})}
      onDelete={vi.fn(async () => {})}
      onRefresh={vi.fn(async () => {})}
    />,
  );

  fireEvent.change(screen.getByLabelText('补录日期'), { target: { value: '2026-12-02' } });
  fireEvent.change(screen.getByLabelText('补录时长（分钟）'), { target: { value: '45' } });
  fireEvent.change(screen.getByLabelText('补录工作说明'), { target: { value: '修复上线问题' } });
  fireEvent.click(screen.getByRole('button', { name: '保存补录' }));

  expect(await screen.findByRole('alert')).toHaveTextContent('保存工时失败');
  expect(onCreate).toHaveBeenCalledWith({
    taskId: task.id,
    date: '2026-12-02',
    durationMinutes: 45,
    description: '修复上线问题',
  });
  expect(screen.getByLabelText('补录日期')).toHaveValue('2026-12-02');
  expect(screen.getByLabelText('补录时长（分钟）')).toHaveValue(45);
  expect(screen.getByLabelText('补录工作说明')).toHaveValue('修复上线问题');
});

it('shows save success without waiting for the follow-up refresh', async () => {
  const currentActor: WorkspaceMember = {
    id: 'member_test',
    workspaceId: 'workspace_test',
    departmentId: 'department_test',
    name: '测试成员',
    title: '测试角色',
    email: 'member@example.test',
    roleIds: [],
  };
  const task: ProjectTask = {
    id: 'task_test',
    workspaceId: 'workspace_test',
    meetingId: 'project_test',
    title: '测试任务',
    assigneeId: currentActor.id,
    assigneeName: currentActor.name,
    meetingTitle: '测试项目',
    dueDate: '2026-12-20',
    sourcePassage: '',
    status: 'open',
    dependsOnTaskIds: [],
    createdAt: '2026-12-01T00:00:00.000Z',
    updatedAt: '2026-12-01T00:00:00.000Z',
  };
  const onRefresh = vi.fn(() => new Promise<void>(() => {}));
  render(
    <TaskTimeEntryPanel
      workspaceId="workspace_test"
      task={task}
      currentActor={currentActor}
      entries={[]}
      onStart={vi.fn(async () => {})}
      onStop={vi.fn(async () => {})}
      onCreate={vi.fn(async () => {})}
      onUpdate={vi.fn(async () => {})}
      onDelete={vi.fn(async () => {})}
      onRefresh={onRefresh}
    />,
  );

  fireEvent.change(screen.getByLabelText('补录工作说明'), { target: { value: '快速保存确认' } });
  fireEvent.click(screen.getByRole('button', { name: '保存补录' }));

  expect(await screen.findByRole('status')).toHaveTextContent('补录记录已保存。');
  expect(onRefresh).toHaveBeenCalledOnce();
  expect(screen.getByLabelText('补录工作说明')).toHaveValue('');
});

it('keeps the save successful when the follow-up refresh fails', async () => {
  const currentActor: WorkspaceMember = {
    id: 'member_test',
    workspaceId: 'workspace_test',
    departmentId: 'department_test',
    name: '测试成员',
    title: '测试角色',
    email: 'member@example.test',
    roleIds: [],
  };
  const task: ProjectTask = {
    id: 'task_test',
    workspaceId: 'workspace_test',
    meetingId: 'project_test',
    title: '测试任务',
    assigneeId: currentActor.id,
    assigneeName: currentActor.name,
    meetingTitle: '测试项目',
    dueDate: '2026-12-20',
    sourcePassage: '',
    status: 'open',
    dependsOnTaskIds: [],
    createdAt: '2026-12-01T00:00:00.000Z',
    updatedAt: '2026-12-01T00:00:00.000Z',
  };
  const onRefresh = vi.fn(async () => {
    throw new Error('刷新失败');
  });
  render(
    <TaskTimeEntryPanel
      workspaceId="workspace_test"
      task={task}
      currentActor={currentActor}
      entries={[]}
      onStart={vi.fn(async () => {})}
      onStop={vi.fn(async () => {})}
      onCreate={vi.fn(async () => {})}
      onUpdate={vi.fn(async () => {})}
      onDelete={vi.fn(async () => {})}
      onRefresh={onRefresh}
    />,
  );

  fireEvent.change(screen.getByLabelText('补录工作说明'), { target: { value: '刷新失败仍应保存' } });
  fireEvent.click(screen.getByRole('button', { name: '保存补录' }));

  expect(await screen.findByRole('status')).toHaveTextContent('补录记录已保存。列表刷新失败');
  expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  expect(screen.getByLabelText('补录工作说明')).toHaveValue('');
  expect(onRefresh).toHaveBeenCalledOnce();
});
