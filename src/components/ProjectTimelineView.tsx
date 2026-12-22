import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { ArrowLeft, ArrowRight, CalendarDays, ExternalLink, RefreshCw, Save } from 'lucide-react';
import { defaultGateway } from '../services/gateway';
import { Meeting, ProjectTask, TimeEntry, WorkspaceMember } from '../types/domain';
import { areTaskDependenciesComplete } from '../engine/taskDependencies';
import { escapeCsvCell } from '../utils/csv';
import { TaskTimeEntryPanel, TimeEntryEdits, TimeEntryInput } from './TaskTimeEntryPanel';
import { TaskCommentsAttachments } from './TaskCommentsAttachments';
import { MilestoneCalendarView } from './MilestoneCalendarView';

interface ProjectTimelineViewProps {
  workspaceId: string;
  members: WorkspaceMember[];
  currentActor: WorkspaceMember;
  canEdit: boolean;
  timeEntries: TimeEntry[];
  onStartTimeEntry(taskId: string): Promise<void>;
  onStopTimeEntry(entryId: string, description: string): Promise<void>;
  onCreateTimeEntry(input: TimeEntryInput): Promise<void>;
  onUpdateTimeEntry(entryId: string, edits: TimeEntryEdits): Promise<void>;
  onDeleteTimeEntry(entryId: string): Promise<void>;
  onRefreshTimeEntries(): Promise<void>;
  onOpenOriginalTask: (taskId: string) => void;
  onOpenProject?: (projectId: string) => void;
}

type TimelinePeriod = 'week' | 'month';

function dateFromString(value: string): Date {
  const [year, month, day] = value.split('-').map(Number);
  return new Date(year, month - 1, day);
}

function dateString(value: Date): string {
  return `${value.getFullYear()}-${String(value.getMonth() + 1).padStart(2, '0')}-${String(value.getDate()).padStart(2, '0')}`;
}

const today = () => dateString(new Date());

function addDays(value: string, count: number): string {
  const next = dateFromString(value);
  next.setDate(next.getDate() + count);
  return dateString(next);
}

function daysBetween(start: string, end: string): number {
  return Math.round((dateFromString(end).getTime() - dateFromString(start).getTime()) / 86_400_000);
}

function getDates(anchor: string, period: TimelinePeriod): string[] {
  const anchorDate = dateFromString(anchor);
  const start = new Date(anchorDate);
  if (period === 'month') {
    start.setDate(1);
  } else {
    const mondayOffset = (start.getDay() + 6) % 7;
    start.setDate(start.getDate() - mondayOffset);
  }
  const count = period === 'month'
    ? new Date(start.getFullYear(), start.getMonth() + 1, 0).getDate()
    : 7;
  return Array.from({ length: count }, (_, index) => {
    const day = new Date(start);
    day.setDate(start.getDate() + index);
    return dateString(day);
  });
}

function formatRange(dates: string[], period: TimelinePeriod): string {
  const first = dateFromString(dates[0]);
  if (period === 'month') return `${first.getFullYear()} 年 ${first.getMonth() + 1} 月`;
  const last = dateFromString(dates[dates.length - 1]);
  return `${first.getFullYear()}年${first.getMonth() + 1}月${first.getDate()}日 – ${last.getMonth() + 1}月${last.getDate()}日`;
}

function matchesDateRange(task: ProjectTask, startDate: string, endDate: string): boolean {
  const dueInRange = Boolean(task.dueDate && (!startDate || task.dueDate >= startDate) && (!endDate || task.dueDate <= endDate));
  const scheduleInRange = Boolean(task.startDate && task.endDate &&
    (!startDate || task.endDate >= startDate) && (!endDate || task.startDate <= endDate));
  return dueInRange || scheduleInRange;
}

