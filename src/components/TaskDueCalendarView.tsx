import React, { useMemo, useState } from 'react';
import { ChevronLeft, ChevronRight, Download } from 'lucide-react';
import { ProjectTask } from '../types/domain';
import './TaskDueCalendarView.css';

type CalendarPeriod = 'week' | 'month';
type TaskDueStatus = 'overdue' | 'upcoming' | 'completed' | 'open';

interface TaskDueCalendarViewProps {
  tasks: ProjectTask[];
  loading: boolean;
  error: string;
  canEditTaskSchedule?: boolean;
  onSaveTaskSchedule?(taskId: string, startDate: string | null, endDate: string | null): Promise<void>;
  onOpenTask(taskId: string): void;
}

interface CalendarDay {
  date: Date;
  key: string;
  inVisibleMonth: boolean;
}

const weekdays = ['一', '二', '三', '四', '五', '六', '日'];

function dateKey(date: Date): string {
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(date.getDate()).padStart(2, '0')}`;
}

function parseDateKey(value: string): Date | null {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value.trim());
  if (!match) return null;

  const year = Number(match[1]);
  const month = Number(match[2]);
  const day = Number(match[3]);
  const date = new Date(0);
  date.setHours(12, 0, 0, 0);
  date.setFullYear(year, month - 1, day);
  if (date.getFullYear() !== year || date.getMonth() !== month - 1 || date.getDate() !== day) return null;
  return date;
}

function addDays(date: Date, amount: number): Date {
  const nextDate = new Date(date.getFullYear(), date.getMonth(), date.getDate(), 12);
  nextDate.setDate(nextDate.getDate() + amount);
  return nextDate;
}

function startOfWeek(date: Date): Date {
  const mondayOffset = (date.getDay() + 6) % 7;
  return addDays(date, -mondayOffset);
}

function getCalendarDays(anchorDate: Date, period: CalendarPeriod): CalendarDay[] {
  const monthStart = new Date(anchorDate.getFullYear(), anchorDate.getMonth(), 1, 12);
  const visibleStart = period === 'week' ? startOfWeek(anchorDate) : startOfWeek(monthStart);
  const dayCount = period === 'week'
    ? 7
    : Math.ceil(((monthStart.getDay() + 6) % 7 + new Date(anchorDate.getFullYear(), anchorDate.getMonth() + 1, 0).getDate()) / 7) * 7;

  return Array.from({ length: dayCount }, (_, index) => {
    const date = addDays(visibleStart, index);
    return {
      date,
      key: dateKey(date),
      inVisibleMonth: date.getMonth() === anchorDate.getMonth(),
    };
  });
}

function formatDate(date: Date): string {
  return `${date.getFullYear()}年${date.getMonth() + 1}月${date.getDate()}日`;
}

function escapeIcsText(value: string): string {
  return value
    .replace(/\\/g, '\\\\')
    .replace(/\r\n|\r|\n/g, '\\n')
    .replace(/,/g, '\\,')
    .replace(/;/g, '\\;');
}

function foldIcsLine(line: string): string {
  const encoder = new TextEncoder();
  let foldedLine = '';
  let octets = 0;

  for (const character of line) {
    const characterOctets = encoder.encode(character).length;
    if (octets + characterOctets > 75) {
      foldedLine += '\r\n ';
      octets = 1;
    }
    foldedLine += character;
    octets += characterOctets;
  }

  return foldedLine;
}

function getEventDateRange(dueDate: string): { startDate: string; endDate: string } {
  const due = parseDateKey(dueDate);
  if (!due) return { startDate: dueDate, endDate: dueDate };
  return { startDate: dateKey(due), endDate: dateKey(addDays(due, 1)) };
}

function buildTaskCalendar(events: Array<{ task: ProjectTask; dueDate: string }>): string {
  const stamp = new Date().toISOString().replace(/[-:]/g, '').replace(/\.\d{3}Z$/, 'Z');
  const eventLines = events.flatMap(({ task, dueDate }) => {
    const range = getEventDateRange(dueDate);
    const description = [
      `任务 ID: ${task.id}`,
      `定位信息: 工作区 ${task.workspaceId} / 会议 ${task.meetingId}`,
      `会议: ${task.meetingTitle}`,
      `负责人: ${task.assigneeName} (${task.assigneeId})`,
      `来源: ${task.sourcePassage || '无'}`,
    ].join('\n');
    return [
      'BEGIN:VEVENT',
      `UID:${encodeURIComponent(task.workspaceId)}-${encodeURIComponent(task.id)}@orgflow-studio`,
      `DTSTAMP:${stamp}`,
      `DTSTART;VALUE=DATE:${range.startDate.replace(/-/g, '')}`,
      `DTEND;VALUE=DATE:${range.endDate.replace(/-/g, '')}`,
      `SUMMARY:${escapeIcsText(task.title)}`,
      `DESCRIPTION:${escapeIcsText(description)}`,
      'END:VEVENT',
    ];
  });
  const lines = [
    'BEGIN:VCALENDAR',
    'VERSION:2.0',
    'PRODID:-//OrgFlow Studio//Task Due Calendar//ZH',
    'CALSCALE:GREGORIAN',
    ...(events.length === 0
      ? [
        'BEGIN:VTIMEZONE',
        'TZID:UTC',
        'BEGIN:STANDARD',
        'DTSTART:19700101T000000',
        'TZOFFSETFROM:+0000',
        'TZOFFSETTO:+0000',
        'END:STANDARD',
        'END:VTIMEZONE',
      ]
      : eventLines),
    'END:VCALENDAR',
  ];
  return `${lines.map(foldIcsLine).join('\r\n')}\r\n`;
}

function getTaskStatus(task: ProjectTask, dueDate: string, today: string): TaskDueStatus {
  if (task.status === 'completed') return 'completed';
  if (dueDate < today) return 'overdue';

  const parsedDueDate = parseDateKey(dueDate);
  const parsedToday = parseDateKey(today);
  if (!parsedDueDate || !parsedToday) return 'open';
  const dueDayNumber = Date.UTC(parsedDueDate.getFullYear(), parsedDueDate.getMonth(), parsedDueDate.getDate());
  const todayDayNumber = Date.UTC(parsedToday.getFullYear(), parsedToday.getMonth(), parsedToday.getDate());
  const daysUntilDue = Math.round((dueDayNumber - todayDayNumber) / 86_400_000);
  return daysUntilDue <= 3 ? 'upcoming' : 'open';
}

const statusLabels: Record<TaskDueStatus, string> = {
  overdue: '已逾期',
  upcoming: '3天内到期',
  completed: '已完成',
  open: '进行中',
};

export const TaskDueCalendarView: React.FC<TaskDueCalendarViewProps> = ({
  tasks,
  loading,
  error,
  canEditTaskSchedule = false,
  onSaveTaskSchedule,
  onOpenTask,
}) => {
  const [period, setPeriod] = useState<CalendarPeriod>('week');
  const [anchorDate, setAnchorDate] = useState(() => new Date());
  const [exportMessage, setExportMessage] = useState('');
  const [selectedTaskId, setSelectedTaskId] = useState('');
  const [editingSchedule, setEditingSchedule] = useState(false);
  const [draftStartDate, setDraftStartDate] = useState('');
  const [draftEndDate, setDraftEndDate] = useState('');
  const [savingSchedule, setSavingSchedule] = useState(false);
  const [scheduleError, setScheduleError] = useState('');
  const [scheduleNotice, setScheduleNotice] = useState('');
  const today = dateKey(new Date());
  const selectedTask = tasks.find((task) => task.id === selectedTaskId);
  const canSaveSchedule = canEditTaskSchedule && Boolean(onSaveTaskSchedule);

  const selectTask = (task: ProjectTask) => {
    if (savingSchedule) return;
    setSelectedTaskId(task.id);
    setDraftStartDate(task.startDate ?? '');
    setDraftEndDate(task.endDate ?? '');
    setEditingSchedule(false);
    setScheduleError('');
    setScheduleNotice('');
  };

  const cancelScheduleEdit = () => {
    setDraftStartDate(selectedTask?.startDate ?? '');
    setDraftEndDate(selectedTask?.endDate ?? '');
    setEditingSchedule(false);
    setScheduleError('');
    setScheduleNotice('');
  };

  const saveSchedule = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!selectedTask || !canEditTaskSchedule || !onSaveTaskSchedule || savingSchedule) return;
    if (Boolean(draftStartDate) !== Boolean(draftEndDate)) {
      setScheduleError('请同时填写开始日期和结束日期，或同时清空。');
      return;
    }
    if ((draftStartDate && !parseDateKey(draftStartDate)) || (draftEndDate && !parseDateKey(draftEndDate))) {
      setScheduleError('请选择有效的开始日期和结束日期。');
      return;
    }
    if (draftStartDate && draftEndDate && draftStartDate > draftEndDate) {
      setScheduleError('结束日期不能早于开始日期。');
      return;
    }

    setSavingSchedule(true);
    setScheduleError('');
    setScheduleNotice('');
    try {
      await onSaveTaskSchedule(selectedTask.id, draftStartDate || null, draftEndDate || null);
      const savedEndDate = parseDateKey(draftEndDate);
      if (savedEndDate) setAnchorDate(savedEndDate);
      setExportMessage('');
      setEditingSchedule(false);
      setScheduleNotice('任务排期已保存。');
    } catch (cause) {
      setScheduleError(`任务排期未保存：${cause instanceof Error ? cause.message : String(cause)}`);
    } finally {
      setSavingSchedule(false);
    }
  };

  const datedTasks = useMemo(() => tasks.flatMap((task) => {
    if (!task.dueDate?.trim()) return [];
    const parsedDueDate = parseDateKey(task.dueDate);
    return parsedDueDate ? [{ task, dueDate: dateKey(parsedDueDate) }] : [];
  }), [tasks]);

  const days = useMemo(() => getCalendarDays(anchorDate, period), [anchorDate, period]);
  const tasksByDate = useMemo(() => {
    const groupedTasks = new Map<string, typeof datedTasks>();
    datedTasks.forEach((entry) => {
      const dateTasks = groupedTasks.get(entry.dueDate) ?? [];
      dateTasks.push(entry);
      groupedTasks.set(entry.dueDate, dateTasks);
    });
    groupedTasks.forEach((dateTasks) => dateTasks.sort((left, right) =>
      left.task.title.localeCompare(right.task.title, 'zh-CN')));
    return groupedTasks;
  }, [datedTasks]);
  const visibleTasks = useMemo(() => days.flatMap((day) => tasksByDate.get(day.key) ?? []), [days, tasksByDate]);

  const exportCalendar = () => {
    const content = buildTaskCalendar(visibleTasks);
    const file = new Blob([content], { type: 'text/calendar;charset=utf-8' });
    const url = URL.createObjectURL(file);
    const link = document.createElement('a');
    link.href = url;
    link.download = '任务截止日历.ics';
    document.body.append(link);
    link.click();
    link.remove();
    const revokeObjectURL = URL.revokeObjectURL?.bind(URL);
    if (revokeObjectURL) window.setTimeout(() => revokeObjectURL(url), 1000);
    setExportMessage(visibleTasks.length === 0
      ? '当前显示时段没有任务，已下载空日历文件。'
      : `已导出当前显示时段的 ${visibleTasks.length} 项任务。`);
  };

  const movePeriod = (amount: number) => {
    setExportMessage('');
    setAnchorDate((currentDate) => {
      if (period === 'week') return addDays(currentDate, amount * 7);
      return new Date(currentDate.getFullYear(), currentDate.getMonth() + amount, 1, 12);
    });
  };

  const goToCurrentPeriod = () => {
    setExportMessage('');
    const currentDate = new Date();
    setAnchorDate(period === 'week'
      ? currentDate
      : new Date(currentDate.getFullYear(), currentDate.getMonth(), 1, 12));
  };

  const periodLabel = period === 'week'
    ? `${formatDate(days[0].date)} 至 ${formatDate(days[days.length - 1].date)}`
    : `${anchorDate.getFullYear()}年${anchorDate.getMonth() + 1}月`;
  const visibleTaskCount = visibleTasks.length;

  return (
    <section className="task-due-calendar" data-testid="task-due-calendar">
      <header className="task-due-calendar-header">
        <div className="task-due-calendar-title">
          <h2>任务截止日历</h2>
          <p>{periodLabel}</p>
        </div>
        <div className="task-due-calendar-controls">
          <div className="task-due-calendar-period" aria-label="日历视图">
            <button type="button" aria-pressed={period === 'week'} onClick={() => { setPeriod('week'); setExportMessage(''); }}>周视图</button>
            <button type="button" aria-pressed={period === 'month'} onClick={() => { setPeriod('month'); setExportMessage(''); }}>月视图</button>
          </div>
          <div className="task-due-calendar-navigation">
            <button type="button" aria-label={period === 'week' ? '上一周' : '上个月'} onClick={() => movePeriod(-1)}>
              <ChevronLeft aria-hidden="true" />
              <span>{period === 'week' ? '上一周' : '上个月'}</span>
            </button>
            <button type="button" onClick={goToCurrentPeriod}>{period === 'week' ? '本周' : '本月'}</button>
            <button type="button" aria-label={period === 'week' ? '下一周' : '下个月'} onClick={() => movePeriod(1)}>
              <span>{period === 'week' ? '下一周' : '下个月'}</span>
              <ChevronRight aria-hidden="true" />
            </button>
          </div>
          <button type="button" className="task-due-calendar-export" onClick={exportCalendar} disabled={loading}>
            <Download aria-hidden="true" />
            <span>导出 ICS</span>
          </button>
        </div>
      </header>

      {loading && <p className="task-due-calendar-message" role="status">正在加载任务…</p>}
      {error && <p className="task-due-calendar-error" role="alert">加载任务失败：{error}</p>}
      {exportMessage && <p className="task-due-calendar-message" role="status">{exportMessage}</p>}

      <div className="task-due-calendar-grid" role="grid" aria-label="任务截止日历">
        <div className="task-due-calendar-row task-due-calendar-weekdays" role="row">
          {weekdays.map((weekday) => (
            <div className="task-due-calendar-weekday" role="columnheader" key={weekday}>{weekday}</div>
          ))}
        </div>
        {Array.from({ length: days.length / 7 }, (_, rowIndex) => (
          <div className="task-due-calendar-row" role="row" key={days[rowIndex * 7].key}>
            {days.slice(rowIndex * 7, rowIndex * 7 + 7).map((day) => {
              const entries = tasksByDate.get(day.key) ?? [];
              const isToday = day.key === today;
              return (
                <div
                  className={`task-due-calendar-day${day.inVisibleMonth ? '' : ' is-outside-month'}${isToday ? ' is-today' : ''}`}
                  role="gridcell"
                  data-date={day.key}
                  aria-label={`${formatDate(day.date)}${isToday ? '，今天' : ''}`}
                  key={day.key}
                >
                  <span className="task-due-calendar-day-number" aria-hidden="true">{day.date.getDate()}</span>
                  {isToday && <span className="task-due-calendar-today-label">今天</span>}
                  <div className="task-due-calendar-events">
                    {entries.map(({ task, dueDate }) => {
                      const status = getTaskStatus(task, dueDate, today);
                      return (
                        <button
                          type="button"
                          className={`task-calendar-event task-calendar-event-${status}`}
                          data-testid="calendar-task-event"
                          data-task-id={task.id}
                          aria-label={`打开任务：${task.title}，${statusLabels[status]}，截止日期 ${dueDate}`}
                          aria-expanded={selectedTaskId === task.id}
                          aria-controls={selectedTaskId === task.id ? 'calendar-task-details' : undefined}
                          title={`${task.title} · ${statusLabels[status]}`}
                          key={task.id}
                          disabled={savingSchedule}
                          onClick={() => selectTask(task)}
                        >
                          <span className="task-calendar-event-title">{task.title}</span>
                          <span className="task-calendar-event-status">{statusLabels[status]}</span>
                        </button>
                      );
                    })}
                  </div>
                </div>
              );
            })}
          </div>
        ))}
      </div>

      {!loading && !error && visibleTaskCount === 0 && (
        <p className="task-due-calendar-message">当前时段没有截止任务</p>
      )}
      {selectedTask && (
        <section
          className="task-calendar-details"
          id="calendar-task-details"
          data-testid="calendar-task-details"
          aria-label="任务详情"
        >
          <div className="task-calendar-details-header">
            <div>
              <h3>任务详情</h3>
              <h4>{selectedTask.title}</h4>
            </div>
            <button type="button" className="task-calendar-detail-action" aria-label="关闭任务详情"
              disabled={savingSchedule} onClick={() => setSelectedTaskId('')}>
              关闭
            </button>
          </div>
          <p>项目：{selectedTask.meetingTitle} · 负责人：{selectedTask.assigneeName || '未分配'}</p>
          <p>截止日期：{selectedTask.dueDate || '未设置'} · 状态：{selectedTask.status === 'completed' ? '已完成' : '进行中'}</p>
          <p data-testid="calendar-task-schedule">任务排期：{selectedTask.startDate && selectedTask.endDate
            ? `${selectedTask.startDate} 至 ${selectedTask.endDate}`
            : '未安排'}</p>
          {editingSchedule && canSaveSchedule ? (
            <form className="task-calendar-schedule-editor" data-testid="calendar-schedule-editor" onSubmit={(event) => { void saveSchedule(event); }}>
              <div className="task-calendar-schedule-fields">
                <label>开始日期
                  <input type="date" aria-label={`开始日期 ${selectedTask.title}`} data-testid="calendar-schedule-start-date"
                    value={draftStartDate} disabled={savingSchedule} onChange={(event) => setDraftStartDate(event.target.value)} />
                </label>
                <label>结束日期
                  <input type="date" aria-label={`结束日期 ${selectedTask.title}`} data-testid="calendar-schedule-end-date"
                    value={draftEndDate} disabled={savingSchedule} onChange={(event) => setDraftEndDate(event.target.value)} />
                </label>
              </div>
              <p className="task-due-calendar-message">开始和结束日期可为同一天；保存后截止日期同步为结束日期。同时清空仅取消排期。</p>
              {scheduleError && <p className="task-due-calendar-error" role="alert">{scheduleError}</p>}
              <div className="task-calendar-details-actions">
                <button type="submit" className="task-calendar-detail-action is-primary" data-testid="calendar-schedule-save" disabled={savingSchedule}>
                  {savingSchedule ? '正在保存…' : '保存排期'}
                </button>
                <button type="button" className="task-calendar-detail-action" data-testid="calendar-schedule-cancel"
                  disabled={savingSchedule} onClick={cancelScheduleEdit}>取消</button>
              </div>
            </form>
          ) : (
            <>
              {scheduleNotice && <p className="task-due-calendar-message" role="status">{scheduleNotice}</p>}
              {!canSaveSchedule && <p className="task-due-calendar-message">当前账号仅有查看权限，无法调整任务日期。</p>}
              <div className="task-calendar-details-actions">
                {canSaveSchedule && <button type="button" className="task-calendar-detail-action is-primary" data-testid="calendar-schedule-edit"
                  onClick={() => {
                    setDraftStartDate(selectedTask.startDate ?? '');
                    setDraftEndDate(selectedTask.endDate ?? '');
                    setScheduleError('');
                    setScheduleNotice('');
                    setEditingSchedule(true);
                  }}>调整任务日期</button>}
                <button type="button" className="task-calendar-detail-action" data-testid="calendar-task-original"
                  onClick={() => onOpenTask(selectedTask.id)}>打开原任务</button>
              </div>
            </>
          )}
        </section>
      )}
      <div className="task-due-calendar-legend" aria-label="任务状态">
        <span><i className="task-calendar-legend-overdue" aria-hidden="true" />已逾期</span>
        <span><i className="task-calendar-legend-upcoming" aria-hidden="true" />3天内到期</span>
        <span><i className="task-calendar-legend-completed" aria-hidden="true" />已完成</span>
        <span><i className="task-calendar-legend-open" aria-hidden="true" />进行中</span>
      </div>
    </section>
  );
};
