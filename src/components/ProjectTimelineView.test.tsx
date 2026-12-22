import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import '@testing-library/jest-dom/vitest';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { createDefaultSeedBundle } from '../data/seedData';
import { defaultGateway } from '../services/gateway';
import { Meeting, ProjectTask, TimeEntry } from '../types/domain';
import { ProjectTimelineView } from './ProjectTimelineView';

const originalCreateObjectURL = Object.getOwnPropertyDescriptor(URL, 'createObjectURL');
const originalRevokeObjectURL = Object.getOwnPropertyDescriptor(URL, 'revokeObjectURL');
const createObjectURL = vi.fn((_blob: Blob) => 'blob:timeline-export');
const revokeObjectURL = vi.fn();
let downloadedLink: HTMLAnchorElement | undefined;

afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.useRealTimers();
  vi.restoreAllMocks();
  downloadedLink = undefined;
  createObjectURL.mockClear();
  revokeObjectURL.mockClear();
  if (originalCreateObjectURL) Object.defineProperty(URL, 'createObjectURL', originalCreateObjectURL);
  else Reflect.deleteProperty(URL, 'createObjectURL');
  if (originalRevokeObjectURL) Object.defineProperty(URL, 'revokeObjectURL', originalRevokeObjectURL);
  else Reflect.deleteProperty(URL, 'revokeObjectURL');
});

beforeEach(() => {
  Object.defineProperty(URL, 'createObjectURL', { configurable: true, value: createObjectURL });
  Object.defineProperty(URL, 'revokeObjectURL', { configurable: true, value: revokeObjectURL });
  vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) {
    downloadedLink = this;
  });
});

async function readBlob(blob: Blob): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result));
    reader.onerror = () => reject(reader.error);
    reader.readAsText(blob);
  });
}

const addDays = (date: string, days: number) => {
  const value = new Date(`${date}T00:00:00`);
  value.setDate(value.getDate() + days);
  return `${value.getFullYear()}-${String(value.getMonth() + 1).padStart(2, '0')}-${String(value.getDate()).padStart(2, '0')}`;
};
const localToday = () => {
  const value = new Date();
  return `${value.getFullYear()}-${String(value.getMonth() + 1).padStart(2, '0')}-${String(value.getDate()).padStart(2, '0')}`;
};

function makeTimelineTask(id: string, title: string, changes: Partial<ProjectTask> = {}): ProjectTask {
  return {
    id,
    workspaceId: 'ws_nebula',
    meetingId: 'meeting_a',
    title,
    assigneeId: 'mem_lin',
    assigneeName: '林知夏',
    meetingTitle: '平台,上线项目',
    dueDate: '2026-12-12',
    sourcePassage: '',
    status: 'open',
    dependsOnTaskIds: [],
    createdAt: '2026-12-01T00:00:00.000Z',
    updatedAt: '2026-12-01T00:00:00.000Z',
    ...changes,
  };
}

function makeTimeEntry(id: string, changes: Partial<TimeEntry> = {}): TimeEntry {
  return {
    id,
    workspaceId: 'ws_nebula',
    projectId: 'meeting_a',
    projectName: '平台,上线项目',
    taskId: 'due-task',
    taskTitle: '边界任务',
    memberId: 'mem_lin',
    memberName: '林知夏',
    date: '2026-12-10',
    durationMinutes: 30,
    description: '',
    startedAt: null,
    endedAt: '2026-12-10T01:00:00.000Z',
    status: 'completed',
    createdAt: '2026-12-10T00:00:00.000Z',
    updatedAt: '2026-12-10T01:00:00.000Z',
    ...changes,
  };
}

function makeTimelineMeeting(id: string, title: string): Meeting {
  return {
    id,
    workspaceId: 'ws_nebula',
    title,
    meetingDate: '2026-12-16',
    notes: '',
    createdBy: 'mem_lin',
    createdAt: '2026-12-01T00:00:00.000Z',
    updatedAt: '2026-12-01T00:00:00.000Z',
  };
}

