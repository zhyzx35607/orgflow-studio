import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Clock3, Pencil, Play, Square, Trash2 } from 'lucide-react';
import { ProjectTask, TimeEntry, WorkspaceMember } from '../types/domain';
import './TaskTimeEntryPanel.css';

export interface TimeEntryInput {
  taskId: string;
  date: string;
  durationMinutes: number;
  description: string;
}

export interface TimeEntryEdits {
  date: string;
  durationMinutes: number;
  description: string;
}

interface TaskTimeEntryPanelProps {
  workspaceId: string;
  task: ProjectTask;
  currentActor: WorkspaceMember;
  entries: TimeEntry[];
  onStart(taskId: string): Promise<void>;
  onStop(entryId: string, description: string): Promise<void>;
  onCreate(input: TimeEntryInput): Promise<void>;
  onUpdate(entryId: string, edits: TimeEntryEdits): Promise<void>;
  onDelete(entryId: string): Promise<void>;
  onRefresh(): Promise<void>;
}

function localDateKey(value = new Date()): string {
  return `${value.getFullYear()}-${String(value.getMonth() + 1).padStart(2, '0')}-${String(value.getDate()).padStart(2, '0')}`;
}

function formatDuration(minutes: number): string {
  const hours = Math.floor(minutes / 60);
  const remainder = minutes % 60;
  return hours ? `${hours} 小时 ${remainder} 分` : `${remainder} 分`;
}

function formatError(cause: unknown): string {
  const message = cause instanceof Error ? cause.message : String(cause);
  try {
    const payload = JSON.parse(message) as { detail?: unknown };
    if (payload && typeof payload.detail === 'string') return payload.detail;
  } catch {
    return message;
  }
  return message;
}

