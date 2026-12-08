import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { ArrowUpRight, CalendarDays, Check, Clock3, FilePlus2, ListChecks, Save, Sparkles } from 'lucide-react';
import { defaultGateway } from '../services/gateway';
import { Meeting, MeetingActionSuggestion, ProjectTask, TimeEntry, WorkspaceMember } from '../types/domain';
import { TaskTimeEntryPanel } from './TaskTimeEntryPanel';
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

const today = () => new Date().toISOString().slice(0, 10);
const draftId = () => `draft_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 7)}`;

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
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [createdResults, setCreatedResults] = useState<ProjectTask[]>([]);
  const [focusedTaskId, setFocusedTaskId] = useState('');
  const [expandedTaskId, setExpandedTaskId] = useState('');
  const [scheduleEditorTaskId, setScheduleEditorTaskId] = useState('');
  const [scheduleStartDate, setScheduleStartDate] = useState('');
  const [scheduleEndDate, setScheduleEndDate] = useState('');
  const [scheduleSaving, setScheduleSaving] = useState(false);
  const [sourceToFocus, setSourceToFocus] = useState<{ meetingId: string; passage: string } | null>(null);
  const notesRef = useRef<HTMLTextAreaElement>(null);
  const selectedMeetingRef = useRef('');
  selectedMeetingRef.current = selectedMeetingId;

  const selectedMeeting = meetings.find((meeting) => meeting.id === selectedMeetingId);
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
        defaultGateway.listProjectTasks(workspaceId),
      ]);
      const requestedId = preferredMeetingId ?? selectedMeetingRef.current;
      const nextSelectedId = nextMeetings.some((meeting) => meeting.id === requestedId)
        ? requestedId
        : nextMeetings[0]?.id ?? '';
      setMeetings(nextMeetings);
      setTasks(nextTasks);
      setSelectedMeetingId(nextSelectedId);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : String(cause));
    } finally {
      setLoading(false);
    }
  }, [workspaceId]);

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
  }, [selectedMeeting?.id]);

  useEffect(() => {
    if (!focusedTaskId || page !== 'tasks') return;
    const row = document.getElementById(`project-task-${focusedTaskId}`);
    if (row) {
      row.scrollIntoView({ behavior: 'smooth', block: 'center' });
      setFocusedTaskId('');
    } else if (!loading) {
      setFocusedTaskId('');
    }
  }, [focusedTaskId, page, tasks, loading]);

  useEffect(() => {
    if (!initialFocusedTaskId) return;
    setPage('tasks');
    setFocusedTaskId(initialFocusedTaskId);
    setExpandedTaskId(initialFocusedTaskId);
  }, [initialFocusedTaskId]);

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

  const createMeeting = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!newMeetingTitle.trim()) return;
    setError('');
    try {
      const created = await defaultGateway.createMeeting(workspaceId, {
        title: newMeetingTitle.trim(),
        meetingDate: newMeetingDate,
        notes: '',
        createdBy: currentActor.id,
      });
      setMeetings((current) => [created, ...current]);
      setSelectedMeetingId(created.id);
      setNewMeetingTitle('');
      setNewMeetingDate(today());
      setNewMeetingOpen(false);
      setPage('meetings');
      setNotice('会议纪要已创建，请粘贴标题和正文。');
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : String(cause));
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
    setFocusedTaskId(task.id);
    setExpandedTaskId(task.id);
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

  const visibleTasks = useMemo(() => tasks, [tasks]);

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
              <button type="button" className="icon-btn" title="新建会议纪要" aria-label="新建会议纪要" onClick={() => setNewMeetingOpen((open) => !open)}>
                <FilePlus2 size={17} />
              </button>
            </div>
            {newMeetingOpen && (
              <form className="meeting-create-form" onSubmit={createMeeting}>
                <label>新纪要标题<input aria-label="新纪要标题" type="text" value={newMeetingTitle} onChange={(event) => setNewMeetingTitle(event.target.value)} required /></label>
                <label>会议日期<input aria-label="新纪要日期" type="date" value={newMeetingDate} onChange={(event) => setNewMeetingDate(event.target.value)} required /></label>
                <button type="submit" className="btn btn-primary">创建会议纪要</button>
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
                    <button type="button" className="btn btn-primary" onClick={() => void saveMeeting()} disabled={!meetingDirty || !meetingTitle.trim() || !meetingDate || saving}>
                      <Save size={14} /> 保存纪要
                    </button>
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
            <div><h3>项目任务列表</h3><span className="muted">当前空间共 {visibleTasks.length} 项任务；会议行动项保留关联纪要和原文。</span></div>
            <button type="button" className="btn btn-outline" onClick={() => void refreshData()} disabled={loading}>刷新列表</button>
          </div>
          {visibleTasks.length ? visibleTasks.map((task) => (
            <article className="meeting-task-row" key={task.id} id={`project-task-${task.id}`} data-testid="project-task">
              <div className="meeting-task-copy">
                <a className="meeting-task-title" href={`#project-task-${task.id}`} onClick={() => setFocusedTaskId(task.id)}>{task.title}</a>
                <div className="muted">负责人：{task.assigneeName} · 截止日期：{task.dueDate} · 任务排期：{task.startDate && task.endDate ? `${task.startDate} 至 ${task.endDate}` : '未安排'} · 状态：{task.status === 'open' ? '进行中' : '已完成'}</div>
                <div className="muted">会议纪要：{task.meetingTitle}</div>
                <blockquote className="meeting-source-passage">{task.sourcePassage}</blockquote>
              </div>
              <div className="meeting-task-actions">
                <button type="button" className="btn btn-outline" aria-expanded={scheduleEditorTaskId === task.id}
                  aria-controls={`task-schedule-${task.id}`} onClick={() => toggleScheduleEditor(task)}>
                  {canEditTaskSchedule ? '调整任务日期' : '查看排期'}
                </button>
                <button type="button" className="btn btn-outline" aria-expanded={expandedTaskId === task.id}
                  aria-controls={`task-time-${task.id}`} onClick={() => setExpandedTaskId((id) => id === task.id ? '' : task.id)}>
                  <Clock3 size={14} /> {expandedTaskId === task.id ? '收起实际用时' : '记录实际用时'}
                </button>
                <button type="button" className="btn btn-outline" onClick={() => openTaskSource(task)}>查看纪要原文</button>
              </div>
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
            </article>
          )) : <p className="muted">还没有项目任务。回到会议纪要，勾选并确认行动项后即可创建。</p>}
        </section>
      )}
    </section>
  );
};