it('在真实项目日历中联动近期交付范围、项目和状态，并复用项目及任务入口', async () => {
  vi.useFakeTimers({ toFake: ['Date'] });
  vi.setSystemTime(new Date(2026, 11, 16, 12));
  const members = createDefaultSeedBundle().members.filter((member) => member.workspaceId === 'ws_nebula');
  const currentActor = members.find((member) => member.id === 'mem_lin')!;
  vi.spyOn(defaultGateway, 'listProjectTasks').mockResolvedValue([
    makeTimelineTask('due', '近期交付待办', { dueDate: '2026-12-22' }),
    makeTimelineTask('done', '远期已完成事项', { dueDate: '2027-01-10', status: 'completed' }),
    makeTimelineTask('other', '另一个项目待办', { meetingId: 'meeting_b', dueDate: '2026-12-26' }),
  ]);
  vi.spyOn(defaultGateway, 'listMeetings').mockResolvedValue([
    makeTimelineMeeting('meeting_a', '近期交付项目'),
    { ...makeTimelineMeeting('meeting_b', '月底交付项目'), meetingDate: '2026-12-26' },
    makeTimelineMeeting('empty', '尚无任务项目'),
  ]);
  const onOpenOriginalTask = vi.fn();
  const onOpenProject = vi.fn();
  render(<ProjectTimelineView
    workspaceId="ws_nebula" members={members} currentActor={currentActor} canEdit={false}
    timeEntries={[]} onStartTimeEntry={vi.fn(async () => {})} onStopTimeEntry={vi.fn(async () => {})}
    onCreateTimeEntry={vi.fn(async () => {})} onUpdateTimeEntry={vi.fn(async () => {})}
    onDeleteTimeEntry={vi.fn(async () => {})} onRefreshTimeEntries={vi.fn(async () => {})}
    onOpenOriginalTask={onOpenOriginalTask} onOpenProject={onOpenProject}
  />);

  const panel = screen.getByRole('region', { name: '近期里程碑与到期任务' });
  const milestones = await within(panel).findByRole('region', { name: '近期项目里程碑' });
  const dueTasks = within(panel).getByRole('region', { name: '近期到期任务' });
  const alpha = await within(milestones).findByRole('article', { name: '里程碑：近期交付项目' });
  expect(panel.textContent).toContain('2026-12-16 至 2026-12-22');
  expect(alpha.textContent).toContain('已完成 1 / 2 项');
  expect(within(milestones).getByRole('article', { name: '里程碑：尚无任务项目' }).textContent).toContain('暂无关联任务');
  expect(within(dueTasks).getByRole('button', { name: '查看到期任务：近期交付待办' })).toBeTruthy();
  expect(within(dueTasks).queryByRole('button', { name: '查看到期任务：远期已完成事项' })).toBeNull();
  fireEvent.click(within(alpha).getByRole('button', { name: '查看关联任务：远期已完成事项' }));
  expect(onOpenOriginalTask).toHaveBeenCalledWith('done');
  fireEvent.click(within(alpha).getByRole('button', { name: '打开里程碑项目：近期交付项目' }));
  expect(onOpenProject).toHaveBeenCalledWith('meeting_a');

  fireEvent.click(within(panel).getByRole('button', { name: '近 30 天' }));
  expect((screen.getByLabelText('筛选结束日期') as HTMLInputElement).value).toBe('2027-01-14');
  expect(within(milestones).getByRole('article', { name: '里程碑：月底交付项目' })).toBeTruthy();
  expect(within(dueTasks).getByRole('button', { name: '查看到期任务：远期已完成事项' })).toBeTruthy();
  fireEvent.change(screen.getByLabelText('按项目筛选'), { target: { value: 'meeting_a' } });
  fireEvent.change(screen.getByLabelText('按状态筛选'), { target: { value: 'completed' } });
  expect(within(milestones).queryByRole('article', { name: '里程碑：月底交付项目' })).toBeNull();
  expect(alpha.textContent).toContain('已完成 1 / 2 项');
  expect(within(alpha).queryByRole('button', { name: '查看关联任务：近期交付待办' })).toBeNull();
  expect(within(dueTasks).queryByRole('button', { name: '查看到期任务：近期交付待办' })).toBeNull();

  fireEvent.click(within(panel).getByRole('button', { name: '近 7 天' }));
  expect(within(dueTasks).getByText('所选范围内暂无到期任务。')).toBeTruthy();
  fireEvent.change(screen.getByLabelText('筛选开始日期'), { target: { value: '2026-12-23' } });
  expect(panel.textContent).toContain('请调整起止日期后查看近期交付。');
  expect(within(panel).queryByRole('region', { name: '近期项目里程碑' })).toBeNull();
});