export const TaskTimeEntryPanel: React.FC<TaskTimeEntryPanelProps> = ({
  workspaceId,
  task,
  currentActor,
  entries,
  onStart,
  onStop,
  onCreate,
  onUpdate,
  onDelete,
  onRefresh,
}) => {
  const [date, setDate] = useState(localDateKey);
  const [duration, setDuration] = useState('60');
  const [description, setDescription] = useState('');
  const [stopDescription, setStopDescription] = useState('');
  const [editingEntryId, setEditingEntryId] = useState('');
  const [editDate, setEditDate] = useState('');
  const [editDuration, setEditDuration] = useState('');
  const [editDescription, setEditDescription] = useState('');
  const [now, setNow] = useState(Date.now());
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const runId = useRef(0);

  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 30_000);
    return () => window.clearInterval(timer);
  }, []);

  const taskEntries = useMemo(() => entries
    .filter((entry) => entry.workspaceId === workspaceId && entry.taskId === task.id)
    .sort((left, right) => right.date.localeCompare(left.date) || right.createdAt.localeCompare(left.createdAt)),
  [entries, task.id, workspaceId]);
  const totalDurationMinutes = taskEntries
    .filter((entry) => entry.status === 'completed')
    .reduce((total, entry) => total + entry.durationMinutes, 0);
  const ownRunningEntry = entries.find((entry) =>
    entry.workspaceId === workspaceId && entry.memberId === currentActor.id && entry.status === 'running',
  );
  const selectedRunningEntry = ownRunningEntry?.taskId === task.id ? ownRunningEntry : undefined;
  const taskRunningEntry = taskEntries.find((entry) => entry.status === 'running');
  const canStart = !ownRunningEntry;

  const run = async (operation: () => Promise<void>, success: string): Promise<boolean> => {
    const currentRunId = runId.current + 1;
    runId.current = currentRunId;
    setBusy(true);
    setError('');
    setNotice('');
    try {
      await operation();
      setNotice(success);
      void Promise.resolve().then(() => onRefresh()).catch(() => {
        if (runId.current === currentRunId) {
          setNotice(`${success}列表刷新失败，请刷新页面确认状态后再操作，避免重复提交。`);
        }
      });
      return true;
    } catch (cause) {
      setError(formatError(cause));
      return false;
    } finally {
      setBusy(false);
    }
  };

  const createManualEntry = (event: React.FormEvent) => {
    event.preventDefault();
    const durationMinutes = Number(duration);
    if (!date || !Number.isInteger(durationMinutes) || durationMinutes < 1 || durationMinutes > 1440 || !description.trim()) return;
    void run(async () => {
      await onCreate({ taskId: task.id, date, durationMinutes, description: description.trim() });
    }, '补录记录已保存。').then((saved) => { if (saved) setDescription(''); });
  };

  const beginEdit = (entry: TimeEntry) => {
    setEditingEntryId(entry.id);
    setEditDate(entry.date);
    setEditDuration(String(entry.durationMinutes));
    setEditDescription(entry.description);
  };

  const saveEdit = (event: React.FormEvent) => {
    event.preventDefault();
    const durationMinutes = Number(editDuration);
    if (!editDate || !Number.isInteger(durationMinutes) || durationMinutes < 1 || durationMinutes > 1440 || !editDescription.trim()) return;
    void run(async () => {
      await onUpdate(editingEntryId, { date: editDate, durationMinutes, description: editDescription.trim() });
    }, '工时记录已更新。').then((saved) => { if (saved) setEditingEntryId(''); });
  };

  return (
    <section className="task-time-panel" aria-label={`${task.title} 工时记录`}>
      <header className="task-time-heading">
        <div><h4><Clock3 size={16} /> 实际用时</h4><span>{taskEntries.length} 条记录 · 累计 {formatDuration(totalDurationMinutes)}</span></div>
        {selectedRunningEntry ? <span className="task-time-running-label">正在计时</span> : null}
      </header>

      {error && <p className="task-time-message error" role="alert">{error}</p>}
      {notice && <p className="task-time-message" role="status">{notice}</p>}

      {selectedRunningEntry ? (
        <div className="task-time-running-card">
          <div><strong>当前计时</strong><span>{selectedRunningEntry.startedAt ? `${Math.max(1, Math.floor((now - new Date(selectedRunningEntry.startedAt).getTime()) / 60_000))} 分钟` : '计时中'}</span></div>
          <label>工作说明
            <input aria-label="停止计时工作说明" value={stopDescription} onChange={(event) => setStopDescription(event.target.value)} placeholder="简要说明刚才完成的工作" />
          </label>
          <button type="button" className="btn btn-primary" disabled={busy || !stopDescription.trim()} onClick={() => void run(
            () => onStop(selectedRunningEntry.id, stopDescription.trim()), '计时已停止并保存。',
          ).then((saved) => { if (saved) setStopDescription(''); })}>
            <Square size={14} /> 停止并保存
          </button>
        </div>
      ) : (
        <div className="task-time-start-row">
          <button type="button" className="btn btn-outline" disabled={busy || !canStart} title={ownRunningEntry ? `请先停止“${ownRunningEntry.taskTitle}”的计时` : undefined} onClick={() => void run(
            () => onStart(task.id), '已开始计时；刷新页面后可继续查看。',
          )}>
            <Play size={14} /> {ownRunningEntry ? '已有任务正在计时' : '开始计时'}
          </button>
          {ownRunningEntry && <span className="muted">请先停止“{ownRunningEntry.taskTitle}”的计时。</span>}
          {taskRunningEntry && taskRunningEntry.memberId !== currentActor.id && <span className="muted">{taskRunningEntry.memberName} 正在此任务计时</span>}
        </div>
      )}

      <form className="task-time-manual-form" onSubmit={createManualEntry}>
        <h5>补录历史用时</h5>
        <div className="task-time-form-fields">
          <label>日期<input aria-label="补录日期" type="date" required value={date} onChange={(event) => setDate(event.target.value)} /></label>
          <label>时长（分钟）<input aria-label="补录时长（分钟）" type="number" min="1" max="1440" step="1" required value={duration} onChange={(event) => setDuration(event.target.value)} /></label>
          <label className="task-time-description-field">工作说明<input aria-label="补录工作说明" required maxLength={500} value={description} onChange={(event) => setDescription(event.target.value)} /></label>
          <button type="submit" className="btn btn-primary" disabled={busy || !description.trim()}><Pencil size={14} /> 保存补录</button>
        </div>
      </form>

      <h5 className="task-time-history-heading">记录明细</h5>
      {taskEntries.length ? <div className="task-time-history">
        {taskEntries.map((entry) => (
          <article className="task-time-entry" key={entry.id}>
            {editingEntryId === entry.id ? (
              <form className="task-time-edit-form" onSubmit={saveEdit}>
                <label>日期<input aria-label="修改记录日期" type="date" required value={editDate} onChange={(event) => setEditDate(event.target.value)} /></label>
                <label>时长（分钟）<input aria-label="修改记录时长（分钟）" type="number" min="1" max="1440" step="1" required value={editDuration} onChange={(event) => setEditDuration(event.target.value)} /></label>
                <label>工作说明<input aria-label="修改记录工作说明" required maxLength={500} value={editDescription} onChange={(event) => setEditDescription(event.target.value)} /></label>
                <div className="task-time-entry-actions">
                  <button type="submit" className="btn btn-primary" disabled={busy}>保存修改</button>
                  <button type="button" className="btn btn-outline" onClick={() => setEditingEntryId('')}>取消</button>
                </div>
              </form>
            ) : (
              <>
                <div className="task-time-entry-meta"><strong>{entry.memberName}</strong><span>{entry.date} · {entry.status === 'running' ? '计时中' : formatDuration(entry.durationMinutes)}</span></div>
                <p>{entry.description || (entry.status === 'running' ? '计时尚未停止' : '未填写说明')}</p>
                {entry.memberId === currentActor.id && entry.status === 'completed' && <div className="task-time-entry-actions">
                  <button type="button" className="btn btn-outline" disabled={busy} onClick={() => beginEdit(entry)}><Pencil size={13} /> 修改</button>
                  <button type="button" className="btn btn-outline" disabled={busy} onClick={() => {
                    if (window.confirm('确定删除这条工时记录吗？')) void run(() => onDelete(entry.id), '工时记录已删除。');
                  }}><Trash2 size={13} /> 删除</button>
                </div>}
              </>
            )}
          </article>
        ))}
      </div> : <p className="task-time-empty">此任务还没有实际用时记录。</p>}
    </section>
  );
};
