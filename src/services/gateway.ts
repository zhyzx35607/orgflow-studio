import { verifyWorkflow } from '../engine/workflowVerifier';
import { createDefaultSeedBundle, SeedBundle } from '../data/seedData';
import { compileForm, evaluateFormSchema } from '../engine/formEngine';
import {
  checkTicketOverdue,
  createWorkflowTicket,
  transitionWorkflowTicket,
} from '../engine/workflowEngine';
import {
  FormSchema,
  FormValues,
  LeaveAvailability,
  LeaveRequest,
  KnowledgeDocCard,
  Meeting,
  MeetingAgendaItem,
  MeetingActionSuggestion,
  MeetingAction,
  ProjectTask,
  TaskAttachment,
  TaskComment,
  ProjectChecklistTemplate,
  ProjectChecklistTemplateDraftTask,
  ProjectChecklistTemplatePreview,
  ProjectChecklistTemplateTask,
  ProjectTaskEdits,
  TimeEntry,
  WorkflowDefinition,
  WorkflowTicket,
  Workspace,
  WorkspaceMember,
} from '../types/domain';

export type GatewayMode = 'local' | 'fastapi';

export interface PendingLeaveRequestFilters {
  employeeId?: string;
  departmentId?: string;
  teamId?: string;
  startDate?: string;
  endDate?: string;
}

const HISTORY_KEY = 'orgflow_studio_schema_history_v2';
const STORAGE_KEY = 'orgflow_studio_state_v1';
const MEETING_STORAGE_KEY = 'orgflow_studio_meeting_actions_v1';
const LEAVE_STORAGE_KEY = 'orgflow_studio_leave_requests_v1';
const TIME_ENTRY_STORAGE_KEY = 'orgflow_studio_time_entries_v1';
const PROJECT_CHECKLIST_TEMPLATE_STORAGE_KEY = 'orgflow_studio_project_checklist_templates_v1';
const TASK_DISCUSSION_STORAGE_KEY = 'orgflow_studio_task_discussion_v1';

function isValidTimeEntryDate(value: string): boolean {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) return false;
  const date = new Date(`${value}T00:00:00.000Z`);
  return !Number.isNaN(date.getTime()) && date.toISOString().slice(0, 10) === value;
}

function isValidTimeEntryDuration(value: number): boolean {
  return Number.isInteger(value) && value >= 1 && value <= 1440;
}

function validateLeaveDates(startDate: string, endDate: string): void {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(startDate) || !/^\d{4}-\d{2}-\d{2}$/.test(endDate)) {
    throw new Error('Enter valid leave dates.');
  }
  if (startDate > endDate) throw new Error('End date must be on or after start date.');
}

interface MeetingStore {
  meetings: Meeting[];
  actions: MeetingAction[];
  projectTasks?: ProjectTask[];
}

interface ProjectChecklistTemplateStore {
  items: ProjectChecklistTemplate[];
}

interface LocalTaskDiscussionStore {
  comments: TaskComment[];
  attachments: Array<TaskAttachment & { dataUrl: string }>;
  readAt: Record<string, string>;
}

function loadTaskDiscussionStore(): LocalTaskDiscussionStore {
  try {
    const raw = localStorage.getItem(TASK_DISCUSSION_STORAGE_KEY);
    if (raw) return JSON.parse(raw) as LocalTaskDiscussionStore;
  } catch {
    // Start with an empty discussion store if saved browser data is unavailable.
  }
  return { comments: [], attachments: [], readAt: {} };
}

function saveTaskDiscussionStore(store: LocalTaskDiscussionStore): void {
  localStorage.setItem(TASK_DISCUSSION_STORAGE_KEY, JSON.stringify(store));
}

function taskReadKey(workspaceId: string, actorId: string, taskId: string): string {
  return `${workspaceId}:${actorId}:${taskId}`;
}

function localTaskCounts(task: ProjectTask, actorId: string, store: LocalTaskDiscussionStore) {
  const comments = store.comments.filter(
    (comment) => comment.workspaceId === task.workspaceId && comment.taskId === task.id,
  );
  const readAt = store.readAt[taskReadKey(task.workspaceId, actorId, task.id)] ?? '';
  return {
    commentCount: comments.length,
    latestCommentAt: comments.reduce<string | null>(
      (latest, comment) => latest === null || comment.updatedAt > latest ? comment.updatedAt : latest,
      null,
    ),
    attachmentCount: store.attachments.filter(
      (attachment) => attachment.workspaceId === task.workspaceId && attachment.taskId === task.id,
    ).length,
    unreadCommentCount: comments.filter((comment) => comment.authorId !== actorId && comment.createdAt > readAt).length,
  };
}

function addDateOffset(date: string, offsetDays: number | null): string {
  if (offsetDays === null) return '';
  const [year, month, day] = date.split('-').map(Number);
  return new Date(Date.UTC(year, month - 1, day + offsetDays)).toISOString().slice(0, 10);
}

function escapeIcsText(value: string): string {
  return value
    .replace(/\\/g, '\\\\')
    .replace(/\r\n|\r|\n/g, '\\n')
    .replace(/,/g, '\\,')
    .replace(/;/g, '\\;');
}

function foldIcsLine(line: string): string[] {
  const encoder = new TextEncoder();
  const chunks: string[] = [];
  let chunk = '';
  let byteLength = 0;
  let limit = 75;
  for (const character of line) {
    const characterLength = encoder.encode(character).length;
    if (byteLength + characterLength > limit) {
      chunks.push(chunk);
      chunk = ' ';
      byteLength = 1;
      limit = 75;
    }
    chunk += character;
    byteLength += characterLength;
  }
  chunks.push(chunk);
  return chunks;
}

function renderActionItemsIcs(actions: MeetingAction[]): string {
  const datedActions = actions.filter((action) => action.dueDate.trim());
  if (!datedActions.length) throw new Error('没有带截止日期的行动项可导出为日历。');

  const timestamp = new Date().toISOString().replace(/[-:]/g, '').replace(/\.\d{3}Z$/, 'Z');
  const lines = [
    'BEGIN:VCALENDAR',
    'VERSION:2.0',
    'PRODID:-//OrgFlow Studio//Action Items//EN',
    'CALSCALE:GREGORIAN',
    'METHOD:PUBLISH',
  ];
  for (const action of datedActions) {
    const start = new Date(`${action.dueDate}T00:00:00.000Z`);
    if (Number.isNaN(start.getTime()) || start.toISOString().slice(0, 10) !== action.dueDate) {
      throw new Error('行动项截止日期无效。');
    }
    const end = new Date(start.getTime() + 24 * 60 * 60 * 1000).toISOString().slice(0, 10).replace(/-/g, '');
    lines.push(
      'BEGIN:VEVENT',
      `UID:${action.id}@orgflow-studio`,
      `DTSTAMP:${timestamp}`,
      `DTSTART;VALUE=DATE:${action.dueDate.replace(/-/g, '')}`,
      `DTEND;VALUE=DATE:${end}`,
      `SUMMARY:${escapeIcsText(action.title)}`,
    );
    if (action.assigneeName) lines.push(`DESCRIPTION:${escapeIcsText(`负责人：${action.assigneeName}`)}`);
    lines.push('END:VEVENT');
  }
  lines.push('END:VCALENDAR');
  return `${lines.flatMap(foldIcsLine).join('\r\n')}\r\n`;
}

function normalizeChecklistItems(items: string[] | null | undefined): string[] {
  return (items ?? []).filter((item) => item.trim()).map((item) => item.trim());
}

function prepareProjectChecklistTemplateTasks(
  template: ProjectChecklistTemplate,
  drafts: ProjectChecklistTemplateDraftTask[],
  projectStartDate: string,
  members: WorkspaceMember[],
): ProjectChecklistTemplateTask[] {
  const sourceTasks = template.tasks ?? [];
  const sourceById = new Map(sourceTasks.map((task) => [task.id ?? task.templateTaskId ?? '', task]));
  const requestedIds = drafts.map((draft) => draft.id ?? '');
  if (!requestedIds.length) throw new Error('至少保留一项任务才能创建项目。');
  if (requestedIds.length !== new Set(requestedIds).size) throw new Error('请勿重复选择同一项模板任务。');
  if (requestedIds.some((taskId) => !sourceById.has(taskId))) throw new Error('所选任务必须属于当前模板。');

  const requestedIdSet = new Set(requestedIds);
  return drafts.map((draft, index) => {
    const taskId = draft.id!;
    const original = sourceById.get(taskId)!;
    const title = draft.title.trim();
    if (!title) throw new Error('任务名称不能为空。');
    const assignee = members.find((member) => member.id === draft.assigneeId);
    if (draft.assigneeId && !assignee) throw new Error('负责人必须属于当前工作空间。');
    const prepared: ProjectChecklistTemplateTask = {
      ...original,
      id: taskId,
      title,
      sourcePassage: draft.sourcePassage ?? original.sourcePassage ?? '',
      checklistItems: normalizeChecklistItems(draft.checklistItems ?? original.checklistItems),
      assigneeId: assignee?.id ?? '',
      assigneeName: assignee?.name ?? '',
      dueDateOffsetDays: draft.dueDateOffsetDays ?? null,
      dueDate: addDateOffset(projectStartDate, draft.dueDateOffsetDays ?? null),
      taskOrder: original.taskOrder ?? index + 1,
      groupName: draft.groupName ?? original.groupName ?? '',
      dependsOnTaskIds: (draft.dependsOnTaskIds ?? original.dependsOnTaskIds ?? [])
        .filter((dependencyId) => dependencyId !== taskId && requestedIdSet.has(dependencyId)),
    };
    delete prepared.groupId;
    return prepared;
  }).sort((left, right) => left.taskOrder - right.taskOrder);
}

function loadProjectChecklistTemplates(): ProjectChecklistTemplateStore {
  try {
    const raw = localStorage.getItem(PROJECT_CHECKLIST_TEMPLATE_STORAGE_KEY);
    if (raw) return JSON.parse(raw) as ProjectChecklistTemplateStore;
  } catch {
    // Start with an empty template library if saved browser data is unavailable.
  }
  return { items: [] };
}

function saveProjectChecklistTemplates(store: ProjectChecklistTemplateStore): void {
  localStorage.setItem(PROJECT_CHECKLIST_TEMPLATE_STORAGE_KEY, JSON.stringify(store));
}

function createDefaultMeetingStore(): MeetingStore {
  const createdAt = '2026-12-03T09:00:00.000Z';
  return {
    meetings: [{
      id: 'meeting_platform_launch_sync',
      workspaceId: 'ws_nebula',
      title: '平台上线准备会',
      meetingDate: '2026-12-03',
      notes: '复盘试点发布情况。\n周牧野将在 2026-12-11 前确认上线清单。',
      createdBy: 'mem_lin',
      createdAt,
      updatedAt: createdAt,
    }],
    actions: [{
      id: 'meeting_action_launch_checklist',
      workspaceId: 'ws_nebula',
      meetingId: 'meeting_platform_launch_sync',
      title: '确认上线清单',
      assigneeId: 'mem_zhou',
      assigneeName: '周牧野',
      dueDate: '2026-12-11',
      sourcePassage: '周牧野将在 2026-12-11 前确认上线清单。',
      status: 'open',
      createdAt,
      updatedAt: createdAt,
      completedAt: null,
    }],
    projectTasks: [{
      id: 'project_task_seed_nebula',
      workspaceId: 'ws_nebula',
      meetingId: 'meeting_platform_launch_sync',
      meetingTitle: '平台上线准备会',
      title: '确认上线清单',
      assigneeId: 'mem_zhou',
      assigneeName: '周牧野',
      dueDate: '2026-12-11',
      startDate: null,
      endDate: null,
      sourcePassage: '周牧野将在 2026-12-11 前确认上线清单。',
      status: 'open',
      dependsOnTaskIds: [],
      createdAt,
      updatedAt: createdAt,
    }],
  };
}

type NewMeeting = Pick<Meeting, 'title' | 'meetingDate' | 'notes' | 'createdBy'> &
  Partial<Pick<Meeting, 'startUtc' | 'endUtc' | 'organizerTimeZone' | 'attendees' | 'location' | 'description'>>;