function hasDependencyCycle(tasks: ProjectTask[], taskId: string, dependencyIds: string[]): boolean {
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

export const ProjectTimelineView: React.FC<ProjectTimelineViewProps> = ({
  workspaceId,
  members,
  currentActor,
  canEdit,
  timeEntries,
  onStartTimeEntry,
  onStopTimeEntry,
  onCreateTimeEntry,
  onUpdateTimeEntry,
  onDeleteTimeEntry,
  onRefreshTimeEntries,
  onOpenOriginalTask,
  onOpenProject,
}) => {
  const [tasks, setTasks] = useState<ProjectTask[]>([]);
  const [meetings, setMeetings] = useState<Meeting[]>([]);
  const [period, setPeriod] = useState<TimelinePeriod>('week');
  const [anchorDate, setAnchorDate] = useState(today);
  const [projectId, setProjectId] = useState('all');
  const [assigneeId, setAssigneeId] = useState('all');
  const [status, setStatus] = useState<'all' | ProjectTask['status']>('all');
  const [filterStartDate, setFilterStartDate] = useState('');
  const [filterEndDate, setFilterEndDate] = useState('');
  const [selectedTaskId, setSelectedTaskId] = useState('');
  const [selectedHoursMemberId, setSelectedHoursMemberId] = useState('all');
  const [selectedTimeEntryId, setSelectedTimeEntryId] = useState('');
  const [draftStartDate, setDraftStartDate] = useState('');
  const [draftEndDate, setDraftEndDate] = useState('');
  const [draftDueDate, setDraftDueDate] = useState('');
  const [draftDependencyIds, setDraftDependencyIds] = useState<string[]>([]);
  const [loading, setLoading] = useState(true);
  const [refreshingAll, setRefreshingAll] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');

  const refreshTasks = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const [nextTasks, nextMeetings] = await Promise.all([
        defaultGateway.listProjectTasks(workspaceId, currentActor.id),
        defaultGateway.listMeetings(workspaceId),
      ]);
      setTasks(nextTasks);
      setMeetings(nextMeetings);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : String(cause));
    } finally {
      setLoading(false);
    }
  }, [currentActor.id, workspaceId]);

  useEffect(() => { void refreshTasks(); }, [refreshTasks]);

  const dates = useMemo(() => getDates(anchorDate, period), [anchorDate, period]);
  const projects = useMemo(() => {
    return meetings.map((meeting) => ({ id: meeting.id, title: meeting.title }));
  }, [meetings]);
  const hasDateFilter = Boolean(filterStartDate || filterEndDate);
  const dateRangeInvalid = Boolean(filterStartDate && filterEndDate && filterStartDate > filterEndDate);
  const rangeStart = hasDateFilter ? filterStartDate : dates[0];
  const rangeEnd = hasDateFilter ? filterEndDate : dates[dates.length - 1];
  const filteredTasks = useMemo(() => tasks.filter((task) =>
    (projectId === 'all' || task.meetingId === projectId) &&
      (assigneeId === 'all' || task.assigneeId === assigneeId) &&
      (status === 'all' || task.status === status))
    .sort((left, right) => left.dueDate.localeCompare(right.dueDate) ||
      left.title.localeCompare(right.title, 'zh-CN') || left.id.localeCompare(right.id)), [tasks, assigneeId, projectId, status]);
  const visibleTasks = useMemo(() => filteredTasks.filter((task) =>
    !dateRangeInvalid && matchesDateRange(task, rangeStart, rangeEnd)), [filteredTasks, dateRangeInvalid, rangeStart, rangeEnd]);
  const visibleTaskIds = useMemo(() => new Set(visibleTasks.map((task) => task.id)), [visibleTasks]);
  const loggedHoursByTaskId = useMemo(() => {
    const totals = new Map<string, number>();
    timeEntries.filter((entry) => entry.workspaceId === workspaceId && entry.status === 'completed').forEach((entry) => {
      totals.set(entry.taskId, (totals.get(entry.taskId) ?? 0) + entry.durationMinutes / 60);
    });
    return totals;
  }, [timeEntries, workspaceId]);
  const loggedHours = (taskId: string) => loggedHoursByTaskId.get(taskId) ?? 0;
  const recentTimeEntries = useMemo(() => {
    const endDate = today();
    const startDate = addDays(endDate, -6);
    return timeEntries
      .filter((entry) => entry.workspaceId === workspaceId &&
        (projectId === 'all' || entry.projectId === projectId) &&
        entry.date >= startDate && entry.date <= endDate)
      .sort((left, right) => right.date.localeCompare(left.date) || right.createdAt.localeCompare(left.createdAt));
  }, [timeEntries, workspaceId, projectId]);
  const recentMemberSummaries = useMemo(() => members
    .filter((member) => member.workspaceId === workspaceId)
    .map((member) => {
      const entries = recentTimeEntries.filter((entry) => entry.memberId === member.id);
      const completedMinutes = entries
        .filter((entry) => entry.status === 'completed')
        .reduce((total, entry) => total + entry.durationMinutes, 0);
      return { member, entries, completedMinutes };
    })
    .sort((left, right) => left.member.name.localeCompare(right.member.name, 'zh-CN')),
  [members, recentTimeEntries, workspaceId]);
  const visibleRecentTimeEntries = selectedHoursMemberId === 'all'
    ? recentTimeEntries
    : recentTimeEntries.filter((entry) => entry.memberId === selectedHoursMemberId);
  const selectedTimeEntry = visibleRecentTimeEntries.find((entry) => entry.id === selectedTimeEntryId) ?? null;
  const getPredecessors = (task: ProjectTask) => {
    const projectTasks = tasks.filter((candidate) => candidate.meetingId === task.meetingId);
    return (task.dependsOnTaskIds ?? [])
      .map((id) => projectTasks.find((candidate) => candidate.id === id))
      .filter((predecessor): predecessor is ProjectTask => Boolean(predecessor));
  };
  const getUnresolvedPredecessors = (task: ProjectTask) => getPredecessors(task)
    .filter((predecessor) => predecessor.status !== 'completed');
  const isTaskBlocked = (task: ProjectTask) => task.status !== 'completed' &&
    !areTaskDependenciesComplete(task, tasks.filter((candidate) => candidate.meetingId === task.meetingId));
  const unscheduledTasks = filteredTasks.filter((task) =>
    (!task.startDate || !task.endDate) && (!hasDateFilter || visibleTaskIds.has(task.id)));
  const availableTaskIds = new Set([...visibleTaskIds, ...unscheduledTasks.map((task) => task.id)]);
  const scheduledTasks = visibleTasks.filter((task) => matchesDateRange(task, dates[0], dates[dates.length - 1]));
  const visibleMilestones = meetings.filter((meeting) =>
    (projectId === 'all' || meeting.id === projectId) &&
    meeting.meetingDate >= dates[0] && meeting.meetingDate <= dates[dates.length - 1]);
  const selectedTask = filteredTasks.find((task) => task.id === selectedTaskId && availableTaskIds.has(task.id)) ?? null;
  const selectedProjectTasks = selectedTask
    ? tasks.filter((task) => task.meetingId === selectedTask.meetingId)
    : [];
  const detailDependencyIds = canEdit ? draftDependencyIds : selectedTask?.dependsOnTaskIds ?? [];
  const selectedPredecessors = selectedTask
    ? detailDependencyIds
      .map((id) => selectedProjectTasks.find((task) => task.id === id))
      .filter((predecessor): predecessor is ProjectTask => Boolean(predecessor))
    : [];
  const unfinishedPredecessorCount = selectedTask
    ? detailDependencyIds.filter((id) => selectedProjectTasks.find((task) => task.id === id)?.status !== 'completed').length
    : 0;
  const draftDependencyCycle = selectedTask && hasDependencyCycle(selectedProjectTasks, selectedTask.id, draftDependencyIds);
  const eligiblePredecessors = selectedProjectTasks
    .filter((task) => task.id !== selectedTaskId)
    .sort((left, right) => (left.taskOrder ?? 0) - (right.taskOrder ?? 0) || left.title.localeCompare(right.title, 'zh-CN'));
  const dependenciesMatch = selectedTask && (selectedTask.dependsOnTaskIds ?? []).length === draftDependencyIds.length &&
    (selectedTask.dependsOnTaskIds ?? []).every((id) => draftDependencyIds.includes(id));
  const readiness = selectedTask?.status === 'completed'
    ? '已完成'
    : selectedTask && unfinishedPredecessorCount === 0
      ? '可开始'
      : '等待前置任务';
  const draftInvalid = !draftDueDate || Boolean(draftStartDate) !== Boolean(draftEndDate) ||
    Boolean(draftStartDate && draftEndDate && draftStartDate > draftEndDate);
  const draftChanged = selectedTask && (
    (selectedTask.startDate ?? '') !== draftStartDate || (selectedTask.endDate ?? '') !== draftEndDate ||
    selectedTask.dueDate !== draftDueDate || !dependenciesMatch
  );

  useEffect(() => {
    if (selectedTaskId && !selectedTask) setSelectedTaskId('');
  }, [selectedTaskId, selectedTask]);

  const openTask = (task: ProjectTask) => {
    if (!availableTaskIds.has(task.id)) {
      onOpenOriginalTask(task.id);
      return;
    }
    setSelectedTaskId(task.id);
    setDraftStartDate(task.startDate ?? '');
    setDraftEndDate(task.endDate ?? '');
    setDraftDueDate(task.dueDate ?? '');
    setDraftDependencyIds(task.dependsOnTaskIds ?? []);
    setError('');
    setNotice('');
  };

  const saveSchedule = async (task: ProjectTask, startDate: string | null, endDate: string | null, successNotice: string) => {
    if (!canEdit) return;
    setSaving(true);
    setError('');
    setNotice('');
    try {
      const updated = await defaultGateway.updateProjectTaskSchedule(
        workspaceId, task.id, currentActor.id, startDate, endDate,
      );
      setTasks((current) => current.map((candidate) => candidate.id === updated.id ? updated : candidate));
      if (selectedTaskId === task.id) {
        setDraftStartDate(updated.startDate ?? '');
        setDraftEndDate(updated.endDate ?? '');
      }
      setNotice(successNotice);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : String(cause));
    } finally {
      setSaving(false);
    }
  };

  const saveDueDate = async (task: ProjectTask, dueDate: string) => {
    if (!canEdit) return;
    setSaving(true);
    setError('');
    setNotice('');
    try {
      const updated = await defaultGateway.updateProjectTask(workspaceId, task.id, currentActor.id, { dueDate });
      setTasks((current) => current.map((candidate) => candidate.id === updated.id ? updated : candidate));
      if (!dates.includes(updated.dueDate)) setAnchorDate(updated.dueDate);
      if (selectedTaskId === task.id) setDraftDueDate(updated.dueDate);
      setNotice(`“${task.title}”的截止日期已调整至 ${updated.dueDate}。`);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : String(cause));
    } finally {
      setSaving(false);
    }
  };

  const saveDraft = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!selectedTask || draftInvalid) return;
    setSaving(true);
    setError('');
    setNotice('');
    try {
      const updated = await defaultGateway.updateProjectTask(workspaceId, selectedTask.id, currentActor.id, {
        dueDate: draftDueDate,
        startDate: draftStartDate || null,
        endDate: draftEndDate || null,
        dependsOnTaskIds: draftDependencyIds,
      });
      setTasks((current) => current.map((candidate) => candidate.id === updated.id ? updated : candidate));
      setDraftStartDate(updated.startDate ?? '');
      setDraftEndDate(updated.endDate ?? '');
      setDraftDueDate(updated.dueDate);
      setDraftDependencyIds(updated.dependsOnTaskIds ?? []);
      if (updated.dueDate !== selectedTask.dueDate && !dates.includes(updated.dueDate)) {
        setAnchorDate(updated.dueDate);
      }
      setNotice('任务日期和前置关系已更新。');
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : String(cause));
    } finally {
      setSaving(false);
    }
  };

  const handleDrop = (event: React.DragEvent, date: string) => {
    event.preventDefault();
    event.stopPropagation();
    const deadlineTaskId = event.dataTransfer.getData('application/x-orgflow-task-deadline');
    const taskId = deadlineTaskId || event.dataTransfer.getData('application/x-orgflow-task') || event.dataTransfer.getData('text/plain');
    const draggedTask = tasks.find((task) => task.id === taskId);
    if (!draggedTask || !canEdit) return;
    if (deadlineTaskId) {
      void saveDueDate(draggedTask, date);
      return;
    }
    const duration = draggedTask.startDate && draggedTask.endDate
      ? daysBetween(draggedTask.startDate, draggedTask.endDate)
      : 0;
    const endDate = addDays(date, duration);
    openTask(draggedTask);
    setDraftStartDate(date);
    setDraftEndDate(endDate);
    void saveSchedule(draggedTask, date, endDate, `“${draggedTask.title}”已调整至 ${date}。`);
  };

  const handleRowDrop = (event: React.DragEvent<HTMLDivElement>) => {
    const row = event.currentTarget;
    const bounds = row.getBoundingClientRect();
    const label = row.querySelector<HTMLElement>('.timeline-task-label, .timeline-empty-label');
    const labelWidth = label?.getBoundingClientRect().width ?? 0;
    const dayWidth = (bounds.width - labelWidth) / dates.length;
    if (dayWidth <= 0) return;
    const index = Math.max(0, Math.min(dates.length - 1, Math.floor((event.clientX - bounds.left - labelWidth) / dayWidth)));
    handleDrop(event, dates[index]);
  };

  const movePeriod = (direction: number) => {
    const next = dateFromString(anchorDate);
    if (period === 'month') {
      next.setDate(1);
      next.setMonth(next.getMonth() + direction);
    } else {
      next.setDate(next.getDate() + direction * 7);
    }
    setAnchorDate(dateString(next));
  };

  const periodStart = dates[0];
  const periodEnd = dates[dates.length - 1];
  const clearFilters = () => {
    setProjectId('all');
    setAssigneeId('all');
    setStatus('all');
    setFilterStartDate('');
    setFilterEndDate('');
    setPeriod('week');
    setAnchorDate(today());
  };
  const refreshAll = async () => {
    setRefreshingAll(true);
    try {
      const results = await Promise.allSettled([refreshTasks(), onRefreshTimeEntries()]);
      const timeRefresh = results[1];
      if (timeRefresh.status === 'rejected') {
        setError(timeRefresh.reason instanceof Error ? timeRefresh.reason.message : String(timeRefresh.reason));
      }
    } finally {
      setRefreshingAll(false);
    }
  };
  const exportCsv = () => {
    if (loading || refreshingAll || dateRangeInvalid || !visibleTasks.length) return;
    const headers = ['项目', '任务', '负责人', '状态', '开始日期', '结束日期', '截止日期', '已记录工时（小时）'];
    const rows = visibleTasks.map((task) => [
      task.meetingTitle,
      task.title,
      task.assigneeName,
      task.status === 'completed' ? '已完成' : '进行中',
      task.startDate ?? '',
      task.endDate ?? '',
      task.dueDate,
      loggedHours(task.id).toFixed(2),
    ]);
    const csv = [headers, ...rows].map((row) => row.map(escapeCsvCell).join(',')).join('\r\n');
    const blob = new Blob([`\uFEFF${csv}`], { type: 'text/csv;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = `项目日历-${rangeStart || '不限'}-${rangeEnd || '不限'}.csv`;
    link.click();
    URL.revokeObjectURL(url);
  };
  const gridTemplateColumns = `minmax(190px, 230px) repeat(${dates.length}, minmax(36px, 1fr))`;
  const dateHeaders = dates.map((date) => {
    const value = dateFromString(date);
    const isWeekend = value.getDay() === 0 || value.getDay() === 6;
    return <div key={date} className={`timeline-day-heading ${isWeekend ? 'weekend' : ''} ${date === today() ? 'today' : ''}`}>
      <span>{['日', '一', '二', '三', '四', '五', '六'][value.getDay()]}</span>
      <strong>{value.getDate()}</strong>
    </div>;
  });

  return (
    <section className="project-timeline-view" aria-label="项目日历">
      <div className="timeline-page-header">
        <div>
          <h2>项目日历</h2>
          <p className="muted">按截止日期查看任务和负责人，临近交付的任务会醒目标记。</p>
        </div>
        <div className="timeline-filters">
          <label>项目
            <select aria-label="按项目筛选" value={projectId} onChange={(event) => setProjectId(event.target.value)}>
              <option value="all">全部项目</option>
              {projects.map((project) => <option key={project.id} value={project.id}>{project.title}</option>)}
            </select>
          </label>
          <label>负责人
            <select aria-label="按负责人筛选" value={assigneeId} onChange={(event) => setAssigneeId(event.target.value)}>
              <option value="all">全部成员</option>
              {members.map((member) => <option key={member.id} value={member.id}>{member.name}</option>)}
            </select>
          </label>
          <label>状态
            <select aria-label="按状态筛选" value={status} onChange={(event) => setStatus(event.target.value as typeof status)}>
              <option value="all">全部状态</option>
              <option value="open">进行中</option>
              <option value="completed">已完成</option>
            </select>
          </label>
          <label>筛选开始日期
            <input aria-label="筛选开始日期" type="date" value={filterStartDate} onChange={(event) => {
              setFilterStartDate(event.target.value);
              if (event.target.value) setAnchorDate(event.target.value);
            }} />
          </label>
          <label>筛选结束日期
            <input aria-label="筛选结束日期" type="date" value={filterEndDate} onChange={(event) => {
              setFilterEndDate(event.target.value);
              if (!filterStartDate && event.target.value) setAnchorDate(event.target.value);
            }} />
          </label>
          <button type="button" className="btn btn-outline" onClick={clearFilters}>清除筛选</button>
          <button type="button" className="btn btn-outline" onClick={exportCsv} disabled={loading || refreshingAll || dateRangeInvalid || !visibleTasks.length}>导出 CSV</button>
          <button type="button" className="btn btn-outline" onClick={() => void refreshAll()} disabled={loading || refreshingAll}>
            <RefreshCw size={14} /> 刷新
          </button>
        </div>
      </div>

      {error && <p className="timeline-message error" role="alert">{error}</p>}
      {dateRangeInvalid && <p className="timeline-message error" role="alert">筛选结束日期不能早于开始日期。</p>}
      {notice && <p className="timeline-message" role="status">{notice}</p>}
      {!loading && <p className="muted">符合日期范围的任务：{visibleTasks.length} 项。CSV 包含全部筛选结果，日历按当前周或月展示。</p>}

      <MilestoneCalendarView
        workspaceId={workspaceId}
        projects={meetings}
        tasks={tasks}
        filters={{
          projectId, assigneeId, status,
          startDate: hasDateFilter ? filterStartDate : today(),
          endDate: hasDateFilter ? filterEndDate : addDays(today(), 6),
        }}
        loading={loading}
        refreshing={refreshingAll}
        error={error}
        onSelectRange={(days) => {
          setFilterStartDate(today());
          setFilterEndDate(addDays(today(), days - 1));
          setAnchorDate(today());
        }}
        onOpenTask={onOpenOriginalTask}
        onOpenProject={onOpenProject}
      />

      <div className="timeline-period-toolbar">
        <div className="timeline-period-switch" aria-label="日历视图">
          <button type="button" className={period === 'week' ? 'active' : ''} onClick={() => setPeriod('week')}>周</button>
          <button type="button" className={period === 'month' ? 'active' : ''} onClick={() => setPeriod('month')}>月</button>
        </div>
        <div className="timeline-range-controls">
          <button type="button" className="icon-btn" title="上一时间段" aria-label="上一时间段" onClick={() => movePeriod(-1)}><ArrowLeft size={16} /></button>
          <strong>{formatRange(dates, period)}</strong>
          <button type="button" className="icon-btn" title="下一时间段" aria-label="下一时间段" onClick={() => movePeriod(1)}><ArrowRight size={16} /></button>
          <button type="button" className="btn btn-outline" onClick={() => setAnchorDate(today())}><CalendarDays size={14} /> 今天</button>
        </div>
      </div>

      {!canEdit && <p className="timeline-readonly-note">当前账号仅有查看权限，无法调整任务日期。</p>}

      <div className="timeline-content-grid">
        <section className="panel timeline-board-panel" aria-label="任务日历">
          <div className="timeline-board-scroll">
            <div className="timeline-board" style={{ minWidth: `${230 + dates.length * 36}px` }}>
              <div className="timeline-grid-row timeline-grid-heading" style={{ gridTemplateColumns }}>
                <div className="timeline-task-heading">任务与项目里程碑</div>
                {dateHeaders}
              </div>
              {scheduledTasks.map((task) => {
                const hasVisibleSchedule = Boolean(task.startDate && task.endDate && task.endDate >= periodStart && task.startDate <= periodEnd);
                const visibleStart = hasVisibleSchedule
                  ? (task.startDate! < periodStart ? periodStart : task.startDate!)
                  : task.dueDate;
                const visibleEnd = hasVisibleSchedule
                  ? (task.endDate! > periodEnd ? periodEnd : task.endDate!)
                  : task.dueDate;
                const firstDayIndex = daysBetween(periodStart, visibleStart);
                const lastDayIndex = daysBetween(periodStart, visibleEnd);
                const taskGridColumn = `${firstDayIndex + 2} / ${lastDayIndex + 3}`;
                const daysUntilDue = daysBetween(today(), task.dueDate);
                const dueDateInPeriod = task.dueDate >= periodStart && task.dueDate <= periodEnd;
                const isDueSoon = task.status !== 'completed' && daysUntilDue <= 3;
                const isBlocked = isTaskBlocked(task);
                const unresolvedPredecessors = getUnresolvedPredecessors(task);
                return <div
                  key={task.id}
                  className="timeline-grid-row timeline-task-row"
                  style={{ gridTemplateColumns }}
                  onDragOver={(event) => { if (canEdit) event.preventDefault(); }}
                  onDrop={handleRowDrop}
                >
                  <div className="timeline-task-label">
                    <button type="button" className="timeline-task-name" onClick={() => openTask(task)}>{task.title}</button>
                    <span>{task.assigneeName} · {task.status === 'completed' ? '已完成' : '进行中'}</span>
                    <small>已记录工时：{loggedHours(task.id).toFixed(2)} 小时</small>
                    <small className={isDueSoon ? 'timeline-due-label urgent' : 'timeline-due-label'}>截止：{task.dueDate}</small>
                    {isBlocked && <div className="timeline-task-blocking" aria-label="阻塞中，等待前置任务完成">
                      <strong>阻塞中</strong>
                      {unresolvedPredecessors.map((predecessor) => <button key={predecessor.id} type="button"
                        onClick={() => openTask(predecessor)} title={`打开前置任务：${predecessor.title}`}>
                        前置：{predecessor.title}
                      </button>)}
                    </div>}
                  </div>
                  {dates.map((date, index) => <div
                    key={date}
                    className={`timeline-day-cell ${date === today() ? 'today' : ''}`}
                    data-testid="timeline-drop-day"
                    aria-label={`${date} 排期放置区`}
                    style={{ gridColumn: index + 2, gridRow: '1 / 3' }}
                    onDragOver={(event) => { if (canEdit) event.preventDefault(); }}
                    onDrop={(event) => handleDrop(event, date)}
                  />)}
                  <button
                    type="button"
                    className={`timeline-task-bar ${task.status === 'completed' ? 'completed' : ''} ${isDueSoon ? 'due-soon' : ''} ${isBlocked ? 'blocked' : ''} ${!hasVisibleSchedule ? 'deadline-only' : ''}`}
                    data-testid="timeline-task-bar"
                    style={{ gridColumn: taskGridColumn }}
                    title={`${task.title} · ${task.assigneeName} · 截止 ${task.dueDate}${hasVisibleSchedule ? ` · 排期 ${task.startDate} 至 ${task.endDate}` : ''}${isBlocked ? ` · 阻塞中：${unresolvedPredecessors.map(({ title }) => title).join('、') || '等待前置任务'}` : ''}`}
                    draggable={canEdit}
                    onDragStart={(event) => {
                      event.dataTransfer.setData(hasVisibleSchedule ? 'application/x-orgflow-task' : 'application/x-orgflow-task-deadline', task.id);
                      event.dataTransfer.setData('text/plain', task.id);
                      event.dataTransfer.effectAllowed = 'move';
                    }}
                    onClick={() => openTask(task)}
                    aria-label={`${task.title}，${task.assigneeName}，截止 ${task.dueDate}${hasVisibleSchedule ? `，排期 ${task.startDate} 至 ${task.endDate}` : ''}${task.status === 'completed' ? '，已完成' : '，进行中'}${isBlocked ? '，阻塞中，等待前置任务完成' : ''}`}
                  >
                    {hasVisibleSchedule ? task.title : `截止 · ${task.title}`}
                  </button>
                  {hasVisibleSchedule && dueDateInPeriod && <button
                    type="button"
                    className="timeline-deadline-marker"
                    data-testid="timeline-deadline-marker"
                    style={{ gridColumn: daysBetween(periodStart, task.dueDate) + 2, gridRow: 2 }}
                    draggable={canEdit}
                    onDragStart={(event) => {
                      event.dataTransfer.setData('application/x-orgflow-task-deadline', task.id);
                      event.dataTransfer.setData('text/plain', task.id);
                      event.dataTransfer.effectAllowed = 'move';
                    }}
                    onClick={() => openTask(task)}
                    aria-label={`任务截止日期：${task.title}，${task.dueDate}。拖动可调整截止日期`}
                    title={`截止 ${task.dueDate} · 拖动到其他日期可调整截止日期`}
                  >
                    <span aria-hidden="true">●</span>
                  </button>}
                </div>;
              })}
              {visibleMilestones.map((meeting) => {
                const dayIndex = daysBetween(periodStart, meeting.meetingDate);
                return <div
                  key={`milestone-${meeting.id}`}
                  className="timeline-grid-row timeline-milestone-row"
                  style={{ gridTemplateColumns }}
                  aria-label={`项目里程碑：${meeting.title}，${meeting.meetingDate}`}
                >
                  <div className="timeline-milestone-label">
                    <span>项目里程碑</span>
                    <strong>{meeting.title}</strong>
                  </div>
                  {dates.map((date, index) => <div
                    key={date}
                    className={`timeline-day-cell ${date === today() ? 'today' : ''}`}
                    style={{ gridColumn: index + 2, gridRow: 1 }}
                  />)}
                  <button
                    type="button"
                    className="timeline-milestone-marker"
                    data-testid="timeline-milestone"
                    style={{ gridColumn: dayIndex + 2, gridRow: 1 }}
                    aria-label={`项目里程碑：${meeting.title}，${meeting.meetingDate}`}
                    title={`${meeting.title} · 项目里程碑 · ${meeting.meetingDate}`}
                    onClick={() => onOpenProject?.(meeting.id)}
                  >
                    {meeting.title}
                  </button>
                </div>;
              })}
              {!loading && scheduledTasks.length === 0 && <div
                className="timeline-grid-row timeline-task-row timeline-empty-drop-row"
                style={{ gridTemplateColumns }}
                onDragOver={(event) => { if (canEdit) event.preventDefault(); }}
                onDrop={handleRowDrop}
              >
                <div className="timeline-empty-label">{visibleTasks.length ? '当前时间段没有已排期任务' : '当前筛选条件下没有任务'}<br />{visibleTasks.length > 0 && <small>可将未排期任务拖到日期上</small>}</div>
                {dates.map((date, index) => <div
                  key={date}
                  className={`timeline-day-cell ${date === today() ? 'today' : ''}`}
                  data-testid="timeline-drop-day"
                  aria-label={`${date} 排期放置区`}
                  style={{ gridColumn: index + 2, gridRow: 1 }}
                  onDragOver={(event) => { if (canEdit) event.preventDefault(); }}
                  onDrop={(event) => handleDrop(event, date)}
                />)}
              </div>}
            </div>
          </div>
        </section>

        <aside className="timeline-sidebar">
          <section className="panel timeline-unscheduled-panel" aria-label="未排期任务">
            <div className="panel-header">
              <div><h3>未排期</h3><span className="muted">{unscheduledTasks.length} 项 · 可拖至日历</span></div>
            </div>
            <p className="muted timeline-empty-note">{hasDateFilter
              ? '未排期列表和 CSV 均按指定日期范围筛选。'
              : '未设置日期筛选时，未排期列表保留跨期任务；导出仅包含当前日历时间段内任务。'}</p>
            {unscheduledTasks.length ? unscheduledTasks.map((task) => {
              const isBlocked = isTaskBlocked(task);
              const unresolvedPredecessors = getUnresolvedPredecessors(task);
              return <div
                key={task.id}
                className="timeline-unscheduled-task"
                data-testid="timeline-unscheduled-task"
                role="group"
                aria-label={`未排期任务：${task.title}${isBlocked ? '，阻塞中' : ''}`}
                onClick={() => openTask(task)}
                draggable={canEdit}
                onDragStart={(event) => {
                  event.dataTransfer.setData('application/x-orgflow-task', task.id);
                  event.dataTransfer.setData('text/plain', task.id);
                  event.dataTransfer.effectAllowed = 'move';
                }}
                title={canEdit ? '拖到日期上设置开始和结束日期' : task.title}
              >
                <button type="button" className="timeline-unscheduled-open" onClick={() => openTask(task)}>{task.title}</button>
                <span>{task.assigneeName} · {task.status === 'completed' ? '已完成' : '进行中'}</span>
                <small>已记录工时：{loggedHours(task.id).toFixed(2)} 小时</small>
                <small>截止日期：{task.dueDate}</small>
                {isBlocked && <div className="timeline-task-blocking" aria-label="阻塞中，等待前置任务完成">
                  <strong>阻塞中</strong>
                  {unresolvedPredecessors.map((predecessor) => <button key={predecessor.id} type="button"
                    onClick={(event) => { event.stopPropagation(); openTask(predecessor); }} title={`打开前置任务：${predecessor.title}`}>
                    前置：{predecessor.title}
                  </button>)}
                </div>}
              </div>;
            }) : <p className="muted timeline-empty-note">{visibleTasks.length ? '所有任务都已排期。' : '当前筛选条件下没有任务。'}</p>}
          </section>

          <section className="panel timeline-recent-hours" aria-label="近期成员工时">
            <div className="panel-header">
              <div><h3>近期工时</h3><span className="muted">近 7 天 · 选择成员或记录查看详情</span></div>
            </div>
            <div className="timeline-hours-members" role="group" aria-label="按成员查看近期工时">
              <button type="button" className={selectedHoursMemberId === 'all' ? 'active' : ''}
                aria-pressed={selectedHoursMemberId === 'all'} aria-label="查看所有成员的近期工时"
                onClick={() => { setSelectedHoursMemberId('all'); setSelectedTimeEntryId(''); }}>
                <strong>所有成员</strong><small>{recentTimeEntries.length} 条记录</small>
              </button>
              {recentMemberSummaries.map(({ member, entries, completedMinutes }) => <button key={member.id}
                type="button" className={selectedHoursMemberId === member.id ? 'active' : ''}
                aria-pressed={selectedHoursMemberId === member.id} aria-label={`查看${member.name}的近期工时`}
                onClick={() => { setSelectedHoursMemberId(member.id); setSelectedTimeEntryId(''); }}>
                <strong>{member.name}</strong>
                <small>{(completedMinutes / 60).toFixed(2)} 小时 · {entries.length} 条</small>
              </button>)}
            </div>
            {visibleRecentTimeEntries.length ? <div className="timeline-hours-records" aria-label="近期工时记录">
              {visibleRecentTimeEntries.map((entry) => <button key={entry.id} type="button"
                className={`timeline-hours-record${selectedTimeEntryId === entry.id ? ' active' : ''}`}
                aria-pressed={selectedTimeEntryId === entry.id}
                aria-label={`${entry.memberName}，${entry.date}，${entry.taskTitle}，${entry.status === 'running' ? '计时中' : `${entry.durationMinutes} 分钟`}`}
                onClick={() => setSelectedTimeEntryId(entry.id)}>
                <span className="timeline-hours-record-meta"><strong>{entry.memberName}</strong><time dateTime={entry.date}>{entry.date}</time></span>
                <strong className="timeline-hours-record-task">{entry.taskTitle || '未关联任务'}</strong>
                <small>{entry.projectName || '未命名项目'} · {entry.status === 'running' ? '计时中' : `${entry.durationMinutes} 分钟`}</small>
              </button>)}</div> : <p className="muted timeline-empty-note">{selectedHoursMemberId === 'all'
              ? '近 7 天没有工时记录。'
              : `${recentMemberSummaries.find(({ member }) => member.id === selectedHoursMemberId)?.member.name ?? '该成员'}近 7 天没有工时记录。`}</p>}
            {selectedTimeEntry && <article className="timeline-hours-detail" aria-label="工时记录详情">
              <h4>工时记录详情</h4>
              <dl>
                <div><dt>成员</dt><dd>{selectedTimeEntry.memberName}</dd></div>
                <div><dt>日期</dt><dd>{selectedTimeEntry.date}</dd></div>
                <div><dt>时长</dt><dd>{selectedTimeEntry.status === 'running' ? '计时中' : `${selectedTimeEntry.durationMinutes} 分钟`}</dd></div>
                <div><dt>项目</dt><dd>{selectedTimeEntry.projectName || '未命名项目'}</dd></div>
                <div><dt>关联任务</dt><dd>{selectedTimeEntry.taskTitle || '未关联任务'}</dd></div>
              </dl>
              <p>{selectedTimeEntry.description || (selectedTimeEntry.status === 'running' ? '计时尚未停止。' : '未填写工作说明。')}</p>
              {selectedTimeEntry.taskId && <button type="button" className="btn btn-outline timeline-hours-open-task"
                onClick={() => onOpenOriginalTask(selectedTimeEntry.taskId)}>
                打开关联任务：{selectedTimeEntry.taskTitle || '查看任务'} <ExternalLink size={14} />
              </button>}
            </article>}
          </section>

          {selectedTask && <section className="panel timeline-task-details" aria-label="任务详情">
            <div className="panel-header">
              <div><h3>任务详情</h3><span className="muted">{selectedTask.assigneeName} · {selectedTask.status === 'completed' ? '已完成' : '进行中'}</span></div>
              <button type="button" className="icon-btn" title="关闭详情" aria-label="关闭任务详情" onClick={() => setSelectedTaskId('')}>×</button>
            </div>
            <h4>{selectedTask.title}</h4>
            <p className="muted">项目：{selectedTask.meetingTitle}</p>
            {canEdit ? <form onSubmit={saveDraft}>
              <label>截止日期
                <input aria-label="任务截止日期" type="date" value={draftDueDate} required disabled={saving} onChange={(event) => setDraftDueDate(event.target.value)} />
              </label>
              <label>开始日期
                <input aria-label="排期开始日期" type="date" value={draftStartDate} disabled={saving} onChange={(event) => setDraftStartDate(event.target.value)} />
              </label>
              <label>结束日期
                <input aria-label="排期结束日期" type="date" value={draftEndDate} disabled={saving} onChange={(event) => setDraftEndDate(event.target.value)} />
              </label>
              <label>前置任务
                <select aria-label="详情前置任务" multiple size={Math.min(Math.max(eligiblePredecessors.length, 3), 6)}
                  value={draftDependencyIds} disabled={saving}
                  onChange={(event) => setDraftDependencyIds(Array.from(event.currentTarget.selectedOptions, (option) => option.value))}>
                  {eligiblePredecessors.map((predecessor) => <option key={predecessor.id} value={predecessor.id}>{predecessor.title}</option>)}
                </select>
                <small>按住 Ctrl 或 Command 可选择多个任务；所有前置任务完成后，此任务即可开始。</small>
              </label>
              <p className="timeline-task-readiness">开始条件：{readiness}</p>
              {draftInvalid && <p className="timeline-field-error" role="alert">请填写截止日期；排期开始和结束日期需同时填写，且结束日期不能早于开始日期。</p>}
              {draftDependencyCycle && <p className="timeline-field-error" role="alert">这些前置任务会形成循环，请移除其中的任务后再保存。</p>}
              <div className="timeline-detail-actions">
                <button type="submit" className="btn btn-primary" disabled={!draftChanged || draftInvalid || Boolean(draftDependencyCycle) || saving}><Save size={14} /> 保存任务</button>
                <button type="button" className="btn btn-outline" disabled={saving || (!draftStartDate && !draftEndDate)} onClick={() => { setDraftStartDate(''); setDraftEndDate(''); }}>
                  清除日期
                </button>
              </div>
            </form> : <p className="timeline-readonly-dates">截止日期：{selectedTask.dueDate}<br />排期日期：{selectedTask.startDate && selectedTask.endDate
              ? `${selectedTask.startDate} 至 ${selectedTask.endDate}` : '尚未安排'}<br />开始条件：{readiness}</p>}
            <div className="timeline-task-predecessors" aria-label="已设置的前置任务">
              <strong>前置任务 · 未完成 {unfinishedPredecessorCount} 项：</strong>
              {selectedPredecessors.length ? selectedPredecessors.map((predecessor) => <button key={predecessor.id} type="button"
                className={predecessor.status === 'completed' ? 'completed' : 'pending'}
                onClick={() => openTask(predecessor)}>
                {predecessor.title} · {predecessor.status === 'completed' ? '已完成' : '未完成'}
              </button>) : (selectedTask.dependsOnTaskIds ?? []).length
                ? <span>任务已不存在</span> : <span>无</span>}
            </div>
            <button type="button" className="btn btn-outline timeline-original-task" onClick={() => onOpenOriginalTask(selectedTask.id)}>
              打开原任务 <ExternalLink size={14} />
            </button>
            <TaskTimeEntryPanel
              workspaceId={workspaceId}
              task={selectedTask}
              currentActor={currentActor}
              entries={timeEntries}
              onStart={onStartTimeEntry}
              onStop={onStopTimeEntry}
              onCreate={onCreateTimeEntry}
              onUpdate={onUpdateTimeEntry}
              onDelete={onDeleteTimeEntry}
              onRefresh={onRefreshTimeEntries}
            />
            <TaskCommentsAttachments
              workspaceId={workspaceId}
              task={selectedTask}
              currentActor={currentActor}
              onCountsChanged={refreshTasks}
            />
          </section>}
        </aside>
      </div>
    </section>
  );
};
