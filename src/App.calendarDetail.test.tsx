import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { App } from './App';
import { defaultGateway } from './services/gateway';

beforeEach(() => {
  vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new Error('离线测试')));
  HTMLElement.prototype.scrollIntoView = vi.fn();
  defaultGateway.setMode('local');
  defaultGateway.resetLocalDemoData();
});

afterEach(() => {
  cleanup();
  localStorage.clear();
  window.history.replaceState(null, '', window.location.pathname);
  vi.unstubAllGlobals();
});

it('打开日历任务详情链接时定位原项目并展开原任务', async () => {
  const task = (await defaultGateway.listProjectTasks('ws_nebula'))[0];
  const hash = new URLSearchParams({ workspace: task.workspaceId, project: task.meetingId, task: task.id });
  window.history.replaceState(null, '', `#${hash}`);

  render(<App />);

  await waitFor(() => {
    expect((screen.getByLabelText('筛选项目') as HTMLSelectElement).value).toBe(task.meetingId);
    const taskRow = document.getElementById(`project-task-${task.id}`);
    expect(taskRow?.textContent).toContain(task.title);
    expect(taskRow?.querySelector('.task-comments-attachments')).toBeTruthy();
  });
});

it('在已有页面打开里程碑链接时显示对应项目纪要', async () => {
  const projects = await defaultGateway.listMeetings('ws_nebula');
  const project = projects[projects.length - 1];
  render(<App />);
  await screen.findByRole('button', { name: '项目日历' });

  const hash = new URLSearchParams({ workspace: project.workspaceId, project: project.id });
  window.history.replaceState(null, '', `#${hash}`);
  fireEvent(window, new HashChangeEvent('hashchange'));

  await waitFor(() => {
    expect((screen.getByLabelText('纪要标题') as HTMLInputElement).value).toBe(project.title);
    expect((screen.getByLabelText('会议日期') as HTMLInputElement).value).toBe(project.meetingDate);
  });
});
