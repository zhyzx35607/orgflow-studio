import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { ArrowDown, ArrowUp, ArrowUpRight, CalendarDays, Check, Clock3, Download, FilePlus2, ListChecks, Pencil, Plus, Save, Sparkles, Trash2, X } from 'lucide-react';
import { areTaskDependenciesComplete, orderTasksByDependencies } from '../engine/taskDependencies';
import { defaultGateway } from '../services/gateway';
import { Meeting, MeetingAction, MeetingActionSuggestion, MeetingAgendaItem, ProjectTask, TimeEntry, WorkspaceMember } from '../types/domain';
import { TaskTimeEntryPanel } from './TaskTimeEntryPanel';
import { TaskCommentsAttachments } from './TaskCommentsAttachments';
import { ProjectChecklistTemplateSelection, ProjectTemplatePicker, ProjectTemplatePreviewState } from './ProjectTemplatePicker';
import { SaveTaskAsTemplateButton } from './SaveTaskAsTemplateButton';
import './MeetingActionsView.css';

interface TimeEntryInput {
  taskId: string;
  date: string;
  durationMinutes: number;
  description: string;
}

interface TimeEntryEdits {
  date: string;
  durationMinutes: number;
  description: string;
}

interface MeetingActionsViewProps {
  workspaceId: string;
  members: WorkspaceMember[];
  currentActor: WorkspaceMember;
  canEditTaskSchedule: boolean;
  initialFocusedTaskId?: string;
  initialFocusedProjectId?: string;
  initialFocusedMeetingId?: string;
  timeEntries: TimeEntry[];
  onStartTimeEntry(taskId: string): Promise<void>;
  onStopTimeEntry(entryId: string, description: string): Promise<void>;
  onCreateTimeEntry(input: TimeEntryInput): Promise<void>;
  onUpdateTimeEntry(entryId: string, edits: TimeEntryEdits): Promise<void>;
  onDeleteTimeEntry(entryId: string): Promise<void>;
  onRefreshTimeEntries(): Promise<void>;
}

type Page = 'meetings' | 'tasks';
type OrganizeMode = 'model' | 'manual';
type TaskOrderMode = 'creation' | 'dependency';
type TaskReadinessFilter = 'all' | 'waiting' | 'ready';
type ActionDraft = {
  id: string;
  title: string;
  sourcePassage: string;
  sourceStart: number;
  assigneeId: string;
  dueDate: string;
  selected: boolean;
  origin: OrganizeMode;
};

type AgendaFormState = {
  itemId: string;
  title: string;
  ownerId: string;
  estimatedMinutes: string;
};

type ShareActionEdit = {
  selected: boolean;
  assigneeId: string;
  dueDate: string;
};

type ShareActionPreview = {
  id: string;
  title: string;
  dueDate: string;
  sourcePassage: string;
  sourceLocated: boolean;
};

type ShareActionGroup = {
  assigneeId: string;
  assigneeName: string;
  actions: ShareActionPreview[];
};

const today = () => new Date().toISOString().slice(0, 10);
const draftId = () => `draft_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 7)}`;

const compareTasksByCreation = (left: ProjectTask, right: ProjectTask) =>
  (left.taskOrder ?? 0) - (right.taskOrder ?? 0) ||
  left.createdAt.localeCompare(right.createdAt) ||
  left.id.localeCompare(right.id);

function formatTaskCommentActivityAt(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return '未知';
  return new Intl.DateTimeFormat('zh-CN', {
    year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit',
  }).format(date);
}

function createsTaskDependencyCycle(tasks: ProjectTask[], taskId: string, dependencyIds: string[]): boolean {
  const taskById = new Map(tasks.map((task) => [task.id, task]));
  const visited = new Set<string>();
  const reachesTask = (candidateId: string): boolean => {
    if (candidateId === taskId) return true;
    if (visited.has(candidateId)) return false;
    visited.add(candidateId);
    const candidate = taskById.get(candidateId);
    return (candidate?.dependsOnTaskIds ?? []).some(reachesTask);
  };
  return dependencyIds.some(reachesTask);
}

function groupShareActions(
  meeting: Meeting,
  edits: Record<string, ShareActionEdit>,
  members: WorkspaceMember[],
): ShareActionGroup[] {
  const groups = new Map<string, ShareActionGroup>();
  (meeting.actions ?? []).forEach((action: MeetingAction) => {
    const edit = edits[action.id] ?? {
      selected: true,
      assigneeId: action.assigneeId ?? '',
      dueDate: action.dueDate ?? '',
    };
    if (!edit.selected) return;

    const assignee = members.find((member) => member.id === edit.assigneeId);
    const savedAssigneeName = edit.assigneeId && edit.assigneeId === action.assigneeId
      ? action.assigneeName?.trim()
      : '';
    const assigneeName = assignee?.name || savedAssigneeName || '未分配（待确认）';
    const assigneeId = assigneeName === '未分配（待确认）' ? '' : edit.assigneeId;
    let group = groups.get(assigneeId);
    if (!group) {
      group = { assigneeId, assigneeName, actions: [] };
      groups.set(assigneeId, group);
    }
    group.actions.push({
      id: action.id,
      title: action.title,
      dueDate: edit.dueDate.trim(),
      sourcePassage: action.sourcePassage?.trim() ?? '',
      sourceLocated: Boolean(action.sourcePassage?.trim() && meeting.notes.includes(action.sourcePassage.trim())),
    });
  });
  return [...groups.values()];
}

function meetingShareSummary(meeting: Meeting, actionGroups: ShareActionGroup[]): string {
  const actions = meeting.actions ?? [];
  const markdownText = (value: string) => value
    .replace(/\s+/g, ' ')
    .replace(/[\\`*_[\]<>]/g, '\\$&');
  const markdownIdentifier = (value: string) => markdownText(value).replace(/\\_/g, '_');
  const actionLines = actionGroups.length
    ? actionGroups.flatMap((group) => [
      `## 负责人：${markdownText(group.assigneeName)}`,
      '',
      ...group.actions.flatMap((action) => [
        `- [ ] ${markdownText(action.title)}（负责人：${markdownText(group.assigneeName)}，截止时间：${markdownText(action.dueDate) || '待确认'}）`,
        `  - 来源原句：${markdownText(action.sourcePassage) || '待确认'}`,
        `  - 来源定位：${action.sourceLocated ? '已保存纪要原句' : '待确认'}`,
        `  - 来源会议：${markdownText(meeting.title)}（会议 ID：${markdownIdentifier(meeting.id)}）`,
        `  - 行动项 ID：${markdownIdentifier(action.id)}`,
      ]),
      '',
    ])
    : [actions.length ? '尚未选择行动项。' : '暂无行动事项。'];

  return [
    `会议标题：${meeting.title}`,
    `会议时间：${meeting.meetingDate}`,
    '',
    '会议纪要：',
    meeting.notes.trim() || '暂无会议纪要。',
    '',
    '## 跟进清单',
    '',
    ...actionLines,
  ].join('\n');
}

function fromSuggestion(
  suggestion: MeetingActionSuggestion,
  notes: string,
  members: WorkspaceMember[],
): ActionDraft | null {
  const sourceStart = notes.indexOf(suggestion.sourcePassage);
  if (!suggestion.sourcePassage || sourceStart < 0) return null;
  const validAssignee = members.some((member) => member.id === suggestion.assigneeId);
  return {
    id: draftId(),
    title: suggestion.title,
    sourcePassage: suggestion.sourcePassage,
    sourceStart,
    assigneeId: validAssignee ? suggestion.assigneeId ?? '' : '',
    dueDate: suggestion.dueDate ?? '',
    selected: false,
    origin: 'model',
  };
}