type MeetingEdits = Pick<Meeting, 'title' | 'meetingDate' | 'notes'>;
type MeetingAgendaItemInput = Pick<MeetingAgendaItem, 'title' | 'ownerId' | 'estimatedMinutes'>;
type NewMeetingAction = Pick<MeetingAction, 'title' | 'assigneeId' | 'dueDate' | 'sourcePassage'> & {
  actorId: string;
};

function loadMeetingStore(): MeetingStore {
  try {
    const raw = localStorage.getItem(MEETING_STORAGE_KEY);
    if (raw) {
      const parsed = JSON.parse(raw) as MeetingStore;
      return { ...parsed, projectTasks: parsed.projectTasks ?? [] };
    }
  } catch {
    // Restore the small demo meeting if stored data is unavailable.
  }
  const fresh = createDefaultMeetingStore();
  saveMeetingStore(fresh);
  return fresh;
}

function saveMeetingStore(store: MeetingStore): void {
  localStorage.setItem(MEETING_STORAGE_KEY, JSON.stringify(store));
}

export interface WorkspaceSnapshot {
  workspace: Workspace;
  departments: SeedBundle['departments'];
  roles: SeedBundle['roles'];
  members: WorkspaceMember[];
  schemas: FormSchema[];
  workflows: WorkflowDefinition[];
  tickets: WorkflowTicket[];
  docs: KnowledgeDocCard[];
}

function loadLocalBundle(): SeedBundle {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (raw) {
      return JSON.parse(raw) as SeedBundle;
    }
  } catch {
    // Fallback to clean seed if storage unavailable
  }
  const fresh = createDefaultSeedBundle();
  saveLocalBundle(fresh);
  return fresh;
}

function saveLocalBundle(bundle: SeedBundle): void {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(bundle));
  } catch {
    // Ignore quota errors in headless environments
  }
}

function loadLocalTimeEntries(): TimeEntry[] {
  const stored = localStorage.getItem(TIME_ENTRY_STORAGE_KEY);
  if (stored !== null) {
    try {
      return JSON.parse(stored) as TimeEntry[];
    } catch {
      // Restore the canonical demo entries if saved records are unreadable.
    }
  }
  const seeded = loadLocalBundle().timeEntries;
  localStorage.setItem(TIME_ENTRY_STORAGE_KEY, JSON.stringify(seeded));
  return seeded;
}

function saveLocalTimeEntries(entries: TimeEntry[]): void {
  localStorage.setItem(TIME_ENTRY_STORAGE_KEY, JSON.stringify(entries));
}

export class OrgFlowGateway {
  private mode: GatewayMode = 'local';
  private apiBaseUrl: string;

  constructor(apiBaseUrl = '/api') {
    this.apiBaseUrl = apiBaseUrl;
  }

  public getMode(): GatewayMode {
    return this.mode;
  }

  public setMode(mode: GatewayMode): void {
    this.mode = mode;
  }