it('exports current recent-panel filters as an ICS with only valid undated-complete exclusions and deep links', async () => {
  vi.useFakeTimers({ toFake: ['Date'] });
  vi.setSystemTime(new Date(2026, 11, 16, 12));
  const members = createDefaultSeedBundle().members.filter((member) => member.workspaceId === 'ws_nebula');
  const currentActor = members.find((member) => member.id === 'mem_lin')!;
  vi.spyOn(defaultGateway, 'listProjectTasks').mockResolvedValue([
    makeTimelineTask('current-task', '当前负责人待办', { meetingId: 'meeting_a', assigneeId: currentActor.id, dueDate: '2026-12-20' }),
    makeTimelineTask('other-assignee', '其他负责人待办', { meetingId: 'meeting_a', assigneeId: 'mem_zhou', dueDate: '2026-12-20' }),
    makeTimelineTask('completed-task', '已完成任务', { meetingId: 'meeting_a', dueDate: '2026-12-20', status: 'completed' }),
    makeTimelineTask('invalid-task', '无效日期任务', { meetingId: 'meeting_a', dueDate: '2026-02-30' }),
    makeTimelineTask('outside-project', '其他项目任务', { meetingId: 'meeting_b', dueDate: '2026-12-20' }),
  ]);
  vi.spyOn(defaultGateway, 'listMeetings').mockResolvedValue([
    makeTimelineMeeting('meeting_a', '平台上线项目'),
    { ...makeTimelineMeeting('meeting_b', '其他项目'), meetingDate: '2026-12-20' },
  ]);

  render(<ProjectTimelineView
    workspaceId="ws_nebula" members={members} currentActor={currentActor} canEdit={false}
    timeEntries={[]} onStartTimeEntry={vi.fn(async () => {})} onStopTimeEntry={vi.fn(async () => {})}
    onCreateTimeEntry={vi.fn(async () => {})} onUpdateTimeEntry={vi.fn(async () => {})}
    onDeleteTimeEntry={vi.fn(async () => {})} onRefreshTimeEntries={vi.fn(async () => {})}
    onOpenOriginalTask={vi.fn()}
  />);
  const panel = screen.getByRole('region', { name: '近期里程碑与到期任务' });
  await within(panel).findByRole('button', { name: '查看到期任务：当前负责人待办' });
  fireEvent.change(screen.getByLabelText('按项目筛选'), { target: { value: 'meeting_a' } });
  fireEvent.change(screen.getByLabelText('按负责人筛选'), { target: { value: currentActor.id } });
  fireEvent.change(screen.getByLabelText('筛选开始日期'), { target: { value: '2026-12-16' } });
  fireEvent.change(screen.getByLabelText('筛选结束日期'), { target: { value: '2026-12-22' } });

  fireEvent.click(within(panel).getByRole('button', { name: '导出日历（.ics）' }));
  expect(createObjectURL).toHaveBeenCalledOnce();
  const blob = createObjectURL.mock.calls[0][0];
  expect(blob.type).toBe('text/calendar;charset=utf-8');
  expect(downloadedLink?.download).toBe('项目日历.ics');
  const calendar = await readBlob(blob);
  expect(calendar.match(/BEGIN:VEVENT/g)).toHaveLength(2);
  expect(calendar).toContain('SUMMARY:平台上线项目 · 里程碑');
  expect(calendar).toContain('SUMMARY:平台上线项目 · 当前负责人待办');
  expect(calendar).not.toContain('其他负责人待办');
  expect(calendar).not.toContain('已完成任务');
  expect(calendar).not.toContain('无效日期任务');
  expect(calendar).not.toContain('其他项目');
  const unfoldedCalendar = calendar.replace(/\r\n[ \t]/g, '');
  expect(unfoldedCalendar).toContain('project=meeting_a');
  expect(unfoldedCalendar).toContain('task=current-task');
  expect(unfoldedCalendar).toContain('workspace=ws_nebula');
  expect(await within(panel).findByRole('status')).toHaveTextContent('已导出当前筛选范围内的 2 项未完成事项。');
});