export const MeetingActionsView: React.FC<MeetingActionsViewProps> = ({
  workspaceId,
  members,
  currentActor,
  canEditTaskSchedule,
  initialFocusedTaskId,
  initialFocusedProjectId,
  initialFocusedMeetingId,
  timeEntries,
  onStartTimeEntry,
  onStopTimeEntry,
  onCreateTimeEntry,
  onUpdateTimeEntry,
  onDeleteTimeEntry,
  onRefreshTimeEntries,
}) => {
  const [page, setPage] = useState<Page>('meetings');
  const [meetings, setMeetings] = useState<Meeting[]>([]);
  const [tasks, setTasks] = useState<ProjectTask[]>([]);
  const [selectedMeetingId, setSelectedMeetingId] = useState('');
  const [meetingTitle, setMeetingTitle] = useState('');
  const [meetingDate, setMeetingDate] = useState(today());
  const [meetingNotes, setMeetingNotes] = useState('');
  const [drafts, setDrafts] = useState<ActionDraft[]>([]);
  const [organizeMode, setOrganizeMode] = useState<OrganizeMode>('model');
  const [selection, setSelection] = useState<{ text: string; start: number } | null>(null);
  const [newMeetingOpen, setNewMeetingOpen] = useState(false);
  const [newMeetingTitle, setNewMeetingTitle] = useState('');
  const [newMeetingDate, setNewMeetingDate] = useState(today());
  const [newMeetingTemplateSelection, setNewMeetingTemplateSelection] = useState<ProjectChecklistTemplateSelection | null>(null);
  const [newMeetingTemplatePreviewState, setNewMeetingTemplatePreviewState] = useState<ProjectTemplatePreviewState>('idle');
  const [creatingProject, setCreatingProject] = useState(false);
  const [taskProjectId, setTaskProjectId] = useState('');
  const [saveTemplateOpen, setSaveTemplateOpen] = useState(false);
  const [templateSourceProjectId, setTemplateSourceProjectId] = useState('');
  const [templateName, setTemplateName] = useState('');
  const [templateTaskIds, setTemplateTaskIds] = useState<string[]>([]);
  const [savingTemplate, setSavingTemplate] = useState(false);
  const [templateRevision, setTemplateRevision] = useState(0);
  const [editingTaskId, setEditingTaskId] = useState('');
  const [taskOrderMode, setTaskOrderMode] = useState<TaskOrderMode>('creation');
  const [taskReadinessFilter, setTaskReadinessFilter] = useState<TaskReadinessFilter>('all');
  const [taskEditTitle, setTaskEditTitle] = useState('');
  const [taskEditAssigneeId, setTaskEditAssigneeId] = useState('');
  const [taskEditDueDate, setTaskEditDueDate] = useState('');
  const [taskEditDescription, setTaskEditDescription] = useState('');
  const [taskEditChecklist, setTaskEditChecklist] = useState('');
  const [taskEditDependencyIds, setTaskEditDependencyIds] = useState<string[]>([]);
  const [savingTask, setSavingTask] = useState(false);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [createdResults, setCreatedResults] = useState<ProjectTask[]>([]);
  const [focusedTaskId, setFocusedTaskId] = useState('');
  const [expandedTaskId, setExpandedTaskId] = useState('');
  const [discussionTaskId, setDiscussionTaskId] = useState('');
  const [scheduleEditorTaskId, setScheduleEditorTaskId] = useState('');
  const [scheduleStartDate, setScheduleStartDate] = useState('');
  const [scheduleEndDate, setScheduleEndDate] = useState('');
  const [scheduleSaving, setScheduleSaving] = useState(false);
  const [sourceToFocus, setSourceToFocus] = useState<{ meetingId: string; passage: string } | null>(null);
  const [agendaForm, setAgendaForm] = useState<AgendaFormState | null>(null);
  const [agendaBusy, setAgendaBusy] = useState(false);
  const [agendaExporting, setAgendaExporting] = useState(false);
  const [actionItemsExporting, setActionItemsExporting] = useState(false);
  const [shareSummaryOpen, setShareSummaryOpen] = useState(false);
  const [shareCopyMessage, setShareCopyMessage] = useState('');
  const [shareActionEdits, setShareActionEdits] = useState<Record<string, ShareActionEdit>>({});
  const notesRef = useRef<HTMLTextAreaElement>(null);
  const shareSummaryRef = useRef<HTMLTextAreaElement>(null);
  const selectedMeetingRef = useRef('');
  selectedMeetingRef.current = selectedMeetingId;

  const selectedMeeting = meetings.find((meeting) => meeting.id === selectedMeetingId);
  const shareActionGroups = useMemo(
    () => selectedMeeting ? groupShareActions(selectedMeeting, shareActionEdits, members) : [],
    [selectedMeeting, shareActionEdits, members],
  );
  const shareSummary = selectedMeeting ? meetingShareSummary(selectedMeeting, shareActionGroups) : '';
  const selectedShareActionCount = (selectedMeeting?.actions ?? []).filter((action) =>
    (shareActionEdits[action.id]?.selected ?? true),
  ).length;
  const agendaItems = [...(selectedMeeting?.agendaItems ?? [])].sort((left, right) => left.position - right.position);
  const meetingDirty = Boolean(selectedMeeting && (
    meetingTitle !== selectedMeeting.title ||
    meetingDate !== selectedMeeting.meetingDate ||
    meetingNotes !== selectedMeeting.notes
  ));
  const selectedDrafts = drafts.filter((draft) => draft.selected);
  const incompleteSelected = selectedDrafts.some(
    (draft) => !draft.title.trim() || !draft.assigneeId || !draft.dueDate,
  );
  const selectedTaskCount = tasks.filter((task) => task.assigneeId === currentActor.id).length;

  const refreshData = useCallback(async (preferredMeetingId?: string) => {
    setLoading(true);
    setError('');
    try {
      const [nextMeetings, nextTasks] = await Promise.all([
        defaultGateway.listMeetings(workspaceId),
        defaultGateway.listProjectTasks(workspaceId, currentActor.id),
      ]);
      const requestedId = preferredMeetingId ?? selectedMeetingRef.current;
      const nextSelectedId = nextMeetings.some((meeting) => meeting.id === requestedId)
        ? requestedId
        : nextMeetings[0]?.id ?? '';
      setMeetings(nextMeetings);
      setTasks(nextTasks);
      setSelectedMeetingId(nextSelectedId);
      setTaskProjectId((current) => nextMeetings.some((meeting) => meeting.id === current) ? current : nextSelectedId);
      setTemplateSourceProjectId((current) => nextMeetings.some((meeting) => meeting.id === current) ? current : nextSelectedId);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : String(cause));
    } finally {
      setLoading(false);
    }
  }, [currentActor.id, workspaceId]);

  useEffect(() => {
    void refreshData();
  }, [refreshData]);

  useEffect(() => {
    if (!selectedMeeting) {
      setMeetingTitle('');
      setMeetingDate(today());
      setMeetingNotes('');
      setDrafts([]);
      setSelection(null);
      return;
    }
    setMeetingTitle(selectedMeeting.title);
    setMeetingDate(selectedMeeting.meetingDate);
    setMeetingNotes(selectedMeeting.notes);
    setDrafts([]);
    setSelection(null);
    setCreatedResults([]);
    setAgendaForm(null);
  }, [selectedMeeting?.id]);

  useEffect(() => {
    setShareActionEdits({});
    setShareCopyMessage('');
  }, [workspaceId, selectedMeeting?.id]);

  useEffect(() => {
    if (!focusedTaskId || page !== 'tasks') return;
    const row = document.getElementById(`project-task-${focusedTaskId}`);
    if (row) {
      row.scrollIntoView({ behavior: 'smooth', block: 'center' });
      setFocusedTaskId('');
    } else if (!loading) {
      setFocusedTaskId('');
    }
  }, [focusedTaskId, page, taskProjectId, tasks, loading]);

  useEffect(() => {
    if (!initialFocusedTaskId) return;
    setPage('tasks');
    if (initialFocusedProjectId) setTaskProjectId(initialFocusedProjectId);
    const task = tasks.find((candidate) => candidate.id === initialFocusedTaskId);
    if (!task) return;
    setTaskProjectId(initialFocusedProjectId ?? task.meetingId);
    setFocusedTaskId(initialFocusedTaskId);
    setExpandedTaskId(initialFocusedTaskId);
    setDiscussionTaskId(initialFocusedTaskId);
  }, [initialFocusedProjectId, initialFocusedTaskId, tasks]);

  useEffect(() => {
    if (!initialFocusedMeetingId || !meetings.some((meeting) => meeting.id === initialFocusedMeetingId)) return;
    setPage('meetings');
    setSelectedMeetingId(initialFocusedMeetingId);
  }, [initialFocusedMeetingId, meetings]);

  useEffect(() => {
    const runningEntry = timeEntries.find((entry) =>
      entry.workspaceId === workspaceId && entry.memberId === currentActor.id && entry.status === 'running',
    );
    if (runningEntry && tasks.some((task) => task.id === runningEntry.taskId)) {
      setExpandedTaskId(runningEntry.taskId);
    }
  }, [currentActor.id, tasks, timeEntries, workspaceId]);

  useEffect(() => {
    if (!sourceToFocus || page !== 'meetings' || selectedMeetingId !== sourceToFocus.meetingId) return;
    const offset = meetingNotes.indexOf(sourceToFocus.passage);
    if (offset < 0 || !notesRef.current) return;
    locatePassage(sourceToFocus.passage, offset);
    setSourceToFocus(null);
  }, [sourceToFocus, page, selectedMeetingId, meetingNotes]);

  const saveMeeting = async (): Promise<Meeting | null> => {
    if (!selectedMeeting || !meetingTitle.trim() || !meetingDate) return null;
    setSaving(true);
    setError('');
    try {
      const saved = await defaultGateway.updateMeeting(workspaceId, selectedMeeting.id, {
        title: meetingTitle.trim(),
        meetingDate,
        notes: meetingNotes,
      });
      setMeetings((current) => current.map((meeting) => meeting.id === saved.id ? saved : meeting));
      setNotice('会议纪要已保存。');
      return saved;
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : String(cause));
      return null;
    } finally {
      setSaving(false);
    }
  };

  const saveAgendaItem = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!selectedMeeting || !agendaForm || !agendaForm.title.trim() || agendaBusy) return;
    const estimatedMinutes = agendaForm.estimatedMinutes === '' ? null : Number(agendaForm.estimatedMinutes);
    if (estimatedMinutes !== null && (!Number.isInteger(estimatedMinutes) || estimatedMinutes < 0)) {
      setError('预计时长需填写大于或等于 0 的整数。');
      return;
    }

    setAgendaBusy(true);
    setError('');
    setNotice('');
    try {
      const edits = {
        title: agendaForm.title.trim(),
        ownerId: agendaForm.ownerId || null,
        estimatedMinutes,
      };
      let updatedItems: MeetingAgendaItem[];
      if (agendaForm.itemId) {
        const updatedItem = await defaultGateway.updateMeetingAgendaItem(
          workspaceId,
          selectedMeeting.id,
          agendaForm.itemId,
          edits,
        );
        updatedItems = agendaItems.map((item) => item.id === updatedItem.id ? updatedItem : item);
      } else {
        updatedItems = [...agendaItems, await defaultGateway.createMeetingAgendaItem(workspaceId, selectedMeeting.id, edits)];
      }
      setMeetings((current) => current.map((meeting) => meeting.id === selectedMeeting.id
        ? { ...meeting, agendaItems: updatedItems.map((item, position) => ({ ...item, position })) }
        : meeting));
      setAgendaForm(null);
      setNotice(agendaForm.itemId ? '议题已保存。' : '议题已添加。');
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : String(cause));
    } finally {
      setAgendaBusy(false);
    }
  };

  const deleteAgendaItem = async (item: MeetingAgendaItem) => {
    if (!selectedMeeting || agendaBusy) return;
    setAgendaBusy(true);
    setError('');
    setNotice('');
    try {
      await defaultGateway.deleteMeetingAgendaItem(workspaceId, selectedMeeting.id, item.id);
      const updatedItems = agendaItems
        .filter((agendaItem) => agendaItem.id !== item.id)
        .map((agendaItem, position) => ({ ...agendaItem, position }));
      setMeetings((current) => current.map((meeting) => meeting.id === selectedMeeting.id
        ? { ...meeting, agendaItems: updatedItems }
        : meeting));
      if (agendaForm?.itemId === item.id) setAgendaForm(null);
      setNotice('议题已删除。');
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : String(cause));
    } finally {
      setAgendaBusy(false);
    }
  };

  const moveAgendaItem = async (item: MeetingAgendaItem, direction: -1 | 1) => {
    if (!selectedMeeting || agendaBusy) return;
    const itemIndex = agendaItems.findIndex((agendaItem) => agendaItem.id === item.id);
    const targetIndex = itemIndex + direction;
    if (itemIndex < 0 || targetIndex < 0 || targetIndex >= agendaItems.length) return;
    const reorderedItems = [...agendaItems];
    [reorderedItems[itemIndex], reorderedItems[targetIndex]] = [reorderedItems[targetIndex], reorderedItems[itemIndex]];
    setAgendaBusy(true);
    setError('');
    setNotice('');
    try {
      await defaultGateway.reorderMeetingAgendaItems(
        workspaceId,
        selectedMeeting.id,
        reorderedItems.map((agendaItem) => agendaItem.id),
      );
      setMeetings((current) => current.map((meeting) => meeting.id === selectedMeeting.id
        ? { ...meeting, agendaItems: reorderedItems.map((agendaItem, position) => ({ ...agendaItem, position })) }
        : meeting));
      setNotice('议题顺序已更新。');
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : String(cause));
    } finally {
      setAgendaBusy(false);
    }
  };

  const exportAgenda = async () => {
    if (!selectedMeeting || agendaExporting) return;
    setAgendaExporting(true);
    setError('');
    try {
      const markdown = await defaultGateway.exportMeetingAgendaMarkdown(workspaceId, selectedMeeting.id);
      const blob = new Blob([markdown], { type: 'text/markdown;charset=utf-8' });
      const downloadUrl = URL.createObjectURL(blob);
      const link = document.createElement('a');
      const safeTitle = selectedMeeting.title.trim().replace(/[\\/:*?"<>|]/g, '-') || 'meeting';
      link.href = downloadUrl;
      link.download = `${safeTitle}-agenda.md`;
      document.body.append(link);
      link.click();
      link.remove();
      window.setTimeout(() => URL.revokeObjectURL(downloadUrl), 1000);
      setNotice('会议议程 Markdown 已导出。');
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : String(cause));
    } finally {
      setAgendaExporting(false);
    }
  };

  const exportActionItems = async () => {
    if (!selectedMeeting || actionItemsExporting) return;
    setActionItemsExporting(true);
    setError('');
    setNotice('');
    try {
      const calendar = await defaultGateway.exportMeetingActionItemsIcs(workspaceId, selectedMeeting.id);
      const blob = new Blob([calendar], { type: 'text/calendar;charset=utf-8' });
      const downloadUrl = URL.createObjectURL(blob);
      const link = document.createElement('a');
      const safeTitle = selectedMeeting.title.trim().replace(/[\\/:*?"<>|]/g, '-') || 'meeting';
      link.href = downloadUrl;
      link.download = `${safeTitle}-action-items.ics`;
      document.body.append(link);
      link.click();
      link.remove();
      window.setTimeout(() => URL.revokeObjectURL(downloadUrl), 1000);
      setNotice('会议行动项日历已导出。');
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : String(cause));
    } finally {
      setActionItemsExporting(false);
    }
  };

  const copyShareSummary = async () => {
    try {
      if (!navigator.clipboard?.writeText) throw new Error('Clipboard API unavailable');
      await navigator.clipboard.writeText(shareSummary);
      setShareCopyMessage('摘要已复制，可直接粘贴分享。');
    } catch {
      setShareCopyMessage('当前浏览器无法直接复制，请手动选择下方摘要并复制。');
      shareSummaryRef.current?.focus();
      shareSummaryRef.current?.select();
    }
  };

  const updateShareActionEdit = (actionId: string, edits: Partial<ShareActionEdit>) => {
    const action = selectedMeeting?.actions?.find((candidate) => candidate.id === actionId);
    if (!action) return;
    setShareActionEdits((current) => ({
      ...current,
      [actionId]: {
        selected: current[actionId]?.selected ?? true,
        assigneeId: current[actionId]?.assigneeId ?? action.assigneeId ?? '',
        dueDate: current[actionId]?.dueDate ?? action.dueDate ?? '',
        ...edits,
      },
    }));
    setShareCopyMessage('');
  };

  const setAllShareActionsSelected = (selected: boolean) => {
    if (!selectedMeeting) return;
    setShareActionEdits((current) => {
      const next = { ...current };
      (selectedMeeting.actions ?? []).forEach((action) => {
        next[action.id] = {
          ...current[action.id],
          assigneeId: current[action.id]?.assigneeId ?? action.assigneeId ?? '',
          dueDate: current[action.id]?.dueDate ?? action.dueDate ?? '',
          selected,
        };
      });
      return next;
    });
    setShareCopyMessage('');
  };

  const createMeeting = async (event: React.FormEvent) => {
    event.preventDefault();
    if (creatingProject || !newMeetingTitle.trim() || !newMeetingDate) return;
    if (newMeetingTemplatePreviewState === 'loading' || newMeetingTemplatePreviewState === 'error') {
      setError('请先完成模板预览，确认模板任务后再创建项目。');
      return;
    }
    if (newMeetingTemplateSelection?.tasks.some((task) => !task.title.trim())) {
      setError('请先在模板预览中填写每项任务的名称。');
      return;
    }
    if (newMeetingTemplateSelection && newMeetingTemplateSelection.projectStartDate !== newMeetingDate) {
      setError('项目开始日期已更改，请等待模板预览更新后再创建。');
      return;
    }
    setError('');
    setNotice('');
    setCreatingProject(true);
    try {
      const created = await defaultGateway.createMeeting(workspaceId, {
        title: newMeetingTitle.trim(),
        meetingDate: newMeetingDate,
        notes: '',
        createdBy: currentActor.id,
      });
      setMeetings((current) => [created, ...current]);
      setSelectedMeetingId(created.id);
      setTaskProjectId(created.id);
      setNewMeetingTitle('');
      setNewMeetingDate(today());
      setNewMeetingTemplateSelection(null);
      setNewMeetingTemplatePreviewState('idle');
      setNewMeetingOpen(false);
      if (newMeetingTemplateSelection?.tasks.length) {
        try {
          const createdTasks = await defaultGateway.applyProjectChecklistTemplate(
            workspaceId,
            currentActor.id,
            created.id,
            newMeetingTemplateSelection.templateId,
            created.meetingDate,
            newMeetingTemplateSelection.tasks.map(({ id, title, sourcePassage, checklistItems, assigneeId, dueDateOffsetDays, groupName, groupId, dependsOnTaskIds }) => ({
              id, title, sourcePassage, checklistItems, assigneeId, dueDateOffsetDays, groupName, groupId, dependsOnTaskIds,
            })),
          );
          setTasks((current) => [...createdTasks, ...current]);
          setCreatedResults(createdTasks);
          setPage('meetings');
          setNotice(`项目已创建，并从模板生成 ${createdTasks.length} 项任务。`);
        } catch (cause) {
          setPage('tasks');
          setError(`项目已创建，但模板任务生成失败。可在项目任务列表中重新套用模板。${cause instanceof Error ? `原因：${cause.message}` : ''}`);
        }
      } else {
        setPage('meetings');
        setNotice('项目已创建，请粘贴标题和正文。');
      }
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : String(cause));
    } finally {
      setCreatingProject(false);
    }
  };

  const extractActions = async () => {
    if (!selectedMeeting || !meetingNotes.trim()) return;
    setError('');
    setNotice('');
    try {
      if (meetingDirty) {
        const saved = await saveMeeting();
        if (!saved) return;
      }
      const result = await defaultGateway.extractMeetingActions(workspaceId, selectedMeeting.id);
      if (!result.configured) {
        setOrganizeMode('manual');
        setNotice('尚未配置模型，当前可使用“手工选句”方式整理行动项。');
        return;
      }
      const validDrafts = result.actions
        .map((item) => fromSuggestion(item, meetingNotes, members))
        .filter((item): item is ActionDraft => item !== null);
      setDrafts((current) => [...current, ...validDrafts]);
      const skipped = result.actions.length - validDrafts.length;
      setNotice(validDrafts.length
        ? `模型整理出 ${validDrafts.length} 条行动项${skipped ? `，另有 ${skipped} 条因原文定位不准确已忽略` : ''}。请确认负责人、日期并勾选要创建的项。`
        : '模型没有找到可定位到纪要原文的行动项。');
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : String(cause));
    }
  };

  const capturePassage = (event: React.SyntheticEvent<HTMLTextAreaElement>) => {
    const { selectionStart, selectionEnd, value } = event.currentTarget;
    if (selectionStart === selectionEnd) {
      setSelection(null);
      return;
    }
    const raw = value.slice(selectionStart, selectionEnd);
    const leadingWhitespace = raw.length - raw.trimStart().length;
    const text = raw.trim();
    setSelection(text ? { text, start: selectionStart + leadingWhitespace } : null);
  };

  const addSelectedPassage = () => {
    if (!selection || !selectedMeeting) return;
    setDrafts((current) => [...current, {
      id: draftId(),
      title: selection.text.split(/[。！？.!?\n]/)[0].trim().slice(0, 120),
      sourcePassage: selection.text,
      sourceStart: selection.start,
      assigneeId: '',
      dueDate: '',
      selected: false,
      origin: 'manual',
    }]);
    setNotice('已加入手工整理的候选项；请编辑标题、选择负责人和日期，再勾选确认。');
    setSelection(null);
  };

  const updateDraft = (id: string, edits: Partial<ActionDraft>) => {
    setDrafts((current) => current.map((draft) => draft.id === id ? { ...draft, ...edits } : draft));
  };

  const confirmTasks = async () => {
    if (!selectedMeeting || !selectedDrafts.length || incompleteSelected) return;
    setError('');
    setNotice('');
    try {
      if (meetingDirty) {
        const saved = await saveMeeting();
        if (!saved) return;
      }
      const created = await defaultGateway.createProjectTasks(
        workspaceId,
        selectedMeeting.id,
        currentActor.id,
        selectedDrafts.map(({ title, assigneeId, dueDate, sourcePassage }) => ({
          title: title.trim(), assigneeId, dueDate, sourcePassage,
        })),
      );
      setTasks((current) => [...created, ...current]);
      setCreatedResults(created);
      setDrafts((current) => current.filter((draft) => !draft.selected));
      setNotice(`已创建 ${created.length} 项项目任务。未勾选的候选项没有创建。`);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : String(cause));
    }
  };

  const locatePassage = (passage: string, start: number) => {
    const area = notesRef.current;
    const offset = start >= 0 && meetingNotes.slice(start, start + passage.length) === passage
      ? start
      : meetingNotes.indexOf(passage);
    if (offset < 0 || !area) return;
    area.focus();
    area.setSelectionRange(offset, offset + passage.length);
  };

  const openTask = (task: ProjectTask) => {
    setPage('tasks');
    setTaskProjectId(task.meetingId);
    setTaskReadinessFilter('all');
    setFocusedTaskId(task.id);
    setExpandedTaskId(task.id);
    setDiscussionTaskId(task.id);
  };

  const openTaskSource = (task: ProjectTask) => {
    setSelectedMeetingId(task.meetingId);
    setPage('meetings');
    setSourceToFocus({ meetingId: task.meetingId, passage: task.sourcePassage });
  };

  const toggleScheduleEditor = (task: ProjectTask) => {
    if (scheduleEditorTaskId === task.id) {
      setScheduleEditorTaskId('');
      return;
    }
    setScheduleEditorTaskId(task.id);
    setScheduleStartDate(task.startDate ?? '');
    setScheduleEndDate(task.endDate ?? '');
    setError('');
    setNotice('');
  };

  const saveTaskSchedule = async (task: ProjectTask) => {
    if (!canEditTaskSchedule || scheduleSaving) return;
    if (Boolean(scheduleStartDate) !== Boolean(scheduleEndDate)) {
      setError('请同时填写开始日期和结束日期，或同时清空。');
      return;
    }
    if (scheduleStartDate && scheduleEndDate && scheduleStartDate > scheduleEndDate) {
      setError('结束日期不能早于开始日期。');
      return;
    }

    setScheduleSaving(true);
    setError('');
    setNotice('');
    try {
      const updated = await defaultGateway.updateProjectTaskSchedule(
        workspaceId,
        task.id,
        currentActor.id,
        scheduleStartDate || null,
        scheduleEndDate || null,
      );
      setTasks((current) => current.map((candidate) => candidate.id === updated.id ? updated : candidate));
      setCreatedResults((current) => current.map((candidate) => candidate.id === updated.id ? updated : candidate));
      setNotice('任务排期已保存。');
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : String(cause));
    } finally {
      setScheduleSaving(false);
    }
  };

  const saveTemplate = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!templateName.trim() || !templateSourceProjectId || !templateTaskIds.length || savingTemplate) return;
    setSavingTemplate(true);
    setError('');
    setNotice('');
    try {
      const saved = await defaultGateway.saveProjectChecklistTemplate(
        workspaceId, currentActor.id, templateName.trim(), templateSourceProjectId, templateTaskIds,
      );
      setTemplateRevision((revision) => revision + 1);
      setTemplateName('');
      setTemplateTaskIds([]);
      setSaveTemplateOpen(false);
      setNotice(`模板“${saved.name}”已保存，共 ${saved.taskCount ?? saved.tasks?.length ?? templateTaskIds.length} 项任务。`);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : String(cause));
    } finally {
      setSavingTemplate(false);
    }
  };

  const saveTaskAsTemplate = async (task: ProjectTask, name: string) => {
    const saved = await defaultGateway.saveProjectChecklistTemplate(
      workspaceId,
      currentActor.id,
      name,
      task.meetingId,
      [task.id],
    );
    setTemplateRevision((revision) => revision + 1);
    setNotice(`模板“${saved.name}”已保存。`);
    setError('');
  };

  const startTaskEdit = (task: ProjectTask) => {
    setEditingTaskId(task.id);
    setTaskEditTitle(task.title);
    setTaskEditAssigneeId(task.assigneeId);
    setTaskEditDueDate(task.dueDate ?? '');
    setTaskEditDescription(task.sourcePassage);
    setTaskEditChecklist((task.checklistItems ?? []).join('\n'));
    setTaskEditDependencyIds(task.dependsOnTaskIds ?? []);
    setError('');
    setNotice('');
  };

  const saveTaskEdits = async (task: ProjectTask) => {
    if (!taskEditTitle.trim() || !taskEditAssigneeId || savingTask) return;
    if (task.dueDate && !taskEditDueDate) {
      setError('当前任务已有截止日期，请保留原日期或选择新的截止日期。');
      return;
    }
    setSavingTask(true);
    setError('');
    setNotice('');
    try {
      const updated = await defaultGateway.updateProjectTask(workspaceId, task.id, currentActor.id, {
        title: taskEditTitle.trim(),
        assigneeId: taskEditAssigneeId,
        ...(taskEditDueDate ? { dueDate: taskEditDueDate } : {}),
        sourcePassage: taskEditDescription,
        checklistItems: taskEditChecklist.split('\n').map((item) => item.trim()).filter(Boolean),
        dependsOnTaskIds: taskEditDependencyIds,
      });
      setTasks((current) => current.map((candidate) => candidate.id === updated.id ? updated : candidate));
      setCreatedResults((current) => current.map((candidate) => candidate.id === updated.id ? updated : candidate));
      setEditingTaskId('');
      setNotice('任务已保存。');
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : String(cause));
    } finally {
      setSavingTask(false);
    }
  };

  const toggleTaskCompleted = async (task: ProjectTask) => {
    try {
      const updated = await defaultGateway.updateProjectTask(workspaceId, task.id, currentActor.id, {
        status: task.status === 'completed' ? 'open' : 'completed',
      });
      setTasks((current) => current.map((candidate) => candidate.id === updated.id ? updated : candidate));
      setCreatedResults((current) => current.map((candidate) => candidate.id === updated.id ? updated : candidate));
      setNotice(updated.status === 'completed' ? '任务已完成。' : '任务已重新打开。');
      setError('');
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : String(cause));
    }
  };

  const selectedTaskProject = meetings.find((meeting) => meeting.id === taskProjectId);
  const templateSourceTasks = tasks
    .filter((task) => task.meetingId === templateSourceProjectId)
    .sort((left, right) => (left.taskOrder ?? 0) - (right.taskOrder ?? 0));
  const projectTasks = useMemo(() => {
    const tasksInProject = tasks.filter((task) => !taskProjectId || task.meetingId === taskProjectId);
    return taskOrderMode === 'dependency'
      ? orderTasksByDependencies(tasksInProject)
      : [...tasksInProject].sort(compareTasksByCreation);
  }, [taskOrderMode, taskProjectId, tasks]);
  const visibleTasks = useMemo(() => projectTasks.filter((task) => {
    if (task.status === 'completed') return taskReadinessFilter === 'all';
    const canStart = areTaskDependenciesComplete(task, projectTasks);
    return taskReadinessFilter === 'all' || (taskReadinessFilter === 'ready' ? canStart : !canStart);
  }), [projectTasks, taskReadinessFilter]);
  const projectTaskById = useMemo(() => new Map(projectTasks.map((task) => [task.id, task])), [projectTasks]);

  return (
    <section className="meeting-actions-view">
      <div className="meeting-page-header">
        <div>
          <h2>会议纪要行动项</h2>
          <p className="muted">从纪要原文整理任务，逐项确认后加入当前空间的项目任务。</p>
        </div>
        <div className="meeting-page-tabs" aria-label="会议行动项页面">
          <button type="button" className={page === 'meetings' ? 'active' : ''} onClick={() => setPage('meetings')}>
            <CalendarDays size={15} /> 会议纪要
          </button>
          <button type="button" className={page === 'tasks' ? 'active' : ''} onClick={() => setPage('tasks')}>
            <ListChecks size={15} /> 项目任务列表
            {selectedTaskCount > 0 && <span className="nav-count">{selectedTaskCount}</span>}
          </button>
        </div>
      </div>

      {error && <p className="meeting-message error" role="alert">{error}</p>}
      {notice && <p className="meeting-message" role="status">{notice}</p>}

      {page === 'meetings' ? (
        <div className="meeting-layout">
          <aside className="panel meeting-list-panel">
            <div className="panel-header">
              <h3>会议纪要</h3>
              <button type="button" className="icon-btn" title="新建项目" aria-label="新建项目" onClick={() => {
                setNewMeetingTemplatePreviewState('ready');
                setNewMeetingOpen((open) => !open);
              }}>
                <FilePlus2 size={17} />
              </button>
            </div>
            {newMeetingOpen && (
              <form className="meeting-create-form" onSubmit={createMeeting}>
                <label>新项目名称<input aria-label="新项目名称" type="text" value={newMeetingTitle} onChange={(event) => setNewMeetingTitle(event.target.value)} required /></label>
                <label>项目开始日<input aria-label="项目开始日" type="date" value={newMeetingDate} onChange={(event) => setNewMeetingDate(event.target.value)} required /></label>
                <ProjectTemplatePicker
                  workspaceId={workspaceId}
                  projectStartDate={newMeetingDate}
                  actorId={currentActor.id}
                  members={members}
                  templateRevision={templateRevision}
                  value={newMeetingTemplateSelection}
                  onChange={setNewMeetingTemplateSelection}
                  onPreviewStateChange={setNewMeetingTemplatePreviewState}
                />
                {newMeetingTemplatePreviewState === 'error' && <p className="meeting-message error" role="alert">模板预览未完成，请处理上方错误后重新选择模板。</p>}
                <button type="submit" className="btn btn-primary" disabled={creatingProject || newMeetingTemplatePreviewState === 'loading' || newMeetingTemplatePreviewState === 'error'}>
                  {creatingProject ? '正在创建项目并生成任务…' : newMeetingTemplatePreviewState === 'loading' ? '正在准备模板预览…' : '创建项目'}
                </button>
              </form>
            )}
            {meetings.map((meeting) => (
              <button
                type="button"
                key={meeting.id}
                className={`meeting-list-item ${meeting.id === selectedMeetingId ? 'active' : ''}`}
                onClick={() => setSelectedMeetingId(meeting.id)}
              >
                <strong>{meeting.title}</strong>
                <span className="muted">{meeting.meetingDate}</span>
              </button>
            ))}
            {!loading && meetings.length === 0 && <p className="muted">还没有会议纪要，请新建一篇。</p>}
          </aside>

          <div className="meeting-main-column">
            {selectedMeeting ? (
              <>
                <section className="panel">
                  <div className="panel-header">
                    <div><h3>纪要正文</h3><span className="muted">粘贴会议内容后保存，再选择模型提取或手工选句。</span></div>
                    <div className="meeting-agenda-header-actions">
                      <button
                        type="button"
                        className="btn btn-outline"
                        onClick={() => void exportActionItems()}
                        disabled={actionItemsExporting}
                        data-testid="action-items-ics-export"
                      >
                        <Download size={14} /> {actionItemsExporting ? '正在导出…' : '导出行动项 ICS'}
                      </button>
                      <button type="button" className="btn btn-primary" onClick={() => void saveMeeting()} disabled={!meetingDirty || !meetingTitle.trim() || !meetingDate || saving}>
                        <Save size={14} /> 保存纪要
                      </button>
                    </div>
                  </div>
                  <div className="meeting-fields">
                    <label>纪要标题<input aria-label="纪要标题" type="text" value={meetingTitle} onChange={(event) => setMeetingTitle(event.target.value)} /></label>
                    <label>会议日期<input aria-label="会议日期" type="date" value={meetingDate} onChange={(event) => setMeetingDate(event.target.value)} /></label>
                  </div>
                  <textarea
                    ref={notesRef}
                    className="meeting-notes"
                    aria-label="会议纪要正文"
                    data-testid="meeting-notes"
                    value={meetingNotes}
                    onChange={(event) => setMeetingNotes(event.target.value)}
                    onSelect={capturePassage}
                    rows={10}
                    placeholder="在此粘贴会议纪要正文…"
                  />
                </section>

                <section className="panel meeting-share-summary" aria-label="会后摘要分享">
                  <div className="panel-header">
                    <div>
                      <h3>会后摘要</h3>
                      <span className="muted">使用已保存的会议纪要和行动事项，生成可复制的 Markdown 跟进清单。</span>
                    </div>
                    <button
                      type="button"
                      className="btn btn-outline"
                      onClick={() => {
                        setShareSummaryOpen((open) => !open);
                        setShareCopyMessage('');
                      }}
                    >
                      {shareSummaryOpen ? '收起摘要预览' : '预览分享摘要'}
                    </button>
                  </div>
                  {shareSummaryOpen && (
                    <div className="meeting-share-summary-preview">
                      <section className="meeting-share-action-editor" aria-label="选择分享摘要行动项">
                        <div className="meeting-share-action-editor-header">
                          <div>
                            <h4>选择要分享的行动项</h4>
                            <span className="muted">
                              已选择 {selectedShareActionCount} 项。负责人和截止日期编辑保存在本次分享草稿中。
                            </span>
                          </div>
                          <div className="meeting-share-action-selection-actions">
                            <button
                              type="button"
                              className="btn btn-outline"
                              onClick={() => setAllShareActionsSelected(true)}
                              disabled={!selectedMeeting.actions?.length}
                              data-testid="share-actions-select-all"
                            >
                              全选行动项
                            </button>
                            <button
                              type="button"
                              className="btn btn-outline"
                              onClick={() => setAllShareActionsSelected(false)}
                              disabled={!selectedMeeting.actions?.length || selectedShareActionCount === 0}
                              data-testid="share-actions-clear-selection"
                            >
                              清空选择
                            </button>
                          </div>
                        </div>
                        {(selectedMeeting.actions ?? []).length ? (
                          <div className="meeting-share-action-list">
                            {(selectedMeeting.actions ?? []).map((action) => {
                              const edit = shareActionEdits[action.id] ?? {
                                selected: true,
                                assigneeId: action.assigneeId ?? '',
                                dueDate: action.dueDate ?? '',
                              };
                              return (
                                <article className="meeting-share-action-edit" key={action.id}>
                                  <label className="meeting-share-action-choice">
                                    <input
                                      type="checkbox"
                                      aria-label={`加入分享摘要：${action.title}`}
                                      checked={edit.selected}
                                      onChange={(event) => updateShareActionEdit(action.id, { selected: event.target.checked })}
                                      data-testid={`share-action-selected-${action.id}`}
                                    />
                                    <span>{action.title}</span>
                                  </label>
                                  <label>
                                    负责人
                                    <select
                                      aria-label={`分享摘要中 ${action.title} 的负责人`}
                                      value={edit.assigneeId}
                                      onChange={(event) => updateShareActionEdit(action.id, { assigneeId: event.target.value })}
                                      data-testid={`share-action-assignee-${action.id}`}
                                    >
                                      <option value="">未分配</option>
                                      {edit.assigneeId && !members.some((member) => member.id === edit.assigneeId) && (
                                        <option value={edit.assigneeId}>{action.assigneeName || '未分配（待确认）'}</option>
                                      )}
                                      {members.map((member) => (
                                        <option key={member.id} value={member.id}>{member.name}</option>
                                      ))}
                                    </select>
                                  </label>
                                  <label>
                                    截止日期
                                    <input
                                      type="date"
                                      aria-label={`分享摘要中 ${action.title} 的截止日期`}
                                      value={edit.dueDate}
                                      onChange={(event) => updateShareActionEdit(action.id, { dueDate: event.target.value })}
                                      data-testid={`share-action-due-date-${action.id}`}
                                    />
                                  </label>
                                </article>
                              );
                            })}
                          </div>
                        ) : (
                          <p className="meeting-share-action-empty">行动项列表为空，可直接分享会议纪要。</p>
                        )}
                      </section>

                      <section className="meeting-share-action-groups" aria-label="按负责人分组的行动项预览" data-testid="share-action-groups">
                        <h4>按负责人分组预览</h4>
                        {shareActionGroups.length ? shareActionGroups.map((group) => (
                          <div className="meeting-share-action-group" key={group.assigneeId || 'unassigned'} data-testid="share-action-group">
                            <h5>负责人：{group.assigneeName}</h5>
                            <ul>
                              {group.actions.map((action) => (
                                <li key={action.id}>
                                  <span>{action.title}</span>
                                  <span className="meeting-share-action-due-date">
                                    截止时间：{action.dueDate || '待确认'}
                                  </span>
                                  <span className="meeting-share-action-source">来源原句：{action.sourcePassage || '待确认'}</span>
                                  {!action.sourceLocated && <span className="meeting-share-action-source">来源定位：待确认</span>}
                                </li>
                              ))}
                            </ul>
                          </div>
                        )) : (
                          <p className="meeting-share-action-empty">
                            {(selectedMeeting.actions ?? []).length ? '尚未选择行动项。' : '暂无行动事项。'}
                          </p>
                        )}
                      </section>

                      <label className="meeting-share-summary-copy-field">
                        可复制的 Markdown 摘要
                        <textarea
                          ref={shareSummaryRef}
                          aria-label="分享摘要预览"
                          value={shareSummary}
                          readOnly
                          rows={10}
                        />
                      </label>
                      <div className="meeting-share-summary-actions">
                        <button type="button" className="btn btn-primary" onClick={() => void copyShareSummary()}>
                          <Check size={14} /> 复制摘要
                        </button>
                        {shareCopyMessage && <span role="status">{shareCopyMessage}</span>}
                      </div>
                    </div>
                  )}
                </section>

                <section className="panel meeting-agenda" aria-label="会议议程">
                  <div className="panel-header">
                    <div>
                      <h3>会议议程</h3>
                      <span className="muted">设置讨论顺序、负责人和预计时长。</span>
                    </div>
                    <div className="meeting-agenda-header-actions">
                      <button
                        type="button"
                        className="btn btn-outline"
                        onClick={() => void exportAgenda()}
                        disabled={agendaExporting}
                        data-testid="agenda-export"
                      >
                        <Download size={14} /> {agendaExporting ? '正在导出…' : '导出 Markdown'}
                      </button>
                      <button
                        type="button"
                        className="btn btn-primary"
                        onClick={() => {
                          setError('');
                          setAgendaForm({ itemId: '', title: '', ownerId: '', estimatedMinutes: '' });
                        }}
                        disabled={Boolean(agendaForm) || agendaBusy}
                        data-testid="agenda-add"
                      >
                        <Plus size={14} /> 添加议题
                      </button>
                    </div>
                  </div>
                  <div className="meeting-agenda-items" data-testid="agenda-items">
                    {agendaItems.length === 0 && <p className="muted meeting-agenda-empty">暂无议题</p>}
                    {agendaItems.map((item, index) => (
                      <article className="meeting-agenda-item" key={item.id} data-testid="agenda-item">
                        <div className="meeting-agenda-item-content">
                          <h4 data-testid="agenda-item-heading">{item.title}</h4>
                          <div className="meeting-agenda-item-details">
                            <span>{item.ownerName || '未指定负责人'}</span>
                            {item.estimatedMinutes !== null && <span>{item.estimatedMinutes} min</span>}
                          </div>
                        </div>
                        <div className="meeting-agenda-item-actions">
                          <button
                            type="button"
                            className="icon-btn"
                            title="上移议题"
                            aria-label={`上移议题 ${item.title}`}
                            onClick={() => void moveAgendaItem(item, -1)}
                            disabled={index === 0 || agendaBusy || Boolean(agendaForm)}
                            data-testid="agenda-up"
                          >
                            <ArrowUp size={15} />
                          </button>
                          <button
                            type="button"
                            className="icon-btn"
                            title="下移议题"
                            aria-label={`下移议题 ${item.title}`}
                            onClick={() => void moveAgendaItem(item, 1)}
                            disabled={index === agendaItems.length - 1 || agendaBusy || Boolean(agendaForm)}
                            data-testid="agenda-down"
                          >
                            <ArrowDown size={15} />
                          </button>
                          <button
                            type="button"
                            className="icon-btn"
                            title="编辑议题"
                            aria-label={`编辑议题 ${item.title}`}
                            onClick={() => {
                              setError('');
                              setAgendaForm({
                                itemId: item.id,
                                title: item.title,
                                ownerId: item.ownerId ?? '',
                                estimatedMinutes: item.estimatedMinutes === null ? '' : String(item.estimatedMinutes),
                              });
                            }}
                            disabled={agendaBusy || Boolean(agendaForm)}
                            data-testid="agenda-edit"
                          >
                            <Pencil size={14} />
                          </button>
                          <button
                            type="button"
                            className="icon-btn danger"
                            title="删除议题"
                            aria-label={`删除议题 ${item.title}`}
                            onClick={() => void deleteAgendaItem(item)}
                            disabled={agendaBusy || Boolean(agendaForm)}
                            data-testid="agenda-delete"
                          >
                            <Trash2 size={14} />
                          </button>
                        </div>
                        {agendaForm?.itemId === item.id && (
                          <form className="meeting-agenda-form" onSubmit={saveAgendaItem}>
                            <label>
                              议题标题
                              <input
                                type="text"
                                value={agendaForm.title}
                                onChange={(event) => setAgendaForm({ ...agendaForm, title: event.target.value })}
                                required
                                data-testid="agenda-item-title"
                              />
                            </label>
                            <label>
                              负责人
                              <select
                                value={agendaForm.ownerId}
                                onChange={(event) => setAgendaForm({ ...agendaForm, ownerId: event.target.value })}
                                data-testid="agenda-owner"
                              >
                                <option value="">未指定负责人</option>
                                {members.map((member) => (
                                  <option key={member.id} value={member.id}>{member.name} · {member.title}</option>
                                ))}
                              </select>
                            </label>
                            <label>
                              预计时长（分钟）
                              <input
                                type="number"
                                min="0"
                                step="1"
                                value={agendaForm.estimatedMinutes}
                                onChange={(event) => setAgendaForm({ ...agendaForm, estimatedMinutes: event.target.value })}
                                data-testid="agenda-minutes"
                              />
                            </label>
                            <div className="meeting-agenda-form-actions">
                              <button type="submit" className="btn btn-primary" disabled={agendaBusy} data-testid="agenda-save">
                                <Save size={14} /> {agendaBusy ? '正在保存…' : '保存议题'}
                              </button>
                              <button type="button" className="btn btn-outline" onClick={() => setAgendaForm(null)} disabled={agendaBusy}>
                                <X size={14} /> 取消
                              </button>
                            </div>
                          </form>
                        )}
                      </article>
                    ))}
                    {agendaForm && !agendaForm.itemId && (
                      <form className="meeting-agenda-form meeting-agenda-new-form" onSubmit={saveAgendaItem}>
                        <label>
                          议题标题
                          <input
                            type="text"
                            value={agendaForm.title}
                            onChange={(event) => setAgendaForm({ ...agendaForm, title: event.target.value })}
                            required
                            data-testid="agenda-item-title"
                          />
                        </label>
                        <label>
                          负责人
                          <select
                            value={agendaForm.ownerId}
                            onChange={(event) => setAgendaForm({ ...agendaForm, ownerId: event.target.value })}
                            data-testid="agenda-owner"
                          >
                            <option value="">未指定负责人</option>
                            {members.map((member) => (
                              <option key={member.id} value={member.id}>{member.name} · {member.title}</option>
                            ))}
                          </select>
                        </label>
                        <label>
                          预计时长（分钟）
                          <input
                            type="number"
                            min="0"
                            step="1"
                            value={agendaForm.estimatedMinutes}
                            onChange={(event) => setAgendaForm({ ...agendaForm, estimatedMinutes: event.target.value })}
                            data-testid="agenda-minutes"
                          />
                        </label>
                        <div className="meeting-agenda-form-actions">
                          <button type="submit" className="btn btn-primary" disabled={agendaBusy} data-testid="agenda-save">
                            <Save size={14} /> {agendaBusy ? '正在保存…' : '保存议题'}
                          </button>
                          <button type="button" className="btn btn-outline" onClick={() => setAgendaForm(null)} disabled={agendaBusy}>
                            <X size={14} /> 取消
                          </button>
                        </div>
                      </form>
                    )}
                  </div>
                </section>

                <section className="panel meeting-organizer" aria-label="行动项整理方式">
                  <div className="panel-header">
                    <div><h3>整理行动项</h3><span className="muted">模型提取与手工选句是两种独立方式，可随时切换。</span></div>
                  </div>
                  <div className="meeting-mode-select">
                    <label><input type="radio" name="organize-mode" value="model" checked={organizeMode === 'model'} onChange={() => setOrganizeMode('model')} /> 模型提取</label>
                    <label><input type="radio" name="organize-mode" value="manual" checked={organizeMode === 'manual'} onChange={() => setOrganizeMode('manual')} /> 手工选句</label>
                  </div>
                  {organizeMode === 'model' ? (
                    <div className="meeting-mode-details">
                      <p className="muted">通过已配置的模型从正文提取任务。模型未明确识别的负责人和日期保持待确认。</p>
                      <button type="button" className="btn btn-outline" onClick={() => void extractActions()} disabled={!meetingNotes.trim() || saving}>
                        <Sparkles size={14} /> 用模型提取行动项
                      </button>
                    </div>
                  ) : (
                    <div className="meeting-mode-details">
                      <p className="muted">在正文中拖选一句原文，再点“加入候选项”。原文会随任务保留，负责人和日期需手动确认。</p>
                      {selection && <div className="meeting-selected-passage"><strong>已选原文：</strong>“{selection.text}”</div>}
                      <button type="button" className="btn btn-outline" onClick={addSelectedPassage} disabled={!selection}>
                        <Check size={14} /> 加入候选项
                      </button>
                    </div>
                  )}
                </section>

                {drafts.length > 0 && (
                  <section className="panel meeting-candidate-panel">
                    <div className="panel-header">
                      <div><h3>待确认行动项</h3><span className="muted">已勾选 {selectedDrafts.length} / {drafts.length} 项；未勾选项不会创建任务。</span></div>
                      <button
                        type="button"
                        className="btn btn-primary"
                        onClick={() => void confirmTasks()}
                        disabled={!selectedDrafts.length || incompleteSelected || saving}
                        data-testid="confirm-create-tasks"
                      >
                        确认创建 {selectedDrafts.length} 项任务
                      </button>
                    </div>
                    {incompleteSelected && <p className="meeting-pending-hint">勾选项需填写标题、选择负责人和截止日期后才能创建。</p>}
                    <div className="meeting-candidates">
                      {drafts.map((draft, index) => (
                        <article className="meeting-candidate" key={draft.id} data-testid="action-candidate">
                          <div className="meeting-candidate-heading">
                            <label className="meeting-candidate-check">
                              <input
                                type="checkbox"
                                aria-label={`选择行动项 ${index + 1}`}
                                checked={draft.selected}
                                onChange={(event) => updateDraft(draft.id, { selected: event.target.checked })}
                              />
                              <span>选择创建</span>
                            </label>
                            <span className="meeting-origin">{draft.origin === 'model' ? '模型提取' : '手工选句'}</span>
                            <button type="button" className="meeting-passage-link" onClick={() => locatePassage(draft.sourcePassage, draft.sourceStart)}>
                              定位纪要原文
                            </button>
                          </div>
                          <div className="meeting-candidate-fields">
                            <label>行动项标题<input aria-label={`行动项标题 ${index + 1}`} type="text" value={draft.title} onChange={(event) => updateDraft(draft.id, { title: event.target.value })} /></label>
                            <label>负责人<select aria-label={`负责人 ${index + 1}`} value={draft.assigneeId} onChange={(event) => updateDraft(draft.id, { assigneeId: event.target.value })}>
                              <option value="">待确认，请选择负责人</option>
                              {members.map((member) => <option key={member.id} value={member.id}>{member.name} · {member.title}</option>)}
                            </select></label>
                            <label>截止日期<input aria-label={`截止日期 ${index + 1}`} type="date" value={draft.dueDate} onChange={(event) => updateDraft(draft.id, { dueDate: event.target.value })} /></label>
                          </div>
                          <blockquote className="meeting-source-passage">{draft.sourcePassage}</blockquote>
                        </article>
                      ))}
                    </div>
                  </section>
                )}

                {createdResults.length > 0 && (
                  <section className="panel meeting-created-results" aria-label="创建结果">
                    <div className="panel-header"><div><h3>任务已创建</h3><span className="muted">{createdResults.length} 项任务已加入项目任务列表。</span></div>
                      <button type="button" className="btn btn-outline" onClick={() => setPage('tasks')}>打开项目任务列表 <ArrowUpRight size={14} /></button>
                    </div>
                    {createdResults.map((task) => (
                      <div className="meeting-created-result" key={task.id}>
                        <span>{task.title}</span>
                        <a href={`#project-task-${task.id}`} onClick={() => openTask(task)}>打开任务链接 <ArrowUpRight size={14} /></a>
                      </div>
                    ))}
                  </section>
                )}
              </>
            ) : (
              <section className="panel meeting-empty"><h3>新建一篇会议纪要</h3><p className="muted">添加标题和日期后，粘贴正文并整理可执行的行动项。</p></section>
            )}
          </div>
        </div>
      ) : (
        <section className="panel meeting-task-list">
          <div className="panel-header">
            <div><h3>项目任务列表</h3><span className="muted">当前筛选结果 {visibleTasks.length} 项任务。</span></div>
            <div className="meeting-task-list-tools">
              <label>当前项目
                <select aria-label="筛选项目" value={taskProjectId} onChange={(event) => setTaskProjectId(event.target.value)}>
                  {meetings.map((meeting) => <option key={meeting.id} value={meeting.id}>{meeting.title}</option>)}
                </select>
              </label>
              <label>开始状态
                <select aria-label="按开始状态筛选" value={taskReadinessFilter}
                  onChange={(event) => setTaskReadinessFilter(event.target.value as TaskReadinessFilter)}>
                  <option value="all">全部任务</option>
                  <option value="waiting">等待前置</option>
                  <option value="ready">可以开始</option>
                </select>
              </label>
              <div role="group" aria-label="任务排序方式">
                <button type="button" className={`btn ${taskOrderMode === 'creation' ? 'btn-primary' : 'btn-outline'}`}
                  aria-pressed={taskOrderMode === 'creation'} onClick={() => setTaskOrderMode('creation')}>创建顺序</button>
                <button type="button" className={`btn ${taskOrderMode === 'dependency' ? 'btn-primary' : 'btn-outline'}`}
                  aria-pressed={taskOrderMode === 'dependency'} onClick={() => setTaskOrderMode('dependency')}>依赖顺序</button>
              </div>
              <button type="button" className="btn btn-outline" onClick={() => void refreshData()} disabled={loading}>刷新列表</button>
            </div>
          </div>
          <p className="muted">可从现有项目选择一项或多项任务保存为模板，之后在新建项目时套用。</p>
          <div className="meeting-task-template-tools">
            <ProjectTemplatePicker
              workspaceId={workspaceId}
              projectId={taskProjectId || undefined}
              projectStartDate={selectedTaskProject?.meetingDate ?? ''}
              actorId={currentActor.id}
              members={members}
              templateRevision={templateRevision}
              onApplied={(created) => {
                setTasks((current) => [...created, ...current]);
                setCreatedResults(created);
                setNotice(`已创建 ${created.length} 项任务，可在下方任务列表中编辑。`);
              }}
            />
            <button type="button" className="btn btn-outline" onClick={() => {
              setSaveTemplateOpen((open) => !open);
              setTemplateSourceProjectId(taskProjectId);
              setTemplateTaskIds([]);
              setError('');
              setNotice('');
            }}>
              {saveTemplateOpen ? '取消保存模板' : '从项目任务创建模板'}
            </button>
          </div>
          {saveTemplateOpen && <form className="meeting-save-template" onSubmit={saveTemplate}>
            <div className="meeting-save-template-fields">
              <label>来源项目
                <select aria-label="来源项目" value={templateSourceProjectId} onChange={(event) => {
                  setTemplateSourceProjectId(event.target.value);
                  setTemplateTaskIds([]);
                }}>
                  {meetings.map((meeting) => <option key={meeting.id} value={meeting.id}>{meeting.title}</option>)}
                </select>
              </label>
              <label>模板名称
                <input aria-label="模板名称" value={templateName} onChange={(event) => setTemplateName(event.target.value)} placeholder="例如：活动筹备" required />
              </label>
            </div>
            <p className="muted">勾选要保存的任务。分组、说明、检查项、顺序以及所选任务间的前置依赖会保留；新任务默认不分配人员、不复制日期，并从未完成状态开始。评论、工时和运行记录不会带入模板。</p>
            <div className="meeting-save-template-tasks">
              {templateSourceTasks.map((task, index) => {
                const groupedTask = task as ProjectTask & { groupName?: string; section?: string };
                const groupName = groupedTask.groupName ?? groupedTask.section;
                const dependencyCount = task.dependsOnTaskIds?.length ?? 0;
                return <label key={task.id}>
                <input
                  type="checkbox"
                  aria-label={`选择任务 ${index + 1}`}
                  checked={templateTaskIds.includes(task.id)}
                  onChange={(event) => setTemplateTaskIds((current) => event.target.checked
                    ? [...current, task.id]
                    : current.filter((id) => id !== task.id))}
                />
                <span>{groupName ? `${groupName} · ` : ''}{task.title}<small>人员默认不分配，日期不复制{dependencyCount ? ` · 当前有 ${dependencyCount} 项前置依赖` : ''}</small></span>
              </label>;
              })}
              {!templateSourceTasks.length && <span className="muted">来源项目还没有任务。</span>}
            </div>
            <button type="submit" className="btn btn-primary" disabled={!templateName.trim() || !templateTaskIds.length || savingTemplate}>
              {savingTemplate ? '正在保存…' : '保存模板'}
            </button>
          </form>}
          {visibleTasks.length ? visibleTasks.map((task) => {
            const predecessorIds = task.dependsOnTaskIds ?? [];
            const incompletePredecessorCount = predecessorIds.filter((id) =>
              projectTaskById.get(id)?.status !== 'completed',
            ).length;
            const taskProjectTasks = projectTasks.filter((candidate) => candidate.meetingId === task.meetingId);
            const dependencyCycle = editingTaskId === task.id && createsTaskDependencyCycle(
              taskProjectTasks,
              task.id,
              taskEditDependencyIds,
            );
            const readiness = task.status === 'completed'
              ? '已完成'
              : areTaskDependenciesComplete(task, projectTasks)
                ? '可开始'
                : '阻塞中，等待前置任务';
            const eligiblePredecessors = tasks
              .filter((candidate) => candidate.meetingId === task.meetingId && candidate.id !== task.id)
              .sort(compareTasksByCreation);
            return (
            <article className="meeting-task-row" key={task.id} id={`project-task-${task.id}`} data-testid="project-task">
              <div className="meeting-task-copy">
                <a className="meeting-task-title" href={`#project-task-${task.id}`} onClick={() => { setFocusedTaskId(task.id); setDiscussionTaskId(task.id); }}>{task.title}</a>
                {task.groupName && <div className="muted">分组：{task.groupName}</div>}
                <div className="muted">负责人：{task.assigneeName || '未分配'} · 截止日期：{task.dueDate || '未设置'} · 任务排期：{task.startDate && task.endDate ? `${task.startDate} 至 ${task.endDate}` : '未安排'} · 状态：{task.status === 'open' ? '进行中' : '已完成'} · 最近评论：{task.latestCommentAt ? <time dateTime={task.latestCommentAt}>{formatTaskCommentActivityAt(task.latestCommentAt)}</time> : '暂无评论'}</div>
                <div className="meeting-task-dependencies muted">
                  <span>前置任务：</span>
                  {predecessorIds.length
                    ? predecessorIds.map((id) => {
                      const predecessor = projectTaskById.get(id);
                      return predecessor
                        ? <button key={id} type="button" className="meeting-task-predecessor-link"
                          onClick={() => openTask(predecessor)} title={`打开前置任务：${predecessor.title}`}>
                          {predecessor.title} · {predecessor.status === 'completed' ? '已完成' : '未完成'}
                        </button>
                        : <span key={id}>任务已不存在</span>;
                    })
                    : <span>无</span>}
                  <span>· 未完成前置：{incompletePredecessorCount} 项 · 开始条件：</span>
                  <strong className={readiness.startsWith('阻塞中') ? 'meeting-task-blocked' : ''}
                    data-testid="task-readiness">{readiness}</strong>
                </div>
                <div className="muted">会议纪要：{task.meetingTitle}</div>
                {task.sourcePassage && <blockquote className="meeting-source-passage">{task.sourcePassage}</blockquote>}
                {!!task.checklistItems?.length && <div className="meeting-task-checklist"><strong>检查项</strong><ul>{task.checklistItems.map((item, index) => <li key={`${task.id}-check-${index}`}>{item}</li>)}</ul></div>}
              </div>
              <div className="meeting-task-actions">
                <SaveTaskAsTemplateButton task={task} onSave={saveTaskAsTemplate} />
                <button type="button" className="btn btn-outline" aria-expanded={editingTaskId === task.id}
                  onClick={() => editingTaskId === task.id ? setEditingTaskId('') : startTaskEdit(task)}>
                  {editingTaskId === task.id ? '取消编辑' : '编辑任务'}
                </button>
                <button type="button" className="btn btn-outline" onClick={() => void toggleTaskCompleted(task)}>
                  {task.status === 'completed' ? '重新打开任务' : '标记为已完成'}
                </button>
                <button type="button" className="btn btn-outline" aria-expanded={scheduleEditorTaskId === task.id}
                  aria-controls={`task-schedule-${task.id}`} onClick={() => toggleScheduleEditor(task)}>
                  {canEditTaskSchedule ? '调整任务日期' : '查看排期'}
                </button>
                <button type="button" className="btn btn-outline" aria-expanded={expandedTaskId === task.id}
                  aria-controls={`task-time-${task.id}`} onClick={() => setExpandedTaskId((id) => id === task.id ? '' : task.id)}>
                  <Clock3 size={14} /> {expandedTaskId === task.id ? '收起实际用时' : '记录实际用时'}
                </button>
                <button type="button" className="btn btn-outline" aria-expanded={discussionTaskId === task.id}
                  aria-controls={`task-discussion-${task.id}`} onClick={() => setDiscussionTaskId((id) => id === task.id ? '' : task.id)}
                  aria-label={`讨论与附件，评论 ${task.commentCount ?? 0} 条，附件 ${task.attachmentCount ?? 0} 个，未读 ${task.unreadCommentCount ?? 0} 条`}>
                  讨论与附件 <span className="meeting-task-discussion-counts">{task.commentCount ?? 0} 条评论 · {task.attachmentCount ?? 0} 个附件</span>
                  {(task.unreadCommentCount ?? 0) > 0 && <span className="meeting-task-unread-count">未读 {task.unreadCommentCount}</span>}
                </button>
                <button type="button" className="btn btn-outline" onClick={() => openTaskSource(task)}>查看纪要原文</button>
              </div>
              {editingTaskId === task.id && <form className="meeting-task-edit" onSubmit={(event) => {
                event.preventDefault();
                void saveTaskEdits(task);
              }}>
                <label>任务名称
                  <input aria-label="任务名称" value={taskEditTitle} onChange={(event) => setTaskEditTitle(event.target.value)} required />
                </label>
                <label>任务负责人
                  <select aria-label="任务负责人" value={taskEditAssigneeId} onChange={(event) => setTaskEditAssigneeId(event.target.value)} required>
                    <option value="">请选择负责人</option>
                    {members.map((member) => <option key={member.id} value={member.id}>{member.name}</option>)}
                  </select>
                </label>
                <label>任务截止日期
                  <input aria-label={`任务截止日期 ${task.title}`} type="date" value={taskEditDueDate}
                    onChange={(event) => setTaskEditDueDate(event.target.value)} />
                </label>
                <label>任务说明
                  <textarea aria-label="任务说明" value={taskEditDescription} onChange={(event) => setTaskEditDescription(event.target.value)} rows={3} />
                </label>
                <label>检查项
                  <textarea aria-label="检查项" value={taskEditChecklist} onChange={(event) => setTaskEditChecklist(event.target.value)} rows={3} placeholder="每行一项" />
                </label>
                <label>前置任务
                  <select aria-label="前置任务" multiple size={Math.min(Math.max(eligiblePredecessors.length, 3), 6)}
                    value={taskEditDependencyIds}
                    onChange={(event) => setTaskEditDependencyIds(Array.from(event.currentTarget.selectedOptions, (option) => option.value))}>
                    {eligiblePredecessors.map((predecessor) => <option key={predecessor.id} value={predecessor.id}>{predecessor.title}</option>)}
                  </select>
                  <small>按住 Ctrl 或 Command 可选择多个任务；所有前置任务完成后，此任务即可开始。</small>
                </label>
                {dependencyCycle && <p className="meeting-message error" role="alert">这些前置任务会形成循环，请移除其中的任务后再保存。</p>}
                {!!taskEditDependencyIds.length && <div className="meeting-task-edit-dependencies" aria-label="已选前置任务">
                  <strong>已选前置任务</strong>
                  {taskEditDependencyIds.map((dependencyId) => {
                    const predecessor = eligiblePredecessors.find((candidate) => candidate.id === dependencyId);
                    if (!predecessor) return null;
                    return <div className="meeting-task-edit-dependency" key={dependencyId}>
                      <span>{predecessor.title} · {predecessor.status === 'completed' ? '已完成' : '未完成'}</span>
                      <button type="button" className="btn btn-outline"
                        aria-label={`移除前置任务 ${predecessor.title}`}
                        onClick={() => setTaskEditDependencyIds((current) => current.filter((id) => id !== dependencyId))}>
                        移除
                      </button>
                    </div>;
                  })}
                </div>}
                <button type="submit" className="btn btn-primary" disabled={!taskEditTitle.trim() || !taskEditAssigneeId || dependencyCycle || savingTask}>
                  {savingTask ? '正在保存…' : '保存任务'}
                </button>
              </form>}
              {scheduleEditorTaskId === task.id && <form className="meeting-task-schedule" id={`task-schedule-${task.id}`} onSubmit={(event) => {
                event.preventDefault();
                void saveTaskSchedule(task);
              }}>
                <div className="meeting-task-schedule-fields">
                  <label>开始日期
                    <input aria-label={`开始日期 ${task.title}`} type="date" value={scheduleStartDate} disabled={!canEditTaskSchedule}
                      onChange={(event) => setScheduleStartDate(event.target.value)} />
                  </label>
                  <label>结束日期
                    <input aria-label={`结束日期 ${task.title}`} type="date" value={scheduleEndDate} disabled={!canEditTaskSchedule}
                      onChange={(event) => setScheduleEndDate(event.target.value)} />
                  </label>
                </div>
                {canEditTaskSchedule ? <div className="meeting-task-schedule-actions">
                  <button type="submit" className="btn btn-primary" disabled={scheduleSaving}>
                    {scheduleSaving ? '正在保存…' : '保存排期'}
                  </button>
                  <button type="button" className="btn btn-outline" disabled={scheduleSaving || (!scheduleStartDate && !scheduleEndDate)}
                    onClick={() => { setScheduleStartDate(''); setScheduleEndDate(''); }}>
                    清除日期
                  </button>
                </div> : <p className="muted">当前账号仅有查看权限，无法调整任务日期。</p>}
              </form>}
              {expandedTaskId === task.id && <div className="meeting-task-time" id={`task-time-${task.id}`}>
                <TaskTimeEntryPanel
                  workspaceId={workspaceId}
                  task={task}
                  currentActor={currentActor}
                  entries={timeEntries}
                  onStart={onStartTimeEntry}
                  onStop={onStopTimeEntry}
                  onCreate={onCreateTimeEntry}
                  onUpdate={onUpdateTimeEntry}
                  onDelete={onDeleteTimeEntry}
                  onRefresh={onRefreshTimeEntries}
                />
              </div>}
              {discussionTaskId === task.id && <div className="meeting-task-discussion" id={`task-discussion-${task.id}`}>
                <TaskCommentsAttachments
                  workspaceId={workspaceId}
                  task={task}
                  currentActor={currentActor}
                  onCountsChanged={refreshData}
                />
              </div>}
            </article>
          );
          }) : projectTasks.length
            ? <p className="muted">当前筛选条件下没有任务。</p>
            : <p className="muted">还没有项目任务。回到会议纪要，勾选并确认行动项后即可创建。</p>}
        </section>
      )}
    </section>
  );
};
