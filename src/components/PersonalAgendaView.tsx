import React, { useMemo, useState } from 'react';
import { ArrowUpRight, CalendarClock, Check, Circle } from 'lucide-react';
import { ProjectTask } from '../types/domain';
import './PersonalAgendaView.css';

interface PersonalAgendaViewProps {
  tasks: ProjectTask[];
  currentActorId: string;
  loading: boolean;
  error: string;
  onComplete(task: ProjectTask): Promise<void>;
  onReschedule(task: ProjectTask, dueDate: string): Promise<void>;
  onOpenProject(projectId: string, taskId: string): void;
}

interface AgendaSection {
  id: 'overdue' | 'today' | 'upcoming';
  title: string;
  description: string;
  tasks: ProjectTask[];
}

function localDateString(date: Date): string {
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(date.getDate()).padStart(2, '0')}`;
}

function addDays(date: string, count: number): string {
  const [year, month, day] = date.split('-').map(Number);
  const result = new Date(year, month - 1, day);
  result.setDate(result.getDate() + count);
  return localDateString(result);
}

function formatDate(date: string): string {
  const [, month, day] = date.split('-').map(Number);
  return `${month}月${day}日`;
}

export const PersonalAgendaView: React.FC<PersonalAgendaViewProps> = ({
  tasks,
  currentActorId,
  loading,
  error,
  onComplete,
  onReschedule,
  onOpenProject,
}) => {
  const today = localDateString(new Date());
  const horizon = addDays(today, 14);
  const [newDueDates, setNewDueDates] = useState<Record<string, string>>({});
  const [savingTaskId, setSavingTaskId] = useState('');
  const [actionError, setActionError] = useState('');

  const sections = useMemo<AgendaSection[]>(() => {
    const assigned = tasks
      .filter((task) => task.assigneeId === currentActorId && task.status === 'open' && Boolean(task.dueDate))
      .filter((task) => task.dueDate <= horizon)
      .sort((left, right) => left.dueDate.localeCompare(right.dueDate)
        || left.title.localeCompare(right.title, 'zh-CN'));
    return [
      {
        id: 'overdue',
        title: '逾期',
        description: '截止日期已过',
        tasks: assigned.filter((task) => task.dueDate < today),
      },
      {
        id: 'today',
        title: '今天',
        description: '今天需要处理',
        tasks: assigned.filter((task) => task.dueDate === today),
      },
      {
        id: 'upcoming',
        title: '即将到期',
        description: '未来 14 天内到期',
        tasks: assigned.filter((task) => task.dueDate > today),
      },
    ];
  }, [currentActorId, horizon, tasks, today]);

  const runAction = async (task: ProjectTask, action: () => Promise<void>) => {
    setSavingTaskId(task.id);
    setActionError('');
    try {
      await action();
    } catch (cause) {
      setActionError(cause instanceof Error ? cause.message : String(cause));
    } finally {
      setSavingTaskId('');
    }
  };

  const reschedule = (task: ProjectTask) => {
    const dueDate = newDueDates[task.id] ?? addDays(today, 1);
    if (!dueDate || dueDate === task.dueDate) return;
    void runAction(task, async () => {
      await onReschedule(task, dueDate);
      setNewDueDates((current) => {
        const next = { ...current };
        delete next[task.id];
        return next;
      });
    });
  };

  const visibleTaskCount = sections.reduce((count, section) => count + section.tasks.length, 0);

  return (
    <section className="personal-agenda-view" aria-label="个人今日清单">
      <header className="personal-agenda-header">
        <div>
          <h2>个人今日清单</h2>
          <p className="muted">{new Intl.DateTimeFormat('zh-CN', { dateStyle: 'full' }).format(new Date())}</p>
        </div>
        <p className="personal-agenda-total" aria-live="polite">{visibleTaskCount} 项待处理</p>
      </header>

      {error ? <div className="personal-agenda-message" role="alert">清单加载失败：{error}</div> : null}
      {actionError ? <div className="personal-agenda-message" role="alert">任务更新失败：{actionError}</div> : null}
      {loading ? <div className="panel personal-agenda-empty" role="status">正在加载跨项目任务…</div> : null}

      {!loading && !error && sections.map((section) => (
        <section className={`panel personal-agenda-section personal-agenda-${section.id}`} key={section.id}>
          <header className="personal-agenda-section-header">
            <div>
              <h3>{section.title}<span>{section.tasks.length}</span></h3>
              <p className="muted">{section.description}</p>
            </div>
          </header>
          {section.tasks.length ? (
            <ul className="personal-agenda-task-list">
              {section.tasks.map((task) => {
                const dateValue = newDueDates[task.id] ?? addDays(today, 1);
                const saving = savingTaskId === task.id;
                return (
                  <li className="personal-agenda-task" key={task.id}>
                    <button
                      className="personal-agenda-complete"
                      type="button"
                      aria-label={`完成任务：${task.title}`}
                      title="完成任务"
                      disabled={Boolean(savingTaskId)}
                      onClick={() => void runAction(task, () => onComplete(task))}
                    >
                      <Circle className="personal-agenda-open-icon" size={20} aria-hidden="true" />
                      <Check className="personal-agenda-done-icon" size={20} aria-hidden="true" />
                    </button>
                    <div className="personal-agenda-task-main">
                      <strong>{task.title}</strong>
                      <button
                        className="personal-agenda-project-link"
                        type="button"
                        onClick={() => onOpenProject(task.meetingId, task.id)}
                      >
                        {task.meetingTitle}<ArrowUpRight size={14} aria-hidden="true" />
                      </button>
                    </div>
                    <time className="personal-agenda-task-date" dateTime={task.dueDate}>
                      <CalendarClock size={15} aria-hidden="true" />{formatDate(task.dueDate)}
                    </time>
                    <div className="personal-agenda-reschedule">
                      <input
                        aria-label={`为任务“${task.title}”选择新截止日期`}
                        type="date"
                        value={dateValue}
                        onChange={(event) => setNewDueDates((current) => ({ ...current, [task.id]: event.target.value }))}
                        disabled={Boolean(savingTaskId)}
                      />
                      <button
                        type="button"
                        disabled={Boolean(savingTaskId) || !dateValue || dateValue === task.dueDate}
                        onClick={() => reschedule(task)}
                      >
                        {saving ? '保存中…' : '改期'}
                      </button>
                    </div>
                  </li>
                );
              })}
            </ul>
          ) : (
            <p className="personal-agenda-section-empty">{section.id === 'today' ? '今天没有待办任务。' : '暂无任务。'}</p>
          )}
        </section>
      ))}

      {!loading && !error && visibleTaskCount === 0 ? (
        <p className="panel personal-agenda-empty">目前没有逾期、今天或未来 14 天内到期的未完成任务。</p>
      ) : null}
    </section>
  );
};