it('does not download when the current status filter yields no unfinished items', async () => {
  vi.useFakeTimers({ toFake: ['Date'] });
  vi.setSystemTime(new Date(2026, 11, 16, 12));
  const members = createDefaultSeedBundle().members.filter((member) => member.workspaceId === 'ws_nebula');
  const currentActor = members.find((member) => member.id === 'mem_lin')!;
  vi.spyOn(defaultGateway, 'listProjectTasks').mockResolvedValue([
    makeTimelineTask('completed-task', '仅已完成任务', { dueDate: '2026-12-20', status: 'completed' }),
  ]);
  vi.spyOn(defaultGateway, 'listMeetings').mockResolvedValue([makeTimelineMeeting('meeting_a', '全部完成项目')]);

  render(<ProjectTimelineView
    workspaceId="ws_nebula" members={members} currentActor={currentActor} canEdit={false} timeEntries={[]}
    onStartTimeEntry={vi.fn(async () => {})} onStopTimeEntry={vi.fn(async () => {})}
    onCreateTimeEntry={vi.fn(async () => {})} onUpdateTimeEntry={vi.fn(async () => {})}
    onDeleteTimeEntry={vi.fn(async () => {})} onRefreshTimeEntries={vi.fn(async () => {})}
    onOpenOriginalTask={vi.fn()}
  />);
  const panel = screen.getByRole('region', { name: '近期里程碑与到期任务' });
  await within(panel).findByRole('button', { name: '查看到期任务：仅已完成任务' });
  fireEvent.change(screen.getByLabelText('按状态筛选'), { target: { value: 'completed' } });
  fireEvent.click(within(panel).getByRole('button', { name: '导出日历（.ics）' }));

  expect(createObjectURL).not.toHaveBeenCalled();
  expect(await within(panel).findByRole('status')).toHaveTextContent('当前筛选范围内没有有效日期的未完成里程碑或到期任务可导出。');
});

it('blocks calendar download while loading, refreshing, or showing invalid/error state', async () => {
  vi.useFakeTimers({ toFake: ['Date'] });
  vi.setSystemTime(new Date(2026, 11, 16, 12));
  const members = createDefaultSeedBundle().members.filter((member) => member.workspaceId === 'ws_nebula');
  const currentActor = members.find((member) => member.id === 'mem_lin')!;
  let resolveRefresh: (() => void) | undefined;
  vi.spyOn(defaultGateway, 'listProjectTasks').mockResolvedValue([makeTimelineTask('dated', '有日期任务', { dueDate: '2026-12-20' })]);
  vi.spyOn(defaultGateway, 'listMeetings').mockResolvedValue([]);
  const onRefreshTimeEntries = vi.fn(() => new Promise<void>((resolve) => { resolveRefresh = resolve; }));
  render(<ProjectTimelineView
    workspaceId="ws_nebula" members={members} currentActor={currentActor} canEdit={false} timeEntries={[]}
    onStartTimeEntry={vi.fn(async () => {})} onStopTimeEntry={vi.fn(async () => {})}
    onCreateTimeEntry={vi.fn(async () => {})} onUpdateTimeEntry={vi.fn(async () => {})}
    onDeleteTimeEntry={vi.fn(async () => {})} onRefreshTimeEntries={onRefreshTimeEntries}
    onOpenOriginalTask={vi.fn()}
  />);
  const panel = screen.getByRole('region', { name: '近期里程碑与到期任务' });
  const exportButton = within(panel).getByRole<HTMLButtonElement>('button', { name: '导出日历（.ics）' });
  expect(exportButton).toBeDisabled();
  await waitFor(() => expect(exportButton).toBeEnabled());
  fireEvent.click(screen.getByRole('button', { name: '刷新' }));
  await waitFor(() => expect(exportButton).toBeDisabled());
  fireEvent.click(exportButton);
  resolveRefresh?.();
  await waitFor(() => expect(exportButton).toBeEnabled());
  fireEvent.change(screen.getByLabelText('筛选结束日期'), { target: { value: '2026-12-22' } });
  fireEvent.change(screen.getByLabelText('筛选开始日期'), { target: { value: '2026-12-23' } });
  expect(exportButton).toBeDisabled();
  fireEvent.click(exportButton);
  expect(createObjectURL).not.toHaveBeenCalled();
});

