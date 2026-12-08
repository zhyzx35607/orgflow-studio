import React, { useEffect, useMemo, useState } from 'react';
import { ChevronLeft, ChevronRight, Clock3, Download, Pencil, Play, Plus, Square, Trash2 } from 'lucide-react';
import { ProjectTask, TimeEntry, WorkspaceMember } from '../types/domain';
import { escapeCsvCell } from '../utils/csv';
import './TimeEntriesView.css';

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

interface TimeEntriesViewProps {
  workspaceId: string;
  currentActor: WorkspaceMember;
  members: WorkspaceMember[];
  tasks: ProjectTask[];
  entries: TimeEntry[];
  onStart(taskId: string): Promise<void>;
  onStop(entryId: string, description: string): Promise<void>;
  onCreate(input: TimeEntryInput): Promise<void>;
  onUpdate(entryId: string, input: TimeEntryEdits): Promise<void>;
  onDelete(entryId: string): Promise<void>;
  onRefresh(): Promise<void>;
  onOpenOriginalTask(taskId: string): void;
}

function localDateKey(date: Date): string {
  const year = date.getFullYear();
  const month = String(date.getMonth() + 1).padStart(2, '0');
  const day = String(date.getDate()).padStart(2, '0');
  return `${year}-${month}-${day}`;
}

const today = () => localDateKey(new Date());

function dateAtWeekOffset(anchor: string, offset: number): string {
  const date = new Date(`${anchor}T12:00:00`);
  date.setDate(date.getDate() + offset * 7);
  return localDateKey(date);
}

function weekBounds(anchor: string): { start: string; end: string } {
  const date = new Date(`${anchor}T12:00:00`);
  const dayFromMonday = (date.getDay() + 6) % 7;
  date.setDate(date.getDate() - dayFromMonday);
  const start = localDateKey(date);
  date.setDate(date.getDate() + 7);
  return { start, end: localDateKey(date) };
}

function formatMinutes(minutes: number): string {
  const hours = Math.floor(minutes / 60);
  const remainder = minutes % 60;
  return hours ? `${hours} 小时 ${remainder} 分` : `${remainder} 分`;
}

