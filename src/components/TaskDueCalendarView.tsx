import React, { useMemo, useState } from 'react';
import { ChevronLeft, ChevronRight } from 'lucide-react';
import { ProjectTask } from '../types/domain';
import './TaskDueCalendarView.css';

type CalendarPeriod = 'week' | 'month';
type TaskDueStatus = 'overdue' | 'upcoming' | 'completed' | 'open';

interface TaskDueCalendarViewProps {
  tasks: ProjectTask[];
  loading: boolean;
  error: string;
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
  onOpenTask,
}) => {
  const [period, setPeriod] = useState<CalendarPeriod>('week');
  const [anchorDate, setAnchorDate] = useState(() => new Date());
  const today = dateKey(new Date());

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

  const movePeriod = (amount: number) => {
    setAnchorDate((currentDate) => {
      if (period === 'week') return addDays(currentDate, amount * 7);
      return new Date(currentDate.getFullYear(), currentDate.getMonth() + amount, 1, 12);
    });
  };

  const goToCurrentPeriod = () => {
    const currentDate = new Date();
    setAnchorDate(period === 'week'
      ? currentDate
      : new Date(currentDate.getFullYear(), currentDate.getMonth(), 1, 12));
  };

  const periodLabel = period === 'week'
    ? `${formatDate(days[0].date)} 至 ${formatDate(days[days.length - 1].date)}`
    : `${anchorDate.getFullYear()}年${anchorDate.getMonth() + 1}月`;
  const visibleTaskCount = days.reduce((count, day) => count + (tasksByDate.get(day.key)?.length ?? 0), 0);

  return (
    <section className="task-due-calendar" data-testid="task-due-calendar">
      <header className="task-due-calendar-header">
        <div className="task-due-calendar-title">
          <h2>任务截止日历</h2>
          <p>{periodLabel}</p>
        </div>
        <div className="task-due-calendar-controls">
          <div className="task-due-calendar-period" aria-label="日历视图">
            <button type="button" aria-pressed={period === 'week'} onClick={() => setPeriod('week')}>周视图</button>
            <button type="button" aria-pressed={period === 'month'} onClick={() => setPeriod('month')}>月视图</button>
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
        </div>
      </header>

      {loading && <p className="task-due-calendar-message" role="status">正在加载任务…</p>}
      {error && <p className="task-due-calendar-error" role="alert">加载任务失败：{error}</p>}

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
                          data-task-id={task.id}
                          aria-label={`打开任务：${task.title}，${statusLabels[status]}，截止日期 ${dueDate}`}
                          title={`${task.title} · ${statusLabels[status]}`}
                          key={task.id}
                          onClick={() => onOpenTask(task.id)}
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
      <div className="task-due-calendar-legend" aria-label="任务状态">
        <span><i className="task-calendar-legend-overdue" aria-hidden="true" />已逾期</span>
        <span><i className="task-calendar-legend-upcoming" aria-hidden="true" />3天内到期</span>
        <span><i className="task-calendar-legend-completed" aria-hidden="true" />已完成</span>
        <span><i className="task-calendar-legend-open" aria-hidden="true" />进行中</span>
      </div>
    </section>
  );
};