it('filters recent hours by workspace, date, project, and member, then shows details without an entry form', async () => {
  vi.useFakeTimers({ toFake: ['Date'] });
  vi.setSystemTime(new Date(2026, 11, 16, 12));
  const members = createDefaultSeedBundle().members.filter((member) => member.workspaceId === 'ws_nebula');
  const currentActor = members.find((member) => member.id === 'mem_lin')!;
  vi.spyOn(defaultGateway, 'listProjectTasks').mockResolvedValue([]);
  vi.spyOn(defaultGateway, 'listMeetings').mockResolvedValue([
    makeTimelineMeeting('meeting_a', '平台上线项目'),
    makeTimelineMeeting('meeting_b', '其他项目'),
  ]);
  const onOpenOriginalTask = vi.fn();
  const timeEntries = [
    makeTimeEntry('current-project-entry', {
      date: localToday(), taskTitle: '当前项目任务', description: '核对发布清单', durationMinutes: 75,
    }),
    makeTimeEntry('other-project-entry', {
      projectId: 'meeting_b', projectName: '其他项目', taskTitle: '其他项目任务',
    }),
    makeTimeEntry('other-member-entry', {
      memberId: 'mem_zhou', memberName: '周牧野', date: localToday(), taskTitle: '成员项目任务',
    }),
    makeTimeEntry('outside-date-entry', { date: addDays(localToday(), -7), taskTitle: '过期记录' }),
    makeTimeEntry('other-workspace-entry', { workspaceId: 'ws_other', taskTitle: '其他空间记录' }),
  ];

  render(<ProjectTimelineView
    workspaceId="ws_nebula"
    members={members}
    currentActor={currentActor}
    canEdit
    timeEntries={timeEntries}
    onStartTimeEntry={vi.fn(async () => {})}
    onStopTimeEntry={vi.fn(async () => {})}
    onCreateTimeEntry={vi.fn(async () => {})}
    onUpdateTimeEntry={vi.fn(async () => {})}
    onDeleteTimeEntry={vi.fn(async () => {})}
    onRefreshTimeEntries={vi.fn(async () => {})}
    onOpenOriginalTask={onOpenOriginalTask}
  />);

  const recentHours = screen.getByRole('region', { name: '近期成员工时' });
  expect(await within(recentHours).findByRole('button', { name: /当前项目任务/ })).toBeTruthy();
  expect(within(recentHours).getByRole('button', { name: /其他项目任务/ })).toBeTruthy();
  expect(within(recentHours).queryByText('过期记录')).toBeNull();
  expect(within(recentHours).queryByText('其他空间记录')).toBeNull();

  fireEvent.change(screen.getByLabelText('按项目筛选'), { target: { value: 'meeting_a' } });
  expect(within(recentHours).getByRole('button', { name: /当前项目任务/ })).toBeTruthy();
  expect(within(recentHours).queryByRole('button', { name: /其他项目任务/ })).toBeNull();
  fireEvent.click(within(recentHours).getByRole('button', { name: '查看周牧野的近期工时' }));
  const memberEntry = within(recentHours).getByRole('button', { name: /周牧野，2026-12-16，成员项目任务/ });
  fireEvent.click(memberEntry);

  expect(within(recentHours).getByRole('article', { name: '工时记录详情' }).textContent).toContain('成员项目任务');
  expect(within(recentHours).queryByRole('textbox')).toBeNull();
  expect(within(recentHours).queryByRole('button', { name: /开始计时|新增工时|记录工时/ })).toBeNull();
  fireEvent.click(within(recentHours).getByRole('button', { name: '打开关联任务：成员项目任务' }));
  expect(onOpenOriginalTask).toHaveBeenCalledWith('due-task');
});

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