  public async probeBackend(): Promise<boolean> {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 5000);
    try {
      const resp = await fetch(`${this.apiBaseUrl}/health`, {
        signal: controller.signal,
      });
      return resp.ok;
    } catch {
      return false;
    } finally {
      clearTimeout(timer);
    }
  }

  public resetLocalDemoData(): SeedBundle {
    localStorage.removeItem(HISTORY_KEY);
    localStorage.removeItem(LEAVE_STORAGE_KEY);
    localStorage.removeItem(TIME_ENTRY_STORAGE_KEY);
    localStorage.removeItem(PROJECT_CHECKLIST_TEMPLATE_STORAGE_KEY);
    saveMeetingStore(createDefaultMeetingStore());
    const fresh = createDefaultSeedBundle();
    saveLocalBundle(fresh);
    return fresh;
  }

  public async listWorkspaces(): Promise<Workspace[]> {
    if (this.mode === 'fastapi') {
      const res = await fetch(`${this.apiBaseUrl}/workspaces`);
      if (!res.ok) throw new Error('Failed to load workspaces from FastAPI');
      return (await res.json()) as Workspace[];
    }
    return loadLocalBundle().workspaces;
  }

  public async getWorkspaceSnapshot(workspaceId: string): Promise<WorkspaceSnapshot> {
    if (this.mode === 'fastapi') {
      const res = await fetch(`${this.apiBaseUrl}/workspaces/${workspaceId}/snapshot`);
      if (!res.ok) throw new Error(`Failed to fetch workspace snapshot (${res.status})`);
      return (await res.json()) as WorkspaceSnapshot;
    }

    const bundle = loadLocalBundle();
    const workspace = bundle.workspaces.find((w) => w.id === workspaceId);
    if (!workspace) {
      throw new Error(`Workspace "${workspaceId}" not found`);
    }

    return {
      workspace,
      departments: bundle.departments.filter((d) => d.workspaceId === workspaceId),
      roles: bundle.roles.filter((r) => r.workspaceId === workspaceId),
      members: bundle.members.filter((m) => m.workspaceId === workspaceId),
      schemas: bundle.schemas.filter((s) => s.workspaceId === workspaceId),
      workflows: bundle.workflows.filter((w) => w.workspaceId === workspaceId),
      tickets: bundle.tickets
        .filter((t) => t.workspaceId === workspaceId)
        .map((t) => ({ ...t, isOverdue: checkTicketOverdue(t) })),
      docs: bundle.docs.filter((d) => d.workspaceId === workspaceId),
    };
  }

  public async listMeetings(workspaceId: string): Promise<Meeting[]> {
    if (this.mode === 'fastapi') {
      const res = await fetch(`${this.apiBaseUrl}/workspaces/${workspaceId}/meetings`);
      if (!res.ok) throw new Error('无法读取会议纪要。');
      const meetings = (await res.json()) as Meeting[];
      return meetings.map((meeting) => ({
        ...meeting,
        agendaItems: meeting.agendaItems ?? [],
        actions: meeting.actions ?? [],
      }));
    }
    const store = loadMeetingStore();
    return store.meetings
      .filter((meeting) => meeting.workspaceId === workspaceId)
      .map((meeting) => ({
        ...meeting,
        agendaItems: meeting.agendaItems ?? [],
        actions: store.actions.filter((action) => action.meetingId === meeting.id),
      }));
  }

  public async getMeeting(workspaceId: string, meetingId: string): Promise<Meeting> {
    if (this.mode === 'fastapi') {
      const res = await fetch(`${this.apiBaseUrl}/workspaces/${workspaceId}/meetings/${meetingId}`);
      if (!res.ok) throw new Error('Failed to load meeting');
      const meeting = (await res.json()) as Meeting;
      return { ...meeting, agendaItems: meeting.agendaItems ?? [], actions: meeting.actions ?? [] };
    }
    const store = loadMeetingStore();
    const meeting = store.meetings.find(
      (item) => item.id === meetingId && item.workspaceId === workspaceId,
    );
    if (!meeting) throw new Error('Meeting not found');
    return {
      ...meeting,
      agendaItems: meeting.agendaItems ?? [],
      actions: store.actions.filter((action) => action.meetingId === meeting.id),
    };
  }

  public async createMeeting(workspaceId: string, meeting: NewMeeting): Promise<Meeting> {
    if (this.mode === 'fastapi') {
      const res = await fetch(`${this.apiBaseUrl}/workspaces/${workspaceId}/meetings`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(meeting),
      });
      if (!res.ok) throw new Error('创建会议纪要失败。');
      return (await res.json()) as Meeting;
    }
    const store = loadMeetingStore();
    const now = new Date().toISOString();
    const created: Meeting = {
      ...meeting,
      id: `meeting_${Date.now().toString(36)}`,
      workspaceId,
      createdAt: now,
      updatedAt: now,
      agendaItems: [],
    };
    saveMeetingStore({ ...store, meetings: [created, ...store.meetings] });
    return created;
  }

  public async exportMeetingIcs(workspaceId: string, meetingId: string): Promise<string> {
    if (this.mode !== 'fastapi') {
      throw new Error('ICS export is only available through the FastAPI gateway.');
    }
    const res = await fetch(
      `${this.apiBaseUrl}/workspaces/${workspaceId}/meetings/${meetingId}/export.ics`,
    );
    if (!res.ok) throw new Error('Failed to export meeting invitation');
    return res.text();
  }

  public async exportMeetingActionItemsIcs(workspaceId: string, meetingId: string): Promise<string> {
    if (this.mode === 'fastapi') {
      const res = await fetch(
        `${this.apiBaseUrl}/workspaces/${workspaceId}/meetings/${meetingId}/export/action-items.ics`,
      );
      if (!res.ok) {
        let message = '导出会议行动项日历失败。';
        try {
          const payload = (await res.json()) as { detail?: unknown };
          if (typeof payload.detail === 'string') message = payload.detail;
        } catch {
          message = '导出会议行动项日历失败。';
        }
        throw new Error(message);
      }
      return res.text();
    }
    const meeting = await this.getMeeting(workspaceId, meetingId);
    return renderActionItemsIcs(meeting.actions ?? []);
  }

  public async updateMeeting(
    workspaceId: string,
    meetingId: string,
    edits: MeetingEdits,
  ): Promise<Meeting> {
    if (this.mode === 'fastapi') {
      const res = await fetch(`${this.apiBaseUrl}/workspaces/${workspaceId}/meetings/${meetingId}`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(edits),
      });
      if (!res.ok) throw new Error('保存会议纪要失败。');
      return (await res.json()) as Meeting;
    }
    const store = loadMeetingStore();
    const existing = store.meetings.find(
      (meeting) => meeting.id === meetingId && meeting.workspaceId === workspaceId,
    );
    if (!existing) throw new Error('Meeting not found');
    const updated = { ...existing, ...edits, updatedAt: new Date().toISOString() };
    saveMeetingStore({
      ...store,
      meetings: store.meetings.map((meeting) => meeting.id === meetingId ? updated : meeting),
    });
    return updated;
  }

  public async listMeetingAgendaItems(
    workspaceId: string,
    meetingId: string,
  ): Promise<MeetingAgendaItem[]> {
    if (this.mode === 'fastapi') {
      const response = await fetch(
        `${this.apiBaseUrl}/workspaces/${workspaceId}/meetings/${meetingId}/agenda-items`,
      );
      if (!response.ok) throw new Error('无法读取会议议程。');
      return (await response.json()) as MeetingAgendaItem[];
    }
    const meeting = await this.getMeeting(workspaceId, meetingId);
    return [...(meeting.agendaItems ?? [])].sort((left, right) => left.position - right.position);
  }

  public async createMeetingAgendaItem(
    workspaceId: string,
    meetingId: string,
    input: MeetingAgendaItemInput,
  ): Promise<MeetingAgendaItem> {
    if (this.mode === 'fastapi') {
      const response = await fetch(
        `${this.apiBaseUrl}/workspaces/${workspaceId}/meetings/${meetingId}/agenda-items`,
        {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(input),
        },
      );
      if (!response.ok) throw new Error('添加议题失败。');
      return (await response.json()) as MeetingAgendaItem;
    }

    const store = loadMeetingStore();
    const meeting = store.meetings.find(
      (item) => item.id === meetingId && item.workspaceId === workspaceId,
    );
    if (!meeting) throw new Error('未找到会议。');
    const members = loadLocalBundle().members;
    const owner = input.ownerId
      ? members.find((member) => member.id === input.ownerId && member.workspaceId === workspaceId)
      : null;
    if (input.ownerId && !owner) throw new Error('请选择当前空间内的负责人。');
    const agendaItems = meeting.agendaItems ?? [];
    const created: MeetingAgendaItem = {
      ...input,
      title: input.title.trim(),
      id: `agenda_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 7)}`,
      ownerName: owner?.name ?? null,
      position: agendaItems.length,
    };
    const updatedMeeting = { ...meeting, agendaItems: [...agendaItems, created], updatedAt: new Date().toISOString() };
    saveMeetingStore({
      ...store,
      meetings: store.meetings.map((item) => item.id === meetingId ? updatedMeeting : item),
    });
    return created;
  }

  public async updateMeetingAgendaItem(
    workspaceId: string,
    meetingId: string,
    agendaItemId: string,
    edits: MeetingAgendaItemInput,
  ): Promise<MeetingAgendaItem> {
    if (this.mode === 'fastapi') {
      const response = await fetch(
        `${this.apiBaseUrl}/workspaces/${workspaceId}/meetings/${meetingId}/agenda-items/${agendaItemId}`,
        {
          method: 'PUT',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(edits),
        },
      );
      if (!response.ok) throw new Error('保存议题失败。');
      return (await response.json()) as MeetingAgendaItem;
    }

    const store = loadMeetingStore();
    const meeting = store.meetings.find(
      (item) => item.id === meetingId && item.workspaceId === workspaceId,
    );
    const existing = meeting?.agendaItems?.find((item) => item.id === agendaItemId);
    if (!meeting || !existing) throw new Error('未找到议题。');
    const members = loadLocalBundle().members;
    const owner = edits.ownerId
      ? members.find((member) => member.id === edits.ownerId && member.workspaceId === workspaceId)
      : null;
    if (edits.ownerId && !owner) throw new Error('请选择当前空间内的负责人。');
    const updated: MeetingAgendaItem = {
      ...existing,
      ...edits,
      title: edits.title.trim(),
      ownerName: owner?.name ?? null,
    };
    const updatedMeeting = {
      ...meeting,
      agendaItems: meeting.agendaItems?.map((item) => item.id === agendaItemId ? updated : item),
      updatedAt: new Date().toISOString(),
    };
    saveMeetingStore({
      ...store,
      meetings: store.meetings.map((item) => item.id === meetingId ? updatedMeeting : item),
    });
    return updated;
  }

  public async deleteMeetingAgendaItem(
    workspaceId: string,
    meetingId: string,
    agendaItemId: string,
  ): Promise<void> {
    if (this.mode === 'fastapi') {
      const response = await fetch(
        `${this.apiBaseUrl}/workspaces/${workspaceId}/meetings/${meetingId}/agenda-items/${agendaItemId}`,
        { method: 'DELETE' },
      );
      if (!response.ok) throw new Error('删除议题失败。');
      return;
    }

    const store = loadMeetingStore();
    const meeting = store.meetings.find(
      (item) => item.id === meetingId && item.workspaceId === workspaceId,
    );
    if (!meeting) throw new Error('未找到会议。');
    const agendaItems = (meeting.agendaItems ?? [])
      .filter((item) => item.id !== agendaItemId)
      .map((item, position) => ({ ...item, position }));
    const updatedMeeting = { ...meeting, agendaItems, updatedAt: new Date().toISOString() };
    saveMeetingStore({
      ...store,
      meetings: store.meetings.map((item) => item.id === meetingId ? updatedMeeting : item),
    });
  }

  public async reorderMeetingAgendaItems(
    workspaceId: string,
    meetingId: string,
    itemIds: string[],
  ): Promise<void> {
    if (this.mode === 'fastapi') {
      const response = await fetch(
        `${this.apiBaseUrl}/workspaces/${workspaceId}/meetings/${meetingId}/agenda-items/reorder`,
        {
          method: 'PUT',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ itemIds }),
        },
      );
      if (!response.ok) throw new Error('更新议题顺序失败。');
      return;
    }

    const store = loadMeetingStore();
    const meeting = store.meetings.find(
      (item) => item.id === meetingId && item.workspaceId === workspaceId,
    );
    if (!meeting) throw new Error('未找到会议。');
    const currentItems = meeting.agendaItems ?? [];
    if (itemIds.length !== currentItems.length || new Set(itemIds).size !== currentItems.length) {
      throw new Error('议题顺序无效。');
    }
    const itemsById = new Map(currentItems.map((item) => [item.id, item]));
    const agendaItems = itemIds.map((id, position) => {
      const item = itemsById.get(id);
      if (!item) throw new Error('议题顺序无效。');
      return { ...item, position };
    });
    const updatedMeeting = { ...meeting, agendaItems, updatedAt: new Date().toISOString() };
    saveMeetingStore({
      ...store,
      meetings: store.meetings.map((item) => item.id === meetingId ? updatedMeeting : item),
    });
  }

  public async exportMeetingAgendaMarkdown(workspaceId: string, meetingId: string): Promise<string> {
    if (this.mode === 'fastapi') {
      const response = await fetch(
        `${this.apiBaseUrl}/workspaces/${workspaceId}/meetings/${meetingId}/export/agenda.md`,
      );
      if (!response.ok) throw new Error('导出会议议程失败。');
      return response.text();
    }
    const meeting = await this.getMeeting(workspaceId, meetingId);
    const agendaItems = await this.listMeetingAgendaItems(workspaceId, meetingId);
    return [
      `# ${meeting.title}`,
      '',
      `Date: ${meeting.meetingDate}`,
      '',
      '## Agenda',
      '',
      ...(agendaItems.length
        ? agendaItems.map((item) => {
          const owner = item.ownerName ? ` — ${item.ownerName}` : '';
          const duration = item.estimatedMinutes !== null ? ` (${item.estimatedMinutes} min)` : '';
          return `- ${item.title}${owner}${duration}`;
        })
        : ['暂无议题']),
      '',
    ].join('\n');
  }

  public async createMeetingAction(
    workspaceId: string,
    meetingId: string,
    action: NewMeetingAction,
  ): Promise<MeetingAction> {
    if (this.mode === 'fastapi') {
      const res = await fetch(
        `${this.apiBaseUrl}/workspaces/${workspaceId}/meetings/${meetingId}/actions`,
        {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(action),
        },
      );
      if (!res.ok) throw new Error('Failed to create meeting action');
      return (await res.json()) as MeetingAction;
    }
    const store = loadMeetingStore();
    const meeting = store.meetings.find(
      (item) => item.id === meetingId && item.workspaceId === workspaceId,
    );
    const assignee = loadLocalBundle().members.find(
      (member) => member.id === action.assigneeId && member.workspaceId === workspaceId,
    );
    if (!meeting || !assignee) throw new Error('Meeting or assignee not found');
    const now = new Date().toISOString();
    const created: MeetingAction = {
      id: `meeting_action_${Date.now().toString(36)}`,
      workspaceId,
      meetingId,
      title: action.title,
      assigneeId: action.assigneeId,
      assigneeName: assignee.name,
      dueDate: action.dueDate,
      sourcePassage: action.sourcePassage,
      status: 'open',
      createdAt: now,
      updatedAt: now,
      completedAt: null,
    };
    saveMeetingStore({ ...store, actions: [created, ...store.actions] });
    return created;
  }

  public async listMeetingActions(workspaceId: string, assigneeId?: string): Promise<MeetingAction[]> {
    if (this.mode === 'fastapi') {
      const query = assigneeId ? `?assigneeId=${encodeURIComponent(assigneeId)}` : '';
      const res = await fetch(`${this.apiBaseUrl}/workspaces/${workspaceId}/meeting-actions${query}`);
      if (!res.ok) throw new Error('Failed to load meeting actions');
      return (await res.json()) as MeetingAction[];
    }
    return loadMeetingStore().actions.filter(
      (action) => action.workspaceId === workspaceId && (!assigneeId || action.assigneeId === assigneeId),
    );
  }

  public async updateMeetingAction(
    workspaceId: string,
    actionId: string,
    actorId: string,
    status: MeetingAction['status'],
  ): Promise<MeetingAction> {
    if (this.mode === 'fastapi') {
      const res = await fetch(`${this.apiBaseUrl}/workspaces/${workspaceId}/meeting-actions/${actionId}`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ actorId, status }),
      });
      if (!res.ok) throw new Error('Failed to update meeting action');
      return (await res.json()) as MeetingAction;
    }
    const store = loadMeetingStore();
    const existing = store.actions.find(
      (action) => action.id === actionId && action.workspaceId === workspaceId,
    );
    if (!existing) throw new Error('Meeting action not found');
    if (existing.assigneeId !== actorId) {
      throw new Error('Only the assigned member can update this action');
    }
    const now = new Date().toISOString();
    const updated: MeetingAction = {
      ...existing,
      status,
      updatedAt: now,
      completedAt: status === 'completed' ? now : null,
    };
    saveMeetingStore({
      ...store,
      actions: store.actions.map((action) => action.id === actionId ? updated : action),
    });
    return updated;
  }

  public async exportMeetingMarkdown(workspaceId: string, meetingId: string): Promise<string> {
    if (this.mode === 'fastapi') {
      const res = await fetch(
        `${this.apiBaseUrl}/workspaces/${workspaceId}/meetings/${meetingId}/export.md`,
      );
      if (!res.ok) throw new Error('Failed to export meeting summary');
      return res.text();
    }
    const meeting = await this.getMeeting(workspaceId, meetingId);
    const actions = (await this.listMeetingActions(workspaceId)).filter(
      (action) => action.meetingId === meetingId,
    );
    const renderAction = (action: MeetingAction, checked: string) =>
      `- [${checked}] ${action.title} (Owner: ${action.assigneeName}, Due: ${action.dueDate})\n  Source: “${action.sourcePassage}”`;
    const outstanding = actions.filter((action) => action.status === 'open');
    const completed = actions.filter((action) => action.status === 'completed');
    return [
      `# ${meeting.title}`,
      `Date: ${meeting.meetingDate}`,
      '',
      meeting.notes,
      '',
      '## Outstanding actions',
      ...(outstanding.length ? outstanding.map((action) => renderAction(action, ' ')) : ['- None']),
      '',
      '## Completed actions',
      ...(completed.length ? completed.map((action) => renderAction(action, 'x')) : ['- None']),
      '',
    ].join('\n');
  }

  public async extractMeetingActions(
    workspaceId: string,
    meetingId: string,
  ): Promise<{ configured: boolean; message?: string; actions: MeetingActionSuggestion[] }> {
    if (this.mode !== 'fastapi') {
      return {
        configured: false,
        message: '离线模式未连接模型服务，请使用手工选句整理。',
        actions: [],
      };
    }
    const response = await fetch(
      `${this.apiBaseUrl}/workspaces/${workspaceId}/meetings/${meetingId}/extract-actions`,
      { method: 'POST' },
    );
    if (!response.ok) throw new Error('模型提取失败，请检查模型配置后重试。');
    return (await response.json()) as {
      configured: boolean;
      message?: string;
      actions: MeetingActionSuggestion[];
    };
  }

  public async createProjectTasks(
    workspaceId: string,
    meetingId: string,
    actorId: string,
    tasks: Array<Pick<ProjectTask, 'title' | 'assigneeId' | 'dueDate' | 'sourcePassage'>>,
  ): Promise<ProjectTask[]> {
    if (this.mode === 'fastapi') {
      const response = await fetch(
        `${this.apiBaseUrl}/workspaces/${workspaceId}/meetings/${meetingId}/tasks`,
        {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ actorId, tasks }),
        },
      );
      if (!response.ok) {
        const rawDetail = await response.text();
        let detail = '创建项目任务失败。';
        try {
          const body = JSON.parse(rawDetail) as { detail?: unknown };
          if (typeof body.detail === 'string') detail = body.detail;
        } catch {
          // Keep the concise Chinese fallback for a non-JSON error response.
        }
        throw new Error(detail);
      }
      const result = (await response.json()) as { created: ProjectTask[] };
      return result.created;
    }

    const store = loadMeetingStore();
    const meeting = store.meetings.find(
      (item) => item.id === meetingId && item.workspaceId === workspaceId,
    );
    if (!meeting) throw new Error('未找到会议纪要。');
    const members = loadLocalBundle().members;
    const now = new Date().toISOString();
    const created = tasks.map((draft) => {
      if (!meeting.notes.includes(draft.sourcePassage)) {
        throw new Error('行动项原文必须来自已保存的会议纪要。');
      }
      const assignee = members.find(
        (member) => member.id === draft.assigneeId && member.workspaceId === workspaceId,
      );
      if (!assignee) throw new Error('请选择当前空间内的负责人。');
      return {
        ...draft,
        id: `task_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 7)}`,
        workspaceId,
        assigneeName: assignee.name,
        meetingId,
        meetingTitle: meeting.title,
        startDate: null,
        endDate: null,
        dependsOnTaskIds: [],
        status: 'open' as const,
        createdAt: now,
        updatedAt: now,
      };
    });
    saveMeetingStore({ ...store, projectTasks: [...created, ...(store.projectTasks ?? [])] });
    return created;
  }

  public async listProjectTasks(workspaceId: string, actorId = ''): Promise<ProjectTask[]> {
    if (this.mode === 'fastapi') {
      const query = actorId ? `?actorId=${encodeURIComponent(actorId)}` : '';
      const response = await fetch(`${this.apiBaseUrl}/workspaces/${workspaceId}/tasks${query}`);
      if (!response.ok) throw new Error('无法读取项目任务。');
      return (await response.json()) as ProjectTask[];
    }
    const discussionStore = loadTaskDiscussionStore();
    return (loadMeetingStore().projectTasks ?? []).filter(
      (task) => task.workspaceId === workspaceId,
    ).map((task) => ({
      ...task,
      ...localTaskCounts(task, actorId, discussionStore),
    }));
  }

  public async listTaskComments(
    workspaceId: string,
    taskId: string,
    actorId: string,
  ): Promise<{ comments: TaskComment[]; unreadCount: number }> {
    if (this.mode === 'fastapi') {
      const response = await fetch(`${this.apiBaseUrl}/workspaces/${workspaceId}/tasks/${taskId}/comments?actorId=${encodeURIComponent(actorId)}`);
      if (!response.ok) throw new Error('无法读取任务评论。');
      return (await response.json()) as { comments: TaskComment[]; unreadCount: number };
    }

    const store = loadTaskDiscussionStore();
    const comments = store.comments
      .filter((comment) => comment.workspaceId === workspaceId && comment.taskId === taskId)
      .sort((left, right) => left.createdAt.localeCompare(right.createdAt) || left.id.localeCompare(right.id));
    const readKey = taskReadKey(workspaceId, actorId, taskId);
    const lastRead = store.readAt[readKey] ?? '';
    const unreadCount = comments.filter((comment) => comment.authorId !== actorId && comment.createdAt > lastRead).length;
    store.readAt[readKey] = new Date().toISOString();
    saveTaskDiscussionStore(store);
    return { comments, unreadCount };
  }

  public async createTaskComment(
    workspaceId: string,
    taskId: string,
    actorId: string,
    actorName: string,
    content: string,
  ): Promise<TaskComment> {
    const cleanedContent = content.trim();
    if (!cleanedContent) throw new Error('请填写评论内容。');
    if (this.mode === 'fastapi') {
      const response = await fetch(`${this.apiBaseUrl}/workspaces/${workspaceId}/tasks/${taskId}/comments`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ actorId, content: cleanedContent }),
      });
      if (!response.ok) throw new Error('发表评论失败。');
      return (await response.json()) as TaskComment;
    }

    const taskExists = (await this.listProjectTasks(workspaceId)).some((task) => task.id === taskId);
    if (!taskExists) throw new Error('找不到此项目任务。');
    const store = loadTaskDiscussionStore();
    const now = new Date().toISOString();
    const comment: TaskComment = {
      id: `comment_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 7)}`,
      workspaceId, taskId, authorId: actorId, authorName: actorName, content: cleanedContent,
      createdAt: now, updatedAt: now,
    };
    store.comments.push(comment);
    saveTaskDiscussionStore(store);
    return comment;
  }

  public async updateTaskComment(
    workspaceId: string,
    taskId: string,
    commentId: string,
    actorId: string,
    content: string,
  ): Promise<TaskComment> {
    const cleanedContent = content.trim();
    if (!cleanedContent) throw new Error('请填写评论内容。');
    if (this.mode === 'fastapi') {
      const response = await fetch(`${this.apiBaseUrl}/workspaces/${workspaceId}/tasks/${taskId}/comments/${commentId}`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ actorId, content: cleanedContent }),
      });
      if (!response.ok) throw new Error('编辑评论失败。');
      return (await response.json()) as TaskComment;
    }

    const store = loadTaskDiscussionStore();
    const index = store.comments.findIndex((comment) => comment.id === commentId && comment.taskId === taskId && comment.workspaceId === workspaceId);
    if (index < 0) throw new Error('找不到此评论。');
    if (store.comments[index].authorId !== actorId) throw new Error('只能编辑自己发表的评论。');
    const updated = { ...store.comments[index], content: cleanedContent, updatedAt: new Date().toISOString() };
    store.comments[index] = updated;
    saveTaskDiscussionStore(store);
    return updated;
  }

  public async deleteTaskComment(workspaceId: string, taskId: string, commentId: string, actorId: string): Promise<void> {
    if (this.mode === 'fastapi') {
      const response = await fetch(`${this.apiBaseUrl}/workspaces/${workspaceId}/tasks/${taskId}/comments/${commentId}`, {
        method: 'DELETE',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ actorId }),
      });
      if (!response.ok) throw new Error('删除评论失败。');
      return;
    }

    const store = loadTaskDiscussionStore();
    const comment = store.comments.find((item) => item.id === commentId && item.taskId === taskId && item.workspaceId === workspaceId);
    if (!comment) throw new Error('找不到此评论。');
    if (comment.authorId !== actorId) throw new Error('只能删除自己发表的评论。');
    store.comments = store.comments.filter((item) => item.id !== commentId);
    saveTaskDiscussionStore(store);
  }

  public async listTaskAttachments(workspaceId: string, taskId: string): Promise<TaskAttachment[]> {
    if (this.mode === 'fastapi') {
      const response = await fetch(`${this.apiBaseUrl}/workspaces/${workspaceId}/tasks/${taskId}/attachments`);
      if (!response.ok) throw new Error('无法读取任务附件。');
      return (await response.json()) as TaskAttachment[];
    }

    return loadTaskDiscussionStore().attachments
      .filter((attachment) => attachment.workspaceId === workspaceId && attachment.taskId === taskId)
      .sort((left, right) => left.createdAt.localeCompare(right.createdAt))
      .map(({ dataUrl, ...attachment }) => ({ ...attachment, downloadUrl: dataUrl }));
  }

  public async uploadTaskAttachment(
    workspaceId: string,
    taskId: string,
    uploaderId: string,
    uploaderName: string,
    file: File,
  ): Promise<TaskAttachment> {
    if (this.mode === 'fastapi') {
      const formData = new FormData();
      formData.set('file', file);
      formData.set('uploaderId', uploaderId);
      const response = await fetch(`${this.apiBaseUrl}/workspaces/${workspaceId}/tasks/${taskId}/attachments`, {
        method: 'POST',
        body: formData,
      });
      if (!response.ok) throw new Error('上传附件失败。');
      return (await response.json()) as TaskAttachment;
    }

    const taskExists = (await this.listProjectTasks(workspaceId)).some((task) => task.id === taskId);
    if (!taskExists) throw new Error('找不到此项目任务。');
    const dataUrl = await new Promise<string>((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => typeof reader.result === 'string' ? resolve(reader.result) : reject(new Error('无法读取附件文件。'));
      reader.onerror = () => reject(new Error('无法读取附件文件。'));
      reader.readAsDataURL(file);
    });
    const store = loadTaskDiscussionStore();
    const attachment: TaskAttachment & { dataUrl: string } = {
      id: `attachment_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 7)}`,
      workspaceId,
      taskId,
      fileName: file.name,
      contentType: file.type || 'application/octet-stream',
      size: file.size,
      uploaderId,
      uploaderName,
      createdAt: new Date().toISOString(),
      downloadUrl: '',
      dataUrl,
    };
    store.attachments.push(attachment);
    saveTaskDiscussionStore(store);
    const { dataUrl: savedDataUrl, ...result } = attachment;
    return { ...result, downloadUrl: savedDataUrl };
  }

  public async deleteTaskAttachment(workspaceId: string, taskId: string, attachmentId: string, actorId: string): Promise<void> {
    if (this.mode === 'fastapi') {
      const response = await fetch(`${this.apiBaseUrl}/workspaces/${workspaceId}/tasks/${taskId}/attachments/${attachmentId}?uploaderId=${encodeURIComponent(actorId)}`, {
        method: 'DELETE',
      });
      if (!response.ok) throw new Error('删除附件失败。');
      return;
    }

    const store = loadTaskDiscussionStore();
    const attachment = store.attachments.find((item) => item.id === attachmentId && item.taskId === taskId && item.workspaceId === workspaceId);
    if (!attachment) throw new Error('找不到此附件。');
    if (attachment.uploaderId !== actorId) throw new Error('只能删除自己上传的附件。');
    store.attachments = store.attachments.filter((item) => item.id !== attachmentId);
    saveTaskDiscussionStore(store);
  }

  public async listProjectChecklistTemplates(workspaceId: string): Promise<ProjectChecklistTemplate[]> {
    if (this.mode === 'fastapi') {
      const response = await fetch(`${this.apiBaseUrl}/workspaces/${workspaceId}/project-checklist-templates`);
      if (!response.ok) throw new Error('无法读取任务清单模板。');
      return (await response.json()) as ProjectChecklistTemplate[];
    }
    return loadProjectChecklistTemplates().items
      .filter((template) => template.workspaceId === workspaceId)
      .map((template) => ({ ...template, taskCount: template.tasks?.length ?? template.taskCount ?? 0 }));
  }

  public async saveProjectChecklistTemplate(
    workspaceId: string,
    actorId: string,
    name: string,
    projectId: string,
    taskIds: string[],
  ): Promise<ProjectChecklistTemplate> {
    if (!name.trim() || !taskIds.length) throw new Error('请填写模板名称并至少选择一项任务。');
    if (this.mode === 'fastapi') {
      const response = await fetch(`${this.apiBaseUrl}/workspaces/${workspaceId}/project-checklist-templates`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ actorId, name: name.trim(), projectId, taskIds }),
      });
      if (!response.ok) {
        const rawDetail = await response.text();
        let detail = '保存任务清单模板失败。';
        try {
          const body = JSON.parse(rawDetail) as { detail?: unknown };
          if (typeof body.detail === 'string') detail = body.detail;
        } catch {
          // Keep the concise Chinese fallback for a non-JSON error response.
        }
        throw new Error(detail);
      }
      return (await response.json()) as ProjectChecklistTemplate;
    }

    if (taskIds.length !== new Set(taskIds).size) throw new Error('请勿重复选择同一项任务。');

    const meeting = await this.getMeeting(workspaceId, projectId);
    const selectedTasks = (await this.listProjectTasks(workspaceId))
      .filter((task) => task.meetingId === projectId && taskIds.includes(task.id))
      .sort((left, right) =>
        (left.taskOrder ?? 0) - (right.taskOrder ?? 0) ||
        left.createdAt.localeCompare(right.createdAt) ||
        left.id.localeCompare(right.id),
      );
    if (selectedTasks.length !== taskIds.length) throw new Error('所选任务必须全部属于来源项目。');
    const now = new Date().toISOString();
    const id = `project_checklist_template_${Date.now().toString(36)}`;
    const templateTaskIds = new Map(
      selectedTasks.map((task, index) => [task.id, `${id}_task_${index + 1}`]),
    );
    const template: ProjectChecklistTemplate = {
      id,
      workspaceId,
      name: name.trim(),
      sourceProjectId: projectId,
      sourceProjectTitle: meeting.title,
      taskCount: selectedTasks.length,
      tasks: selectedTasks.map((task, index) => ({
        id: templateTaskIds.get(task.id)!,
        title: task.title,
        sourcePassage: task.sourcePassage,
        checklistItems: normalizeChecklistItems(task.checklistItems),
        assigneeId: '',
        assigneeName: '',
        dueDateOffsetDays: null,
        groupName: task.groupName ?? '',
        dependsOnTaskIds: (task.dependsOnTaskIds ?? [])
          .map((taskId) => templateTaskIds.get(taskId))
          .filter((taskId): taskId is string => Boolean(taskId)),
        taskOrder: index + 1,
      })),
      createdAt: now,
      updatedAt: now,
    };
    const store = loadProjectChecklistTemplates();
    saveProjectChecklistTemplates({ items: [template, ...store.items] });
    return template;
  }

  public async updateProjectChecklistTemplate(
    workspaceId: string,
    actorId: string,
    templateId: string,
    name: string,
    tasks: ProjectChecklistTemplateDraftTask[],
  ): Promise<ProjectChecklistTemplate> {
    const normalizedTasks = tasks.map((task, index) => ({
      ...task,
      id: task.id ?? '',
      taskOrder: task.taskOrder ?? index + 1,
    }));
    if (!name.trim() || !normalizedTasks.length || normalizedTasks.some((task) => !task.id || !task.title.trim())) {
      throw new Error('请填写模板名称，并为每项任务填写名称。');
    }
    if (this.mode === 'fastapi') {
      const response = await fetch(`${this.apiBaseUrl}/workspaces/${workspaceId}/project-checklist-templates/${templateId}`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ actorId, name: name.trim(), tasks: normalizedTasks }),
      });
      if (!response.ok) {
        const rawDetail = await response.text();
        let detail = '保存任务清单模板失败。';
        try {
          const body = JSON.parse(rawDetail) as { detail?: unknown };
          if (typeof body.detail === 'string') detail = body.detail;
        } catch {
          // Keep the concise Chinese fallback for a non-JSON error response.
        }
        throw new Error(detail);
      }
      return (await response.json()) as ProjectChecklistTemplate;
    }

    const store = loadProjectChecklistTemplates();
    const existing = store.items.find((template) => template.id === templateId && template.workspaceId === workspaceId);
    if (!existing) throw new Error('未找到任务清单模板。');
    const updated: ProjectChecklistTemplate = {
      ...existing,
      name: name.trim(),
      taskCount: normalizedTasks.length,
      tasks: normalizedTasks.map((task) => {
        const previous = existing.tasks?.find((candidate) => (candidate.id ?? candidate.templateTaskId) === task.id);
        return {
          ...previous,
          ...task,
          checklistItems: [...task.checklistItems],
        };
      }),
      updatedAt: new Date().toISOString(),
    };
    saveProjectChecklistTemplates({
      items: store.items.map((template) => template.id === templateId ? updated : template),
    });
    return updated;
  }

  public async copyProjectChecklistTemplate(
    workspaceId: string,
    actorId: string,
    templateId: string,
    name?: string,
  ): Promise<ProjectChecklistTemplate> {
    if (this.mode === 'fastapi') {
      const response = await fetch(`${this.apiBaseUrl}/workspaces/${workspaceId}/project-checklist-templates/${templateId}/copy`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ actorId, name }),
      });
      if (!response.ok) {
        const rawDetail = await response.text();
        let detail = '复制任务清单模板失败。';
        try {
          const body = JSON.parse(rawDetail) as { detail?: unknown };
          if (typeof body.detail === 'string') detail = body.detail;
        } catch {
          // Keep the concise Chinese fallback for a non-JSON error response.
        }
        throw new Error(detail);
      }
      return (await response.json()) as ProjectChecklistTemplate;
    }

    const original = loadProjectChecklistTemplates().items.find(
      (template) => template.id === templateId && template.workspaceId === workspaceId,
    );
    if (!original) throw new Error('未找到任务清单模板。');
    const now = new Date().toISOString();
    const id = `project_checklist_template_${Date.now().toString(36)}`;
    const copy: ProjectChecklistTemplate = {
      ...original,
      id,
      name: name?.trim() || `${original.name}（副本）`,
      taskCount: original.tasks?.length ?? original.taskCount ?? 0,
      tasks: original.tasks?.map((task, index) => ({
        ...task,
        id: `${id}_task_${index + 1}`,
        checklistItems: [...task.checklistItems],
      })),
      createdAt: now,
      updatedAt: now,
    };
    const store = loadProjectChecklistTemplates();
    saveProjectChecklistTemplates({ items: [copy, ...store.items] });
    return copy;
  }

  public async deleteProjectChecklistTemplate(
    workspaceId: string,
    actorId: string,
    templateId: string,
  ): Promise<void> {
    if (this.mode === 'fastapi') {
      const response = await fetch(`${this.apiBaseUrl}/workspaces/${workspaceId}/project-checklist-templates/${templateId}`, {
        method: 'DELETE',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ actorId }),
      });
      if (!response.ok) {
        const rawDetail = await response.text();
        let detail = '删除任务清单模板失败。';
        try {
          const body = JSON.parse(rawDetail) as { detail?: unknown };
          if (typeof body.detail === 'string') detail = body.detail;
        } catch {
          // Keep the concise Chinese fallback for a non-JSON error response.
        }
        throw new Error(detail);
      }
      return;
    }

    const store = loadProjectChecklistTemplates();
    const items = store.items.filter((template) => template.id !== templateId || template.workspaceId !== workspaceId);
    if (items.length === store.items.length) throw new Error('未找到任务清单模板。');
    saveProjectChecklistTemplates({ items });
  }

  public async previewProjectChecklistTemplate(
    workspaceId: string,
    templateId: string,
    actorId: string,
    projectStartDate: string,
    tasks?: ProjectChecklistTemplateDraftTask[],
  ): Promise<ProjectChecklistTemplatePreview> {
    const template = (await this.listProjectChecklistTemplates(workspaceId)).find((item) => item.id === templateId);
    if (!template) throw new Error('未找到任务清单模板。');
    const initialTasks = tasks ?? (template.tasks ?? []).map((task) => ({
      id: task.id,
      title: task.title,
      sourcePassage: task.sourcePassage,
      checklistItems: [...task.checklistItems],
      assigneeId: task.assigneeId,
      dueDateOffsetDays: task.dueDateOffsetDays,
      taskOrder: task.taskOrder,
    }));
    if (this.mode === 'fastapi') {
      const response = await fetch(`${this.apiBaseUrl}/workspaces/${workspaceId}/project-checklist-templates/${templateId}/preview`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ actorId, projectStartDate, tasks: initialTasks }),
      });
      if (!response.ok) {
        const rawDetail = await response.text();
        let detail = '生成任务清单预览失败。';
        try {
          const body = JSON.parse(rawDetail) as { detail?: unknown };
          if (typeof body.detail === 'string') detail = body.detail;
        } catch {
          // Keep the concise Chinese fallback for a non-JSON error response.
        }
        throw new Error(detail);
      }
      return (await response.json()) as ProjectChecklistTemplatePreview;
    }

    const members = loadLocalBundle().members.filter((member) => member.workspaceId === workspaceId);
    const previewTasks = prepareProjectChecklistTemplateTasks(template, initialTasks, projectStartDate, members);
    return {
      template: {
        id: template.id,
        name: template.name,
        sourceProjectId: template.sourceProjectId,
        sourceProjectTitle: template.sourceProjectTitle,
      },
      tasks: previewTasks,
    };
  }

  public async applyProjectChecklistTemplate(
    workspaceId: string,
    actorId: string,
    projectId: string,
    templateId: string,
    projectStartDate: string,
    tasks: ProjectChecklistTemplateDraftTask[],
  ): Promise<ProjectTask[]> {
    if (this.mode === 'fastapi') {
      const response = await fetch(`${this.apiBaseUrl}/workspaces/${workspaceId}/project-checklist-templates/${templateId}/apply`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ actorId, projectId, projectStartDate, tasks }),
      });
      if (!response.ok) {
        const rawDetail = await response.text();
        let detail = '套用任务清单模板失败。';
        try {
          const body = JSON.parse(rawDetail) as { detail?: unknown };
          if (typeof body.detail === 'string') detail = body.detail;
        } catch {
          // Keep the concise Chinese fallback for a non-JSON error response.
        }
        throw new Error(detail);
      }
      const result = (await response.json()) as { created: ProjectTask[] };
      return result.created;
    }

    const template = (await this.listProjectChecklistTemplates(workspaceId)).find((item) => item.id === templateId);
    if (!template) throw new Error('未找到任务清单模板。');
    const meeting = await this.getMeeting(workspaceId, projectId);
    const members = loadLocalBundle().members.filter((member) => member.workspaceId === workspaceId);
    const preparedTasks = prepareProjectChecklistTemplateTasks(template, tasks, projectStartDate, members);
    const now = new Date().toISOString();
    const createdTaskIds = new Map(
      preparedTasks.map((task) => [task.id ?? '', `task_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 7)}`]),
    );
    const meetingTasks = (await this.listProjectTasks(workspaceId)).filter((task) => task.meetingId === projectId);
    const currentOrder = Math.max(0, ...meetingTasks.map((task) => task.taskOrder ?? 0));
    const created = preparedTasks.map((task, index) => {
      return {
        id: createdTaskIds.get(task.id ?? '')!,
        workspaceId,
        meetingId: projectId,
        meetingTitle: meeting.title,
        title: task.title,
        assigneeId: task.assigneeId,
        assigneeName: task.assigneeName ?? '',
        dueDate: task.dueDate ?? '',
        startDate: null,
        endDate: null,
        sourcePassage: task.sourcePassage,
        checklistItems: [...task.checklistItems],
        taskOrder: currentOrder + index + 1,
        dependsOnTaskIds: (task.dependsOnTaskIds ?? [])
          .map((taskId) => createdTaskIds.get(taskId))
          .filter((taskId): taskId is string => Boolean(taskId)),
        groupName: task.groupName ?? '',
        status: 'open' as const,
        createdAt: now,
        updatedAt: now,
      };
    });
    const store = loadMeetingStore();
    saveMeetingStore({ ...store, projectTasks: [...created, ...(store.projectTasks ?? [])] });
    return created;
  }

  public async updateProjectTask(
    workspaceId: string,
    taskId: string,
    actorId: string,
    edits: ProjectTaskEdits,
  ): Promise<ProjectTask> {
    if (edits.dueDate !== undefined && !isValidTimeEntryDate(edits.dueDate)) {
      throw new Error('请选择有效的截止日期。');
    }
    if (this.mode === 'fastapi') {
      const response = await fetch(`${this.apiBaseUrl}/workspaces/${workspaceId}/tasks/${taskId}`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ actorId, ...edits }),
      });
      if (!response.ok) {
        const rawDetail = await response.text();
        let detail = '保存任务失败。';
        try {
          const body = JSON.parse(rawDetail) as { detail?: unknown };
          if (typeof body.detail === 'string') detail = body.detail;
        } catch {
          // Keep the concise Chinese fallback for a non-JSON error response.
        }
        throw new Error(detail);
      }
      return (await response.json()) as ProjectTask;
    }

    const store = loadMeetingStore();
    const existing = (store.projectTasks ?? []).find((task) => task.id === taskId && task.workspaceId === workspaceId);
    if (!existing) throw new Error('未找到当前项目任务。');
    const bundle = loadLocalBundle();
    const actor = bundle.members.find((member) => member.id === actorId && member.workspaceId === workspaceId);
    const isAssigned = existing.assigneeId === actorId;
    const canEdit = isAssigned || actor?.roleIds.some((roleId) => {
      const role = bundle.roles.find((item) => item.id === roleId && item.workspaceId === workspaceId);
      return role?.permissions.includes('schema:edit') || role?.permissions.includes('org:admin');
    });
    if (!canEdit) throw new Error('当前成员没有编辑此任务的权限。');
    const assignee = edits.assigneeId
      ? bundle.members.find((member) => member.id === edits.assigneeId && member.workspaceId === workspaceId)
      : undefined;
    if (edits.assigneeId && !assignee) {
      throw new Error('请选择当前空间内的负责人。');
    }
    if (edits.dependsOnTaskIds) {
      const dependencies = edits.dependsOnTaskIds;
      if (new Set(dependencies).size !== dependencies.length) throw new Error('前置任务不能重复选择。');
      const projectTasks = store.projectTasks ?? [];
      const projectTaskById = new Map(projectTasks.map((task) => [task.id, task]));
      for (const dependencyId of dependencies) {
        const dependency = projectTaskById.get(dependencyId);
        if (!dependency || dependency.meetingId !== existing.meetingId || dependencyId === taskId) {
          throw new Error('前置任务必须是同一项目中的其他任务。');
        }
      }
      const candidateTasks = projectTasks.map((task) => task.id === taskId
        ? { ...task, dependsOnTaskIds: dependencies }
        : task);
      const candidateById = new Map(candidateTasks.map((task) => [task.id, task]));
      const visiting = new Set<string>();
      const visited = new Set<string>();
      const hasCycle = (id: string): boolean => {
        if (visiting.has(id)) return true;
        if (visited.has(id)) return false;
        visiting.add(id);
        const cycleFound = (candidateById.get(id)?.dependsOnTaskIds ?? []).some((dependencyId) => hasCycle(dependencyId));
        visiting.delete(id);
        visited.add(id);
        return cycleFound;
      };
      if (candidateTasks.some((task) => hasCycle(task.id))) throw new Error('任务前置关系不能形成循环。');
    }
    const updated: ProjectTask = {
      ...existing,
      ...edits,
      dueDate: edits.dueDate ?? existing.dueDate,
      ...(assignee ? { assigneeName: assignee.name } : {}),
      updatedAt: new Date().toISOString(),
    };
    saveMeetingStore({ ...store, projectTasks: (store.projectTasks ?? []).map((task) => task.id === taskId ? updated : task) });
    return updated;
  }

  public async updateProjectTaskSchedule(
    workspaceId: string,
    taskId: string,
    actorId: string,
    startDate: string | null,
    endDate: string | null,
  ): Promise<ProjectTask> {
    if (Boolean(startDate) !== Boolean(endDate)) {
      throw new Error('请同时填写开始日期和结束日期，或同时清空。');
    }
    if (startDate && endDate && startDate > endDate) {
      throw new Error('结束日期不能早于开始日期。');
    }
    if (this.mode === 'fastapi') {
      const response = await fetch(`${this.apiBaseUrl}/workspaces/${workspaceId}/tasks/${taskId}`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ actorId, startDate, endDate }),
      });
      if (!response.ok) {
        const rawDetail = await response.text();
        let detail = '保存任务排期失败。';
        try {
          const body = JSON.parse(rawDetail) as { detail?: unknown };
          if (typeof body.detail === 'string') detail = body.detail;
        } catch {
          // Keep the concise Chinese fallback for a non-JSON error response.
        }
        throw new Error(detail);
      }
      return (await response.json()) as ProjectTask;
    }

    const bundle = loadLocalBundle();
    const actor = bundle.members.find(
      (member) => member.id === actorId && member.workspaceId === workspaceId,
    );
    const canEdit = actor?.roleIds.some((roleId) => {
      const role = bundle.roles.find((item) => item.id === roleId && item.workspaceId === workspaceId);
      return role?.permissions.includes('schema:edit') || role?.permissions.includes('org:admin');
    });
    if (!canEdit) throw new Error('当前成员没有编辑任务排期的权限。');

    const store = loadMeetingStore();
    const existing = (store.projectTasks ?? []).find(
      (task) => task.id === taskId && task.workspaceId === workspaceId,
    );
    if (!existing) throw new Error('未找到当前项目任务。');
    const updated: ProjectTask = {
      ...existing,
      startDate,
      endDate,
      updatedAt: new Date().toISOString(),
    };
    saveMeetingStore({
      ...store,
      projectTasks: (store.projectTasks ?? []).map((task) => task.id === taskId ? updated : task),
    });
    return updated;
  }

  public async saveFormSchema(workspaceId: string, schema: FormSchema): Promise<FormSchema> {
    if (this.mode === 'fastapi') {
      const res = await fetch(`${this.apiBaseUrl}/workspaces/${workspaceId}/schemas`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(schema),
      });
      if (!res.ok) throw new Error('Failed to save schema on backend');
      return (await res.json()) as FormSchema;
    }

    compileForm(schema);
    const bundle = loadLocalBundle();
    const idx = bundle.schemas.findIndex(
      (s) => s.id === schema.id && s.workspaceId === workspaceId,
    );
    const nextSchema: FormSchema = {
      ...structuredClone(schema),
      workspaceId,
      version: idx >= 0 ? bundle.schemas[idx].version + 1 : 1,
      updatedAt: new Date().toISOString(),
    };

    const nextSchemas =
      idx >= 0
        ? bundle.schemas.map((s, i) => (i === idx ? nextSchema : s))
        : [...bundle.schemas, nextSchema];

    const history = await this.schemaVersions(workspaceId, schema.id);
    const all = JSON.parse(localStorage.getItem(HISTORY_KEY) ?? '{}') as Record<string, FormSchema[]>;
    all[JSON.stringify([workspaceId, schema.id])] = [nextSchema, ...history];
    localStorage.setItem(HISTORY_KEY, JSON.stringify(all));
    saveLocalBundle({ ...bundle, schemas: nextSchemas });
    return nextSchema;
  }

  public async compilePolicy(workspaceId: string, text: string) {
    if (this.mode === 'fastapi') {
      const response = await fetch(`${this.apiBaseUrl}/workspaces/${workspaceId}/compile-policy`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ text }),
      });
      if (!response.ok) throw new Error(await response.text());
      return response.json() as Promise<ReturnType<typeof import('../engine/nlCompiler').compilePolicy>>;
    }
    const { compilePolicy } = await import('../engine/nlCompiler');
    return compilePolicy(text, workspaceId);
  }

  public async schemaVersions(workspaceId: string, schemaId: string): Promise<FormSchema[]> {
    if (this.mode === 'fastapi') {
      const res = await fetch(`${this.apiBaseUrl}/workspaces/${workspaceId}/schemas/${schemaId}/versions`);
      if (!res.ok) throw new Error('Could not load schema history');
      return ((await res.json()) as {schema: FormSchema}[]).map((item) => item.schema);
    }
    const history = JSON.parse(localStorage.getItem(HISTORY_KEY) ?? '{}') as Record<string, FormSchema[]>;
    return history[JSON.stringify([workspaceId, schemaId])] ??
      loadLocalBundle().schemas.filter((s) => s.id === schemaId && s.workspaceId === workspaceId);
  }

  public async rollbackSchema(workspaceId: string, schemaId: string, version: number): Promise<FormSchema> {
    const previous = (await this.schemaVersions(workspaceId, schemaId)).find((s) => s.version === version);
    if (!previous) throw new Error('Schema version not found');
    return this.saveFormSchema(workspaceId, previous);
  }

  public async saveWorkflow(
    workspaceId: string,
    workflow: WorkflowDefinition,
  ): Promise<WorkflowDefinition> {
    if (this.mode === 'fastapi') {
      const res = await fetch(`${this.apiBaseUrl}/workspaces/${workspaceId}/workflows`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(workflow),
      });
      if (!res.ok) throw new Error('Failed to save workflow on backend');
      return (await res.json()) as WorkflowDefinition;
    }

    const errors = verifyWorkflow(workflow);
    if (errors.length) throw new Error(errors.join('\n'));
    const bundle = loadLocalBundle();
    if (workflow.nodes.some((n) => n.assigneeIds?.some((id) =>
      !bundle.members.some((m) => m.id === id && m.workspaceId === workspaceId))))
      throw new Error('Workflow contains an assignee outside this workspace');
    const idx = bundle.workflows.findIndex(
      (w) => w.id === workflow.id && w.workspaceId === workspaceId,
    );
    const nextWf: WorkflowDefinition = {
      ...structuredClone(workflow),
      workspaceId,
      version: idx >= 0 ? bundle.workflows[idx].version + 1 : 1,
    };
    const nextWorkflows =
      idx >= 0
        ? bundle.workflows.map((w, i) => (i === idx ? nextWf : w))
        : [...bundle.workflows, nextWf];
    saveLocalBundle({ ...bundle, workflows: nextWorkflows });
    return nextWf;
  }

  public async submitTicket(params: {
    workspaceId: string;
    formSchemaId: string;
    workflowId: string;
    applicantId: string;
    title: string;
    values: FormValues;
  }): Promise<WorkflowTicket> {
    if (this.mode === 'fastapi') {
      const res = await fetch(`${this.apiBaseUrl}/workspaces/${params.workspaceId}/tickets`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(params),
      });
      if (!res.ok) {
        const detail = await res.text();
        throw new Error(`Submit ticket failed: ${detail}`);
      }
      return (await res.json()) as WorkflowTicket;
    }

    const bundle = loadLocalBundle();
    const schema = bundle.schemas.find(
      (s) => s.id === params.formSchemaId && s.workspaceId === params.workspaceId,
    );
    const workflow = bundle.workflows.find(
      (w) => w.id === params.workflowId && w.workspaceId === params.workspaceId,
    );
    const applicant = bundle.members.find(
      (m) => m.id === params.applicantId && m.workspaceId === params.workspaceId,
    );

    if (!schema || !workflow || workflow.formSchemaId !== schema.id || !applicant) {
      throw new Error('Invalid form schema, workflow, or applicant for workspace');
    }

    const evalSnapshot = evaluateFormSchema(schema, params.values);
    if (!evalSnapshot.valid) {
      throw new Error(evalSnapshot.errors.map((e) => e.message).join('；'));
    }

    const created = createWorkflowTicket({
      workspaceId: params.workspaceId,
      formSchemaId: schema.id,
      formVersion: schema.version,
      workflow,
      title: params.title,
      applicant,
      values: evalSnapshot.evaluatedValues,
    });

    saveLocalBundle({
      ...bundle,
      tickets: [created, ...bundle.tickets],
    });
    return created;
  }

  public async actOnTicket(params: {
    workspaceId: string;
    ticketId: string;
    actorId: string;
    action: 'approve' | 'reject' | 'return_to_node' | 'delegate' | 'resubmit' | 'withdraw' | 'add_approver' | 'cc';
    comment: string;
    targetNodeId?: string;
    delegateToId?: string;
    updatedValues?: FormValues;
  }): Promise<WorkflowTicket> {
    if (this.mode === 'fastapi') {
      const res = await fetch(
        `${this.apiBaseUrl}/workspaces/${params.workspaceId}/tickets/${params.ticketId}/actions`,
        {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(params),
        },
      );
      if (!res.ok) {
        const detail = await res.text();
        throw new Error(`Ticket transition failed: ${detail}`);
      }
      return (await res.json()) as WorkflowTicket;
    }

    const bundle = loadLocalBundle();
    const ticket = bundle.tickets.find(
      (t) => t.id === params.ticketId && t.workspaceId === params.workspaceId,
    );
    if (!ticket) throw new Error('Ticket not found in current workspace');

    const workflow = ticket.workflowSnapshot ?? bundle.workflows.find((w) => w.id === ticket.workflowId && w.workspaceId === params.workspaceId);
    const actor = bundle.members.find(
      (m) => m.id === params.actorId && m.workspaceId === params.workspaceId,
    );
    if (!workflow || !actor) throw new Error('Workflow or actor not found');

    const delegateTo = params.delegateToId
      ? bundle.members.find(
          (m) => m.id === params.delegateToId && m.workspaceId === params.workspaceId,
        )
      : undefined;

    let updatedValues = params.updatedValues;
    if (updatedValues && params.action === 'resubmit') {
      const schema = (await this.schemaVersions(params.workspaceId, ticket.formSchemaId))
        .find((item) => item.version === ticket.formVersion);
      if (!schema) throw new Error('Pinned form version unavailable');
      const evaluated = evaluateFormSchema(schema, updatedValues);
      if (!evaluated.valid) throw new Error(evaluated.errors.map((e) => e.message).join('; '));
      updatedValues = evaluated.evaluatedValues;
    }
    const updated = transitionWorkflowTicket({
      ticket,
      workflow,
      actor,
      action: params.action,
      comment: params.comment,
      targetNodeId: params.targetNodeId,
      delegateTo,
      updatedValues,
    });

    saveLocalBundle({
      ...bundle,
      tickets: bundle.tickets.map((t) => (t.id === updated.id ? updated : t)),
    });
    return updated;
  }

  public async getLeaveRequests(
    workspaceId: string,
    employeeId?: string,
    managerId?: string,
  ): Promise<LeaveRequest[]> {
    if (this.mode === 'fastapi') {
      const urls = [
        `${this.apiBaseUrl}/workspaces/${workspaceId}/leave-requests`,
        ...(employeeId ? [`${this.apiBaseUrl}/workspaces/${workspaceId}/leave-requests?employeeId=${encodeURIComponent(employeeId)}`] : []),
        ...(managerId ? [`${this.apiBaseUrl}/workspaces/${workspaceId}/leave-requests?managerId=${encodeURIComponent(managerId)}`] : []),
      ];
      const results = await Promise.all(urls.map(async (url) => {
        const res = await fetch(url);
        if (!res.ok) throw new Error('Failed to load leave requests');
        return await res.json() as LeaveRequest[];
      }));
      const requestsById = new Map<string, LeaveRequest>();
      for (const request of results.flat()) requestsById.set(request.id, request);
      return [...requestsById.values()]
        .sort((a, b) => b.createdAt.localeCompare(a.createdAt));
    }
    const requests = JSON.parse(localStorage.getItem(LEAVE_STORAGE_KEY) ?? '[]') as LeaveRequest[];
    const bundle = loadLocalBundle();
    const employeeById = new Map(bundle.members.map((member) => [member.id, member]));
    return requests.filter((request) => request.workspaceId === workspaceId && (
      request.status === 'approved' || request.employeeId === employeeId || Boolean(
        managerId && (
          request.assignedManagerId === managerId ||
          request.managerId === managerId ||
          (!request.assignedManagerId && employeeById.get(request.employeeId)?.managerId === managerId)
        ),
      )
    ))
      .sort((a, b) => b.createdAt.localeCompare(a.createdAt));
  }

  public async getPendingLeaveRequests(
    workspaceId: string,
    managerId: string,
    filters: PendingLeaveRequestFilters = {},
  ): Promise<LeaveRequest[]> {
    if (this.mode === 'fastapi') {
      const query = new URLSearchParams({ managerId });
      Object.entries(filters).forEach(([key, value]) => {
        if (value) query.set(key, value);
      });
      const res = await fetch(
        `${this.apiBaseUrl}/workspaces/${workspaceId}/leave-requests/pending?${query.toString()}`,
      );
      if (!res.ok) throw new Error('Failed to load pending leave requests');
      return (await res.json()) as LeaveRequest[];
    }

    const requests = JSON.parse(localStorage.getItem(LEAVE_STORAGE_KEY) ?? '[]') as LeaveRequest[];
    const bundle = loadLocalBundle();
    const members = bundle.members.filter((member) => member.workspaceId === workspaceId);
    const memberById = new Map(members.map((member) => [member.id, member]));
    if (filters.startDate) validateLeaveDates(filters.startDate, filters.startDate);
    if (filters.endDate) validateLeaveDates(filters.endDate, filters.endDate);
    if (filters.startDate && filters.endDate) validateLeaveDates(filters.startDate, filters.endDate);
    if (filters.departmentId && filters.teamId && filters.departmentId !== filters.teamId) {
      throw new Error('departmentId and teamId must match');
    }
    const filterDepartmentId = filters.departmentId || filters.teamId;
    if (filterDepartmentId && !bundle.departments.some((department) =>
      department.workspaceId === workspaceId && department.id === filterDepartmentId,
    )) {
      throw new Error(`Department '${filterDepartmentId}' not found in workspace '${workspaceId}'`);
    }
    if (filters.employeeId && !memberById.has(filters.employeeId)) {
      throw new Error(`Employee '${filters.employeeId}' does not belong to workspace '${workspaceId}'`);
    }
    const manager = memberById.get(managerId);
    if (!manager) {
      throw new Error(`Manager '${managerId}' does not belong to workspace '${workspaceId}'`);
    }
    const permissions = new Set(
      bundle.roles
        .filter((role) => role.workspaceId === workspaceId && manager?.roleIds.includes(role.id))
        .flatMap((role) => role.permissions),
    );
    if (!permissions.has('ticket:approve') && !permissions.has('org:admin')) {
      throw new Error(`Manager '${managerId}' lacks required permission 'ticket:approve'`);
    }
    const isOrgAdmin = permissions.has('org:admin');
    const reportIds = new Set(
      members.filter((member) => member.managerId === managerId).map((member) => member.id),
    );
    const approved = requests.filter(
      (request) => request.workspaceId === workspaceId && request.status === 'approved',
    );

    return requests
      .filter((request) => {
        if (request.workspaceId !== workspaceId || request.status !== 'pending') return false;
        if (isOrgAdmin) return true;
        return reportIds.has(request.employeeId);
      })
      .filter((request) =>
        (!filters.employeeId || request.employeeId === filters.employeeId) &&
        (!filterDepartmentId || request.departmentId === filterDepartmentId) &&
        (!filters.startDate || request.endDate >= filters.startDate) &&
        (!filters.endDate || request.startDate <= filters.endDate),
      )
      .map((request) => {
        const employee = memberById.get(request.employeeId);
        const assignedManagerId = request.assignedManagerId ?? employee?.managerId;
        const overlappingApproved = approved
          .filter((other) =>
            other.departmentId === request.departmentId &&
            other.startDate <= request.endDate &&
            other.endDate >= request.startDate,
          )
          .map((other) => ({
            ...other,
            overlapStartDate: request.startDate > other.startDate ? request.startDate : other.startDate,
            overlapEndDate: request.endDate < other.endDate ? request.endDate : other.endDate,
          }));
        return {
          ...request,
          assignedManagerId,
          assignedManagerName: assignedManagerId ? memberById.get(assignedManagerId)?.name : undefined,
          overlappingApproved,
        };
      })
      .sort((a, b) => b.createdAt.localeCompare(a.createdAt));
  }

  public async submitLeaveRequest(params: {
    workspaceId: string;
    employeeId: string;
    startDate: string;
    endDate: string;
    dayPart?: 'full' | 'am' | 'pm';
    note: string;
  }): Promise<LeaveRequest> {
    validateLeaveDates(params.startDate, params.endDate);
    const dayPart = params.dayPart ?? 'full';
    if (dayPart !== 'full' && params.startDate !== params.endDate) {
      throw new Error('Half-day leave must be requested for a single date.');
    }
    if (this.mode === 'fastapi') {
      const res = await fetch(`${this.apiBaseUrl}/workspaces/${params.workspaceId}/leave-requests`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(params),
      });
      if (!res.ok) throw new Error(await res.text());
      return (await res.json()) as LeaveRequest;
    }

    const bundle = loadLocalBundle();
    const employee = bundle.members.find((member) =>
      member.id === params.employeeId && member.workspaceId === params.workspaceId,
    );
    const roles = bundle.roles.filter((role) => role.workspaceId === params.workspaceId);
    const permissions = new Set(roles.filter((role) => employee?.roleIds.includes(role.id))
      .flatMap((role) => role.permissions));
    if (!employee || (!permissions.has('ticket:submit') && !permissions.has('org:admin'))) {
      throw new Error('Employee cannot submit leave requests in this workspace.');
    }
    const requests = JSON.parse(localStorage.getItem(LEAVE_STORAGE_KEY) ?? '[]') as LeaveRequest[];
    const now = new Date().toISOString();
    const created: LeaveRequest = {
      ...params,
      id: `leave_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 7)}`,
      employeeName: employee.name,
      departmentId: employee.departmentId,
      dayPart,
      assignedManagerId: employee.managerId,
      assignedManagerName: bundle.members.find((member) => member.id === employee.managerId)?.name,
      status: 'pending',
      createdAt: now,
      updatedAt: now,
    };
    localStorage.setItem(LEAVE_STORAGE_KEY, JSON.stringify([created, ...requests]));
    return created;
  }

  public async cancelLeaveRequest(params: {
    workspaceId: string;
    requestId: string;
    employeeId: string;
  }): Promise<LeaveRequest> {
    if (this.mode === 'fastapi') {
      const query = new URLSearchParams({ employeeId: params.employeeId });
      const res = await fetch(
        `${this.apiBaseUrl}/workspaces/${params.workspaceId}/leave-requests/${params.requestId}?${query}`,
        { method: 'DELETE' },
      );
      if (!res.ok) throw new Error(await res.text());
      return (await res.json()) as LeaveRequest;
    }

    const requests = JSON.parse(localStorage.getItem(LEAVE_STORAGE_KEY) ?? '[]') as LeaveRequest[];
    const request = requests.find((item) =>
      item.id === params.requestId && item.workspaceId === params.workspaceId,
    );
    if (!request || request.employeeId !== params.employeeId) {
      throw new Error('Leave request not found for this employee.');
    }
    const bundle = loadLocalBundle();
    const employee = bundle.members.find((member) =>
      member.id === params.employeeId && member.workspaceId === params.workspaceId,
    );
    const permissions = new Set(bundle.roles
      .filter((role) => role.workspaceId === params.workspaceId && employee?.roleIds.includes(role.id))
      .flatMap((role) => role.permissions));
    if (!employee || (!permissions.has('ticket:submit') && !permissions.has('org:admin'))) {
      throw new Error('Employee cannot cancel leave requests in this workspace.');
    }
    if (request.status !== 'pending' && request.status !== 'approved') {
      throw new Error('Only pending or approved leave requests can be cancelled.');
    }
    const updated: LeaveRequest = {
      ...request,
      status: 'cancelled',
      updatedAt: new Date().toISOString(),
    };
    localStorage.setItem(LEAVE_STORAGE_KEY, JSON.stringify(
      requests.map((item) => item.id === updated.id ? updated : item),
    ));
    return updated;
  }

  public async getLeaveAvailability(
    workspaceId: string,
    startDate: string,
    endDate: string,
  ): Promise<LeaveAvailability[]> {
    validateLeaveDates(startDate, endDate);
    if (this.mode === 'fastapi') {
      const query = new URLSearchParams({ startDate, endDate });
      const res = await fetch(`${this.apiBaseUrl}/workspaces/${workspaceId}/leave-availability?${query}`);
      if (!res.ok) throw new Error(await res.text());
      return (await res.json()) as LeaveAvailability[];
    }
    return (await this.getLeaveRequests(workspaceId))
      .filter((request) => request.status === 'approved' &&
        request.startDate <= endDate && request.endDate >= startDate)
      .map((request) => ({
        ...request,
        overlapStartDate: request.startDate > startDate ? request.startDate : startDate,
        overlapEndDate: request.endDate < endDate ? request.endDate : endDate,
      }));
  }

  public async exportLeaveAvailabilityCsv(
    workspaceId: string,
    startDate: string,
    endDate: string,
  ): Promise<string> {
    validateLeaveDates(startDate, endDate);
    if (this.mode === 'fastapi') {
      const query = new URLSearchParams({ startDate, endDate });
      const res = await fetch(`${this.apiBaseUrl}/workspaces/${workspaceId}/leave-availability.csv?${query}`);
      if (!res.ok) throw new Error(await res.text());
      return await res.text();
    }

    const requests = await this.getLeaveAvailability(workspaceId, startDate, endDate);
    const bundle = loadLocalBundle();
    const departmentNames = new Map(
      bundle.departments
        .filter((department) => department.workspaceId === workspaceId)
        .map((department) => [department.id, department.name]),
    );
    const escapeCsv = (value: unknown) => `"${String(value ?? '').replace(/"/g, '""')}"`;
    const rows = requests.map((request) => [
      request.employeeName,
      departmentNames.get(request.departmentId) ?? '',
      request.startDate,
      request.endDate,
      Math.round((Date.parse(`${request.endDate}T00:00:00Z`) - Date.parse(`${request.startDate}T00:00:00Z`)) / 86400000) + 1,
      request.overlapStartDate,
      request.overlapEndDate,
      request.status,
    ].map(escapeCsv).join(','));
    return ['employee,department,startDate,endDate,inclusiveDays,overlapStartDate,overlapEndDate,status', ...rows].join('\r\n');
  }

  public async exportLeaveCalendar(
    workspaceId: string,
    startDate: string,
    endDate: string,
    departmentId?: string,
  ): Promise<string> {
    validateLeaveDates(startDate, endDate);
    if (this.mode === 'fastapi') {
      const query = new URLSearchParams({ startDate, endDate });
      if (departmentId) query.set('departmentId', departmentId);
      const res = await fetch(`${this.apiBaseUrl}/workspaces/${workspaceId}/leave-availability.ics?${query}`);
      if (!res.ok) throw new Error(await res.text());
      return await res.text();
    }

    const requests = (await this.getLeaveRequests(workspaceId)).filter((request) =>
      request.status === 'approved' && request.startDate <= endDate && request.endDate >= startDate &&
      (!departmentId || request.departmentId === departmentId),
    );
    const escapeText = (value: string) => value
      .replace(/\\/g, '\\\\')
      .replace(/\r?\n/g, '\\n')
      .replace(/,/g, '\\,')
      .replace(/;/g, '\\;');
    const addOneDay = (value: string) => {
      const [year, month, day] = value.split('-').map(Number);
      const date = new Date(Date.UTC(year, month - 1, day + 1));
      return `${date.getUTCFullYear()}${String(date.getUTCMonth() + 1).padStart(2, '0')}${String(date.getUTCDate()).padStart(2, '0')}`;
    };
    const stamp = new Date().toISOString().replace(/[-:]/g, '').replace(/\.\d{3}/, '');
    const events = requests.map((request) => {
      const dayPart = request.dayPart ?? 'full';
      const partLabel = dayPart === 'am' ? '上午半天休假' : dayPart === 'pm' ? '下午半天休假' : '休假';
      return [
        'BEGIN:VEVENT',
        `UID:${request.id}@orgflow-studio`,
        `DTSTAMP:${stamp}`,
        `DTSTART;VALUE=DATE:${request.startDate.replace(/-/g, '')}`,
        `DTEND;VALUE=DATE:${addOneDay(request.endDate)}`,
        `SUMMARY:${escapeText(`${request.employeeName} ${partLabel}`)}`,
        ...(dayPart === 'full' ? [] : [`X-ORGFlow-DAYPART:${dayPart.toUpperCase()}`]),
        'END:VEVENT',
      ].join('\r\n');
    });
    return ['BEGIN:VCALENDAR', 'VERSION:2.0', 'PRODID:-//OrgFlow Studio//Team Leave//EN', 'CALSCALE:GREGORIAN', ...events, 'END:VCALENDAR', ''].join('\r\n');
  }

  public async decideLeaveRequest(params: {
    workspaceId: string;
    requestId: string;
    managerId: string;
    decision: 'approved' | 'declined';
    decisionNote: string;
  }): Promise<LeaveRequest> {
    if (!params.decisionNote.trim()) throw new Error('Add a decision note for the employee.');
    if (this.mode === 'fastapi') {
      const res = await fetch(
        `${this.apiBaseUrl}/workspaces/${params.workspaceId}/leave-requests/${params.requestId}/decision`,
        {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(params),
        },
      );
      if (!res.ok) throw new Error(await res.text());
      return (await res.json()) as LeaveRequest;
    }

    const bundle = loadLocalBundle();
    const manager = bundle.members.find((member) =>
      member.id === params.managerId && member.workspaceId === params.workspaceId,
    );
    const roles = bundle.roles.filter((role) => role.workspaceId === params.workspaceId);
    const permissions = new Set(roles.filter((role) => manager?.roleIds.includes(role.id))
      .flatMap((role) => role.permissions));
    if (!manager || (!permissions.has('ticket:approve') && !permissions.has('org:admin'))) {
      throw new Error('Only a manager can decide leave requests.');
    }
    const requests = JSON.parse(localStorage.getItem(LEAVE_STORAGE_KEY) ?? '[]') as LeaveRequest[];
    const request = requests.find((item) =>
      item.id === params.requestId && item.workspaceId === params.workspaceId,
    );
    if (!request || request.status !== 'pending') throw new Error('Pending leave request not found.');
    const assignedManagerId = request.assignedManagerId ?? bundle.members.find(
      (member) => member.id === request.employeeId,
    )?.managerId;
    if (assignedManagerId && assignedManagerId !== manager.id && !permissions.has('org:admin')) {
      throw new Error('Only the assigned manager can decide this leave request.');
    }
    const updated: LeaveRequest = {
      ...request,
      status: params.decision,
      managerId: manager.id,
      managerName: manager.name,
      decisionNote: params.decisionNote.trim(),
      updatedAt: new Date().toISOString(),
    };
    localStorage.setItem(LEAVE_STORAGE_KEY, JSON.stringify(
      requests.map((item) => item.id === updated.id ? updated : item),
    ));
    return updated;
  }

  public async createDocCard(
    workspaceId: string,
    card: Omit<KnowledgeDocCard, 'id' | 'workspaceId' | 'updatedAt'>,
  ): Promise<KnowledgeDocCard> {
    if (this.mode === 'fastapi') {
      const res = await fetch(`${this.apiBaseUrl}/workspaces/${workspaceId}/docs`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(card),
      });
      if (!res.ok) throw new Error('Failed to create knowledge card');
      return (await res.json()) as KnowledgeDocCard;
    }

    const bundle = loadLocalBundle();
    const created: KnowledgeDocCard = {
      ...card,
      id: `doc_${Date.now().toString(36)}`,
      workspaceId,
      updatedAt: new Date().toISOString(),
    };
    saveLocalBundle({ ...bundle, docs: [created, ...bundle.docs] });
    return created;
  }

  public async listTimeEntries(
    workspaceId: string,
    actorId: string,
    memberId?: string,
    startDate?: string,
    endDate?: string,
  ): Promise<TimeEntry[]> {
    if (this.mode === 'fastapi') {
      const query = new URLSearchParams({ actorId });
      if (memberId) query.set('memberId', memberId);
      if (startDate) query.set('startDate', startDate);
      if (endDate) query.set('endDate', endDate);
      const res = await fetch(`${this.apiBaseUrl}/workspaces/${workspaceId}/time-entries?${query}`);
      if (!res.ok) throw new Error(await res.text());
      return (await res.json()) as TimeEntry[];
    }

    const bundle = loadLocalBundle();
    const actor = bundle.members.find((member) =>
      member.id === actorId && member.workspaceId === workspaceId,
    );
    if (!actor) throw new Error('当前成员不属于此工作空间。');
    const projects = new Map(
      (await this.listMeetings(workspaceId)).map((meeting) => [meeting.id, meeting.title]),
    );
    const [projectTasks, meetingActions] = await Promise.all([
      this.listProjectTasks(workspaceId), this.listMeetingActions(workspaceId),
    ]);
    const tasks = new Map(
      [...projectTasks, ...meetingActions].map((task) => [task.id, task.title]),
    );
    const entries = loadLocalTimeEntries();
    return entries
      .filter((entry) => entry.workspaceId === workspaceId)
      .filter((entry) => !memberId || entry.memberId === memberId)
      .filter((entry) => !startDate || entry.date >= startDate)
      .filter((entry) => !endDate || entry.date <= endDate)
      .map((entry) => ({
        ...entry,
        projectName: projects.get(entry.projectId) ?? entry.projectName,
        taskTitle: tasks.get(entry.taskId) ?? entry.taskTitle,
        memberName: bundle.members.find((member) => member.id === entry.memberId)?.name ?? entry.memberName,
      }));
  }

  public async startTimeEntry(workspaceId: string, actorId: string, taskId: string): Promise<TimeEntry> {
    if (this.mode === 'fastapi') {
      const res = await fetch(`${this.apiBaseUrl}/workspaces/${workspaceId}/time-entries/start`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ actorId, taskId }),
      });
      if (!res.ok) throw new Error(await res.text());
      return (await res.json()) as TimeEntry;
    }
    const bundle = loadLocalBundle();
    const member = bundle.members.find((candidate) =>
      candidate.id === actorId && candidate.workspaceId === workspaceId,
    );
    const [projectTasks, meetingActions] = await Promise.all([
      this.listProjectTasks(workspaceId), this.listMeetingActions(workspaceId),
    ]);
    const task = [...projectTasks, ...meetingActions].find((candidate) => candidate.id === taskId);
    if (!member || !task) throw new Error('找不到此成员或任务。');
    const entries = loadLocalTimeEntries();
    if (entries.some((entry) => entry.workspaceId === workspaceId && entry.memberId === actorId && entry.status === 'running')) {
      throw new Error('请先停止当前正在计时的任务。');
    }
    const now = new Date().toISOString();
    const project = (await this.listMeetings(workspaceId)).find((meeting) => meeting.id === task.meetingId);
    if (!project) throw new Error('找不到任务所属项目。');
    const created: TimeEntry = {
      id: `time_entry_${Date.now().toString(36)}`, workspaceId, projectId: project.id,
      projectName: project.title, taskId: task.id, taskTitle: task.title,
      memberId: member.id, memberName: member.name, date: now.slice(0, 10),
      durationMinutes: 0, description: '', startedAt: now, endedAt: null,
      status: 'running', createdAt: now, updatedAt: now,
    };
    saveLocalTimeEntries([created, ...entries]);
    return created;
  }

  public async stopTimeEntry(
    workspaceId: string, actorId: string, entryId: string, description: string,
  ): Promise<TimeEntry> {
    if (this.mode === 'fastapi') {
      const res = await fetch(`${this.apiBaseUrl}/workspaces/${workspaceId}/time-entries/${entryId}/stop`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ actorId, description }),
      });
      if (!res.ok) throw new Error(await res.text());
      return (await res.json()) as TimeEntry;
    }
    const entries = loadLocalTimeEntries();
    const entry = entries.find((item) => item.id === entryId && item.workspaceId === workspaceId);
    if (!entry || entry.memberId !== actorId || entry.status !== 'running') throw new Error('找不到可停止的计时记录。');
    if (!description.trim()) throw new Error('请填写工作说明。');
    const now = new Date();
    const startedAt = new Date(entry.startedAt ?? now.toISOString());
    const durationMinutes = Math.max(1, Math.round((now.getTime() - startedAt.getTime()) / 60000));
    const updated: TimeEntry = {
      ...entry, durationMinutes, description: description.trim(), endedAt: now.toISOString(),
      status: 'completed', updatedAt: now.toISOString(),
    };
    saveLocalTimeEntries(entries.map((item) => item.id === entryId ? updated : item));
    return updated;
  }

  public async createManualTimeEntry(
    workspaceId: string,
    actorId: string,
    input: { taskId: string; date: string; durationMinutes: number; description: string },
  ): Promise<TimeEntry> {
    if (this.mode === 'fastapi') {
      const res = await fetch(`${this.apiBaseUrl}/workspaces/${workspaceId}/time-entries`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ actorId, ...input }),
      });
      if (!res.ok) throw new Error(await res.text());
      return (await res.json()) as TimeEntry;
    }
    const bundle = loadLocalBundle();
    const member = bundle.members.find((candidate) => candidate.id === actorId && candidate.workspaceId === workspaceId);
    const [projectTasks, meetingActions] = await Promise.all([
      this.listProjectTasks(workspaceId), this.listMeetingActions(workspaceId),
    ]);
    const task = [...projectTasks, ...meetingActions].find((candidate) => candidate.id === input.taskId);
    const project = task && (await this.listMeetings(workspaceId)).find((candidate) => candidate.id === task.meetingId);
    if (!member || !task || !project) throw new Error('找不到此成员或任务。');
    if (!isValidTimeEntryDate(input.date) || !isValidTimeEntryDuration(input.durationMinutes) || !input.description.trim()) {
      throw new Error('请填写有效日期、正整数分钟数和工作说明。');
    }
    const now = new Date().toISOString();
    const created: TimeEntry = {
      id: `time_entry_${Date.now().toString(36)}`, workspaceId, projectId: project.id,
      projectName: project.title, taskId: task.id, taskTitle: task.title,
      memberId: actorId, memberName: member.name, date: input.date,
      durationMinutes: input.durationMinutes, description: input.description.trim(),
      startedAt: null, endedAt: null, status: 'completed', createdAt: now, updatedAt: now,
    };
    const entries = loadLocalTimeEntries();
    saveLocalTimeEntries([created, ...entries]);
    return created;
  }

  public async updateTimeEntry(
    workspaceId: string,
    actorId: string,
    entryId: string,
    input: { date: string; durationMinutes: number; description: string },
  ): Promise<TimeEntry> {
    if (this.mode === 'fastapi') {
      const res = await fetch(`${this.apiBaseUrl}/workspaces/${workspaceId}/time-entries/${entryId}`, {
        method: 'PUT', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ actorId, ...input }),
      });
      if (!res.ok) throw new Error(await res.text());
      return (await res.json()) as TimeEntry;
    }
    const entries = loadLocalTimeEntries();
    const entry = entries.find((item) => item.id === entryId && item.workspaceId === workspaceId);
    if (!entry || entry.memberId !== actorId || entry.status !== 'completed') throw new Error('只能修改自己的已完成记录。');
    if (!isValidTimeEntryDate(input.date) || !isValidTimeEntryDuration(input.durationMinutes) || !input.description.trim()) {
      throw new Error('请填写有效日期、正整数分钟数和工作说明。');
    }
    const updated = { ...entry, date: input.date, durationMinutes: input.durationMinutes, description: input.description.trim(), updatedAt: new Date().toISOString() };
    saveLocalTimeEntries(entries.map((item) => item.id === entryId ? updated : item));
    return updated;
  }

  public async deleteTimeEntry(workspaceId: string, actorId: string, entryId: string): Promise<void> {
    if (this.mode === 'fastapi') {
      const res = await fetch(`${this.apiBaseUrl}/workspaces/${workspaceId}/time-entries/${entryId}?actorId=${encodeURIComponent(actorId)}`, { method: 'DELETE' });
      if (!res.ok) throw new Error(await res.text());
      return;
    }
    const entries = loadLocalTimeEntries();
    const entry = entries.find((item) => item.id === entryId && item.workspaceId === workspaceId);
    if (!entry || entry.memberId !== actorId || entry.status !== 'completed') throw new Error('只能删除自己的已完成记录。');
    saveLocalTimeEntries(entries.filter((item) => item.id !== entryId));
  }
}

export const defaultGateway = new OrgFlowGateway();