export const TimeEntriesView: React.FC<TimeEntriesViewProps> = ({
  workspaceId,
  currentActor,
  members,
  tasks,
  entries,
  onStart,
  onStop,
  onCreate,
  onUpdate,
  onDelete,
  onRefresh,
  onOpenOriginalTask,
}) => {
  const [weekAnchor, setWeekAnchor] = useState(today);
  const [memberFilter, setMemberFilter] = useState('all');
  const [projectFilter, setProjectFilter] = useState('all');
  const [selectedTaskId, setSelectedTaskId] = useState('');
  const [formTaskId, setFormTaskId] = useState('');
  const [formDate, setFormDate] = useState(today);
  const [formDuration, setFormDuration] = useState('60');
  const [formDescription, setFormDescription] = useState('');
  const [stopDescriptions, setStopDescriptions] = useState<Record<string, string>>({});
  const [editingEntryId, setEditingEntryId] = useState('');
  const [editDate, setEditDate] = useState('');
  const [editDuration, setEditDuration] = useState('');
  const [editDescription, setEditDescription] = useState('');
  const [now, setNow] = useState(Date.now());
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');

  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 30_000);
    return () => window.clearInterval(timer);
  }, []);

  useEffect(() => {
    if (!tasks.some((task) => task.id === formTaskId)) setFormTaskId(tasks[0]?.id ?? '');
    if (!tasks.some((task) => task.id === selectedTaskId)) setSelectedTaskId(tasks[0]?.id ?? '');
  }, [tasks, formTaskId, selectedTaskId]);

  const { start: weekStart, end: weekEnd } = weekBounds(weekAnchor);
  const taskById = useMemo(() => new Map(tasks.map((task) => [task.id, task])), [tasks]);
  const memberById = useMemo(() => new Map(members.map((member) => [member.id, member])), [members]);
  const taskOptions = useMemo(() => tasks.filter((task) => task.workspaceId === workspaceId), [tasks, workspaceId]);
  const workspaceEntries = useMemo(
    () => entries.filter((entry) => entry.workspaceId === workspaceId),
    [entries, workspaceId],
  );
  const projectOptions = useMemo(() => {
    const projects = new Map<string, string>();
    for (const task of taskOptions) projects.set(task.meetingId, task.meetingTitle);
    for (const entry of workspaceEntries) {
      if (!projects.has(entry.projectId)) projects.set(entry.projectId, entry.projectName);
    }
    return [...projects].map(([id, name]) => ({ id, name }));
  }, [taskOptions, workspaceEntries]);
  const weekEntries = useMemo(() => workspaceEntries.filter((entry) =>
    entry.date >= weekStart && entry.date < weekEnd &&
    (memberFilter === 'all' || entry.memberId === memberFilter) &&
    (projectFilter === 'all' || entry.projectId === projectFilter),
  ), [memberFilter, projectFilter, weekEnd, weekStart, workspaceEntries]);
  const selectedTask = taskById.get(selectedTaskId);
  const ownRunningEntry = workspaceEntries.find((entry) => entry.memberId === currentActor.id && entry.status === 'running');
  const selectedRunningEntry = ownRunningEntry?.taskId === selectedTaskId ? ownRunningEntry : undefined;
  const selectedTaskEntries = workspaceEntries.filter((entry) => entry.taskId === selectedTaskId)
    .sort((left, right) => right.date.localeCompare(left.date) || right.createdAt.localeCompare(left.createdAt));

  useEffect(() => {
    if (ownRunningEntry && taskById.has(ownRunningEntry.taskId)) setSelectedTaskId(ownRunningEntry.taskId);
  }, [ownRunningEntry?.id, taskById]);

  const reportRows = useMemo(() => {
    const groups = new Map<string, { taskId: string; memberId: string; projectName: string; taskTitle: string; minutes: number }>();
    for (const entry of weekEntries) {
      const task = taskById.get(entry.taskId);
      const key = `${entry.projectId}\u0000${entry.memberId}\u0000${entry.taskId}`;
      const group = groups.get(key) ?? {
        taskId: entry.taskId,
        memberId: entry.memberId,
        projectName: task?.meetingTitle ?? entry.projectName,
        taskTitle: task?.title ?? entry.taskTitle,
        minutes: 0,
      };
      group.minutes += entry.status === 'running' && entry.startedAt
        ? Math.max(1, Math.floor((now - new Date(entry.startedAt).getTime()) / 60_000))
        : entry.durationMinutes;
      groups.set(key, group);
    }
    return [...groups.values()].sort((left, right) =>
      left.projectName.localeCompare(right.projectName, 'zh-CN') ||
      (memberById.get(left.memberId)?.name ?? '').localeCompare(memberById.get(right.memberId)?.name ?? '', 'zh-CN') ||
      left.taskTitle.localeCompare(right.taskTitle, 'zh-CN'),
    );
  }, [memberById, now, taskById, weekEntries]);

  const totalMinutes = reportRows.reduce((sum, row) => sum + row.minutes, 0);
  const weekLastDay = localDateKey(new Date(new Date(`${weekEnd}T12:00:00`).getTime() - 24 * 60 * 60 * 1000));
  const weekLabel = `${weekStart} 至 ${weekLastDay}`;

  const runAction = async (
    action: () => Promise<void>,
    success: string,
    refreshAfter = true,
  ): Promise<boolean> => {
    setBusy(true);
    setError('');
    setNotice('');
    try {
      await action();
      if (refreshAfter) await onRefresh();
      setNotice(success);
      return true;
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : String(cause));
      return false;
    } finally {
      setBusy(false);
    }
  };

  const downloadCsv = () => {
    const rows = [
      ['项目', '成员', '任务', '实际用时（分钟）', '实际用时', '周次'],
      ...reportRows.map((row) => [
        row.projectName,
        memberById.get(row.memberId)?.name ?? row.memberId,
        row.taskTitle,
        row.minutes,
        formatMinutes(row.minutes),
        weekLabel,
      ]),
      ['合计', '', '', totalMinutes, formatMinutes(totalMinutes), weekLabel],
    ];
    const csv = `\uFEFF${rows.map((row) => row.map(escapeCsvCell).join(',')).join('\r\n')}`;
    const url = URL.createObjectURL(new Blob([csv], { type: 'text/csv;charset=utf-8' }));
    const link = document.createElement('a');
    link.href = url;
    link.download = `项目周报-${weekStart}.csv`;
    link.click();
    URL.revokeObjectURL(url);
  };

  const submitManualEntry = async (event: React.FormEvent) => {
    event.preventDefault();
    const durationMinutes = Number(formDuration);
    if (!formTaskId || !formDate || !Number.isInteger(durationMinutes) || durationMinutes < 1 || durationMinutes > 1440 || !formDescription.trim()) {
      setError('请填写任务、日期、1 至 1440 分钟的整数时长和工作说明。');
      return;
    }
    const saved = await runAction(() => onCreate({
      taskId: formTaskId,
      date: formDate,
      durationMinutes: Math.round(durationMinutes),
      description: formDescription.trim(),
    }), '已补录工时');
    if (saved) setFormDescription('');
  };

  const beginEdit = (entry: TimeEntry) => {
    setEditingEntryId(entry.id);
    setEditDate(entry.date);
    setEditDuration(String(entry.durationMinutes));
    setEditDescription(entry.description);
  };

  const saveEdit = async (event: React.FormEvent) => {
    event.preventDefault();
    const durationMinutes = Number(editDuration);
    if (!editingEntryId || !editDate || !Number.isInteger(durationMinutes) || durationMinutes < 1 || durationMinutes > 1440 || !editDescription.trim()) {
      setError('请填写有效日期、1 至 1440 分钟的整数时长和工作说明。');
      return;
    }
    const saved = await runAction(() => onUpdate(editingEntryId, {
      date: editDate,
      durationMinutes: Math.round(durationMinutes),
      description: editDescription.trim(),
    }), '记录已更新');
    if (saved) setEditingEntryId('');
  };

  return (
    <section className="time-entries-page">
      <div className="time-entries-heading">
        <div>
          <h2>项目工时周报</h2>
          <p className="muted">记录实际投入，按项目、成员和任务查看本周工时。</p>
        </div>
        <button type="button" className="btn btn-outline" onClick={() => void runAction(onRefresh, '记录已刷新', false)} disabled={busy}>
          <Clock3 size={15} /> 刷新记录
        </button>
      </div>

      {error && <p className="time-entry-message error" role="alert">{error}</p>}
      {notice && <p className="time-entry-message" role="status">{notice}</p>}

      <section className="panel">
        <div className="panel-header time-report-header">
          <div>
            <h3>本周实际用时</h3>
            <span className="muted">{weekLabel} · 合计 {formatMinutes(totalMinutes)}</span>
          </div>
          <div className="time-report-controls">
            <button type="button" className="icon-btn" aria-label="上一周" onClick={() => setWeekAnchor(dateAtWeekOffset(weekAnchor, -1))}><ChevronLeft size={17} /></button>
            <input aria-label="周次" type="date" value={weekAnchor} onChange={(event) => event.target.value && setWeekAnchor(event.target.value)} />
            <button type="button" className="icon-btn" aria-label="下一周" onClick={() => setWeekAnchor(dateAtWeekOffset(weekAnchor, 1))}><ChevronRight size={17} /></button>
            <select aria-label="按成员筛选" value={memberFilter} onChange={(event) => setMemberFilter(event.target.value)}>
              <option value="all">全部成员</option>
              {members.map((member) => <option key={member.id} value={member.id}>{member.name}</option>)}
            </select>
            <select aria-label="按项目筛选" value={projectFilter} onChange={(event) => setProjectFilter(event.target.value)}>
              <option value="all">全部项目</option>
              {projectOptions.map((project) => (
                <option key={project.id} value={project.id}>{project.name}</option>
              ))}
            </select>
            <button type="button" className="btn btn-outline" onClick={downloadCsv}>
              <Download size={14} /> 下载 CSV
            </button>
          </div>
        </div>
        <div className="time-report-table-wrap">
          <table className="time-report-table">
            <thead><tr><th>项目</th><th>成员</th><th>任务</th><th>实际用时</th><th>查看</th></tr></thead>
            <tbody>
              {reportRows.map((row) => (
                <tr key={`${row.taskId}:${row.memberId}`}>
                  <td>{row.projectName}</td>
                  <td>{memberById.get(row.memberId)?.name ?? row.memberId}</td>
                  <td>{row.taskTitle}</td>
                  <td>{formatMinutes(row.minutes)}</td>
                  <td><button type="button" className="time-entry-link" onClick={() => onOpenOriginalTask(row.taskId)}>打开任务</button></td>
                </tr>
              ))}
              {reportRows.length === 0 && <tr><td colSpan={5} className="time-entry-empty">所选周次和成员暂无工时记录。</td></tr>}
            </tbody>
          </table>
        </div>
      </section>

      <div className="time-entry-columns">
        <section id="time-entry-task-detail" className="panel time-entry-detail">
          <div className="panel-header">
            <div><h3>任务用时</h3><span className="muted">选择任务后可开始计时、停止计时或查看相关记录。</span></div>
          </div>
          <label className="time-entry-label">项目任务
            <select aria-label="项目任务" value={selectedTaskId} onChange={(event) => setSelectedTaskId(event.target.value)}>
              {taskOptions.map((task) => <option key={task.id} value={task.id}>{task.meetingTitle} · {task.title}</option>)}
            </select>
          </label>
          {selectedTask ? (
            <>
              <div className="time-entry-task-title"><strong>{selectedTask.title}</strong><span>{selectedTask.meetingTitle}</span></div>
              {selectedRunningEntry ? (
                <div className="time-running-card">
                  <span><i /> 正在计时 · {formatMinutes(Math.max(1, Math.floor((now - new Date(selectedRunningEntry.startedAt ?? '').getTime()) / 60_000)))}</span>
                  <textarea aria-label="停止计时的工作说明" rows={2} placeholder="补充本次工作的说明" value={stopDescriptions[selectedRunningEntry.id] ?? selectedRunningEntry.description} onChange={(event) => setStopDescriptions((current) => ({ ...current, [selectedRunningEntry.id]: event.target.value }))} />
                  <button type="button" className="btn btn-danger" disabled={busy} onClick={() => void runAction(() => onStop(selectedRunningEntry.id, (stopDescriptions[selectedRunningEntry.id] ?? selectedRunningEntry.description).trim()), '计时已停止')}>
                    <Square size={14} /> 停止计时
                  </button>
                </div>
              ) : (
                <button type="button" className="btn btn-primary" disabled={busy || Boolean(ownRunningEntry)} onClick={() => void runAction(() => onStart(selectedTask.id), '已开始计时')}>
                  <Play size={14} /> 开始计时
                </button>
              )}
              {ownRunningEntry && !selectedRunningEntry && <p className="muted">你正在其他任务上计时，请先停止“{taskById.get(ownRunningEntry.taskId)?.title ?? ownRunningEntry.taskTitle}”的计时。</p>}
              <h4 className="time-entry-subheading">该任务的记录</h4>
              {selectedTaskEntries.length ? selectedTaskEntries.map((entry) => (
                <article className="time-entry-record" key={entry.id}>
                  <div className="time-entry-record-meta"><strong>{memberById.get(entry.memberId)?.name ?? entry.memberName}</strong><span>{entry.date} · {entry.status === 'running' ? formatMinutes(Math.max(1, Math.floor((now - new Date(entry.startedAt ?? '').getTime()) / 60_000))) : formatMinutes(entry.durationMinutes)}</span></div>
                  {editingEntryId === entry.id ? (
                    <form className="time-entry-edit-form" onSubmit={(event) => void saveEdit(event)}>
                      <label>日期<input type="date" value={editDate} onChange={(event) => setEditDate(event.target.value)} required /></label>
                      <label>时长（分钟）<input type="number" min="1" max="1440" step="1" value={editDuration} onChange={(event) => setEditDuration(event.target.value)} required /></label>
                      <label>工作说明<textarea rows={2} value={editDescription} onChange={(event) => setEditDescription(event.target.value)} required /></label>
                      <button type="submit" className="btn btn-primary" disabled={busy}>保存</button>
                      <button type="button" className="btn btn-outline" onClick={() => setEditingEntryId('')}>取消</button>
                    </form>
                  ) : <p>{entry.description || '（未填写说明）'}</p>}
                  {entry.memberId === currentActor.id && entry.status !== 'running' && editingEntryId !== entry.id && (
                    <div className="time-entry-record-actions">
                      <button type="button" className="btn btn-outline" onClick={() => beginEdit(entry)}><Pencil size={13} /> 修改</button>
                      <button type="button" className="btn btn-outline" disabled={busy} onClick={() => void runAction(() => onDelete(entry.id), '记录已删除')}><Trash2 size={13} /> 删除</button>
                    </div>
                  )}
                </article>
              )) : <p className="muted">此任务还没有工时记录。</p>}
            </>
          ) : <p className="muted">当前项目暂无可记录工时的任务。</p>}
        </section>

        <section className="panel">
          <div className="panel-header"><div><h3>补录历史用时</h3><span className="muted">为本人补录实际工作日期、时长和说明。</span></div></div>
          <form className="time-entry-create-form" onSubmit={(event) => void submitManualEntry(event)}>
            <label>项目任务
              <select aria-label="补录项目任务" value={formTaskId} onChange={(event) => setFormTaskId(event.target.value)} required>
                {taskOptions.map((task) => <option key={task.id} value={task.id}>{task.meetingTitle} · {task.title}</option>)}
              </select>
            </label>
            <label>工作日期<input type="date" value={formDate} onChange={(event) => setFormDate(event.target.value)} required /></label>
            <label>时长（分钟）<input type="number" min="1" max="1440" step="1" value={formDuration} onChange={(event) => setFormDuration(event.target.value)} required /></label>
            <label>工作说明<textarea rows={4} placeholder="例如：完成接口联调并记录问题" value={formDescription} onChange={(event) => setFormDescription(event.target.value)} required /></label>
            <button type="submit" className="btn btn-accent" disabled={busy || taskOptions.length === 0}><Plus size={14} /> 保存补录</button>
          </form>
        </section>
      </div>
    </section>
  );
};