it('exports deterministic date-filtered CSV rows, protects formula cells, and keeps the cross-period backlog without date bounds', async () => {
  vi.useFakeTimers({ toFake: ['Date'] });
  vi.setSystemTime(new Date(2026, 11, 16, 12));
  const seed = createDefaultSeedBundle();
  const members = seed.members.filter((member) => member.workspaceId === 'ws_nebula');
  const currentActor = members.find((member) => member.id === 'mem_lin')!;
  const tasks = [
    makeTimelineTask('due-task', '=SUM(1,2)\n"quoted"'),
    makeTimelineTask('overlap-task', '跨期排期任务', {
      dueDate: '2026-12-15', startDate: '2026-12-11', endDate: '2026-12-13',
    }),
    makeTimelineTask('future-task', '未来排期任务', {
      dueDate: '2026-12-18', startDate: '2026-12-18', endDate: '2026-12-19',
    }),
    makeTimelineTask('wrong-assignee', '负责人不符', { assigneeId: 'mem_zhou' }),
    makeTimelineTask('wrong-project', '项目不符', { meetingId: 'meeting_b', meetingTitle: '其他项目' }),
    makeTimelineTask('wrong-status', '状态不符', { status: 'completed' }),
  ];
  vi.spyOn(defaultGateway, 'listProjectTasks').mockResolvedValue(tasks);
  vi.spyOn(defaultGateway, 'listMeetings').mockResolvedValue([
    makeTimelineMeeting('meeting_a', '平台,上线项目'),
    makeTimelineMeeting('meeting_b', '其他项目'),
  ]);
  Object.defineProperty(URL, 'createObjectURL', { configurable: true, value: createObjectURL });
  Object.defineProperty(URL, 'revokeObjectURL', { configurable: true, value: revokeObjectURL });
  vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) {
    downloadedLink = this;
  });
  const timeEntries = [
    makeTimeEntry('completed-in-workspace', { durationMinutes: 30 }),
    makeTimeEntry('running-in-workspace', { durationMinutes: 600, status: 'running', endedAt: null }),
    makeTimeEntry('completed-in-another-workspace', { durationMinutes: 120, workspaceId: 'ws_other' }),
    makeTimeEntry('overlap-completed', { taskId: 'overlap-task', taskTitle: '跨期排期任务', durationMinutes: 15 }),
  ];

  render(<ProjectTimelineView
    workspaceId="ws_nebula"
    members={members}
    currentActor={currentActor}
    canEdit
    timeEntries={timeEntries}
    onStartTimeEntry={vi.fn(async () => {})}
    onStopTimeEntry={vi.fn(async () => {})}
    onCreateTimeEntry={vi.fn(async () => {})}
    onUpdateTimeEntry={vi.fn(async () => {})}
    onDeleteTimeEntry={vi.fn(async () => {})}
    onRefreshTimeEntries={vi.fn(async () => {})}
    onOpenOriginalTask={vi.fn()}
  />);

  await screen.findByText(/符合日期范围的任务：2 项/);
  fireEvent.change(screen.getByLabelText('按项目筛选'), { target: { value: 'meeting_a' } });
  fireEvent.change(screen.getByLabelText('按负责人筛选'), { target: { value: 'mem_lin' } });
  fireEvent.change(screen.getByLabelText('按状态筛选'), { target: { value: 'open' } });
  fireEvent.change(screen.getByLabelText('筛选开始日期'), { target: { value: '2026-12-10' } });
  fireEvent.change(screen.getByLabelText('筛选结束日期'), { target: { value: '2026-12-12' } });
  expect(await screen.findByText(/符合日期范围的任务：2 项/)).toBeTruthy();

  fireEvent.click(screen.getByRole('button', { name: '导出 CSV' }));

  expect(createObjectURL).toHaveBeenCalledOnce();
  const blob = createObjectURL.mock.calls[0][0];
  const csv = await new Promise<string>((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result));
    reader.onerror = () => reject(reader.error);
    reader.readAsText(blob);
  });
  const bytes = await new Promise<Uint8Array>((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(new Uint8Array(reader.result as ArrayBuffer));
    reader.onerror = () => reject(reader.error);
    reader.readAsArrayBuffer(blob);
  });
  expect(blob.type).toBe('text/csv;charset=utf-8');
  expect(downloadedLink?.download).toBe('项目日历-2026-12-10-2026-12-12.csv');
  expect(Array.from(bytes.slice(0, 3))).toEqual([0xef, 0xbb, 0xbf]);
  expect(csv.startsWith('"项目","任务","负责人","状态"')).toBe(true);
  expect(csv).toContain('"平台,上线项目"');
  expect(csv).toContain('"\'=SUM(1,2)\n""quoted"""');
  expect(csv).toContain('"跨期排期任务"');
  expect(csv.indexOf('"\'=SUM')).toBeLessThan(csv.indexOf('"跨期排期任务"'));
  expect(csv).toContain('"0.50"');
  expect(csv).toContain('"0.25"');
  expect(csv).not.toContain('未来排期任务');
  expect(csv).not.toContain('负责人不符');
  expect(csv).not.toContain('项目不符');
  expect(csv).not.toContain('状态不符');
  expect(revokeObjectURL).toHaveBeenCalledWith('blob:timeline-export');

  fireEvent.change(screen.getByLabelText('筛选开始日期'), { target: { value: '2026-12-13' } });
  expect(screen.getByRole('alert').textContent).toContain('筛选结束日期不能早于开始日期。');
  const exportButton = screen.getByRole<HTMLButtonElement>('button', { name: '导出 CSV' });
  expect(exportButton.disabled).toBe(true);
  fireEvent.click(exportButton);
  expect(createObjectURL).toHaveBeenCalledOnce();

  fireEvent.change(screen.getByLabelText('筛选开始日期'), { target: { value: '2026-12-12' } });
  fireEvent.change(screen.getByLabelText('筛选结束日期'), { target: { value: '' } });
  expect(await screen.findByText(/符合日期范围的任务：3 项/)).toBeTruthy();
  fireEvent.click(screen.getByRole('button', { name: '清除筛选' }));
  const unscheduled = screen.getByRole('region', { name: '未排期任务' });
  expect(within(unscheduled).getByRole('group', { name: /未排期任务：=SUM\(1,2\)/ })).toBeTruthy();
  expect(screen.getByLabelText('按项目筛选')).toHaveProperty('value', 'all');
  expect(screen.getByLabelText('按负责人筛选')).toHaveProperty('value', 'all');
  expect(screen.getByLabelText('按状态筛选')).toHaveProperty('value', 'all');
});

it('shows only workspace-completed time totals while the full entry set blocks another running timer and refreshes both lists', async () => {
  vi.useFakeTimers({ toFake: ['Date'] });
  vi.setSystemTime(new Date(2026, 11, 16, 12));
  defaultGateway.setMode('local');
  defaultGateway.resetLocalDemoData();
  const members = createDefaultSeedBundle().members.filter((member) => member.workspaceId === 'ws_nebula');
  const currentActor = members.find((member) => member.id === 'mem_lin')!;
  const [task] = await defaultGateway.createProjectTasks('ws_nebula', 'meeting_platform_launch_sync', currentActor.id, [
    { title: '工时汇总测试任务', assigneeId: currentActor.id, dueDate: localToday(), sourcePassage: '周牧野将在 2026-12-11 前确认上线清单。' },
  ]);
  const listTasks = vi.spyOn(defaultGateway, 'listProjectTasks');
  let resolveTimeRefresh: (() => void) | undefined;
  const onRefreshTimeEntries = vi.fn(() => new Promise<void>((resolve) => { resolveTimeRefresh = resolve; }));
  const timeEntries = [
    makeTimeEntry('task-completed', { taskId: task.id, taskTitle: task.title, durationMinutes: 45 }),
    makeTimeEntry('task-running', {
      taskId: 'filtered-out-task', taskTitle: '当前视图外的任务', durationMinutes: 90,
      status: 'running', endedAt: null,
    }),
    makeTimeEntry('foreign-completed', { taskId: task.id, durationMinutes: 120, workspaceId: 'ws_other' }),
  ];
  render(<ProjectTimelineView
    workspaceId="ws_nebula"
    members={members}
    currentActor={currentActor}
    canEdit
    timeEntries={timeEntries}
    onStartTimeEntry={vi.fn(async () => {})}
    onStopTimeEntry={vi.fn(async () => {})}
    onCreateTimeEntry={vi.fn(async () => {})}
    onUpdateTimeEntry={vi.fn(async () => {})}
    onDeleteTimeEntry={vi.fn(async () => {})}
    onRefreshTimeEntries={onRefreshTimeEntries}
    onOpenOriginalTask={vi.fn()}
  />);

  const taskGroup = await screen.findByRole('group', { name: `未排期任务：${task.title}` });
  expect(within(taskGroup).getByText('已记录工时：0.75 小时')).toBeTruthy();
  fireEvent.click(within(taskGroup).getByRole('button', { name: task.title }));
  const startButton = await screen.findByRole<HTMLButtonElement>('button', { name: '已有任务正在计时' });
  expect(startButton.disabled).toBe(true);
  expect(screen.getByText('请先停止“当前视图外的任务”的计时。')).toBeTruthy();

  fireEvent.click(screen.getByRole('button', { name: '刷新' }));
  await waitFor(() => {
    expect(listTasks.mock.calls.length).toBeGreaterThanOrEqual(2);
    expect(onRefreshTimeEntries).toHaveBeenCalledOnce();
  });
  expect(screen.getByRole('button', { name: '导出 CSV' })).toHaveProperty('disabled', true);
  resolveTimeRefresh?.();
  await waitFor(() => expect(screen.getByRole('button', { name: '导出 CSV' })).toHaveProperty('disabled', false));
});

it('opens a filtered-out predecessor through the original-task callback', async () => {
  defaultGateway.setMode('local');
  defaultGateway.resetLocalDemoData();
  const seed = createDefaultSeedBundle();
  const members = seed.members.filter((member) => member.workspaceId === 'ws_nebula');
  const currentActor = members.find((member) => member.id === 'mem_lin')!;
  const [predecessor, task] = await defaultGateway.createProjectTasks('ws_nebula', 'meeting_platform_launch_sync', currentActor.id, [
    { title: '筛选外前置任务', assigneeId: 'mem_zhou', dueDate: localToday(), sourcePassage: '周牧野将在 2026-12-11 前确认上线清单。' },
    { title: '筛选内目标任务', assigneeId: currentActor.id, dueDate: localToday(), sourcePassage: '周牧野将在 2026-12-11 前确认上线清单。' },
  ]);
  await defaultGateway.updateProjectTask('ws_nebula', task.id, currentActor.id, { dependsOnTaskIds: [predecessor.id] });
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
  const unscheduledPanel = screen.getByRole('region', { name: '未排期任务' });
  const target = await within(unscheduledPanel).findByRole('button', { name: task.title });
  fireEvent.change(screen.getByLabelText('按负责人筛选'), { target: { value: currentActor.id } });
  fireEvent.click(target);
  expect(await screen.findByRole('heading', { name: task.title })).toBeTruthy();
  expect(screen.queryByRole('group', { name: `未排期任务：${predecessor.title}` })).toBeNull();

  fireEvent.click(screen.getByRole('button', { name: `${predecessor.title} · 未完成` }));
  expect(onOpenOriginalTask).toHaveBeenCalledWith(predecessor.id);
  expect(screen.getByRole('heading', { name: task.title })).toBeTruthy();
}, 30000);
