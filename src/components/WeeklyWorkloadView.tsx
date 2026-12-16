import React, { useMemo } from 'react';
import { CalendarDays, ChevronLeft, ChevronRight, RefreshCw } from 'lucide-react';
import { ProjectTask, WorkspaceMember } from '../types/domain';
import { buildWeeklyWorkloads, getWeekRange, WeekRange } from './weeklyWorkload';
import './WeeklyWorkloadView.css';

export type WorkloadAssignmentFilter = 'all' | 'assigned' | 'unassigned';

interface WeeklyWorkloadViewProps {
  members: WorkspaceMember[];
  tasks: ProjectTask[];
  anchorDate: string;
  onChangeAnchorDate(date: string): void;
  selectedProjectId: string;
  onSelectProject(id: string): void;
  assignmentFilter: WorkloadAssignmentFilter;
  onSelectAssignmentFilter(filter: WorkloadAssignmentFilter): void;
  selectedMemberId: string;
  onSelectMember(id: string): void;
  loading: boolean;
  error: string;
  onRefresh(): void;
  onOpenTask(taskId: string): void;
}

function localDateString(value: Date): string {
  return `${value.getFullYear()}-${String(value.getMonth() + 1).padStart(2, '0')}-${String(value.getDate()).padStart(2, '0')}`;
}

function addDays(value: string, count: number): string {
  const [year, month, day] = value.split('-').map(Number);
  const result = new Date(year, month - 1, day);
  result.setDate(result.getDate() + count);
  return localDateString(result);
}

function formatDate(value: string): string {
  if (!value) return '未设置日期';
  const [, month, day] = value.split('-');
  return `${Number(month)}月${Number(day)}日`;
}

function formatRange(range: WeekRange): string {
  const [, startMonth, startDay] = range.startDate.split('-').map(Number);
  const [, endMonth, endDay] = range.endDate.split('-').map(Number);
  const year = range.startDate.slice(0, 4);
  const endYear = range.endDate.slice(0, 4);
  return `${year}年${startMonth}月${startDay}日 – ${endYear !== year ? `${endYear}年` : ''}${endMonth}月${endDay}日`;
}

function taskDateLabel(task: ProjectTask, range: WeekRange): { text: string; overdue: boolean } {
  if (task.dueDate && task.dueDate >= range.startDate && task.dueDate <= range.endDate) {
    return { text: `截止 · ${formatDate(task.dueDate)}`, overdue: false };
  }
  if (task.dueDate) return { text: `截止 · ${formatDate(task.dueDate)}`, overdue: false };
  if (task.startDate || task.endDate) {
    return { text: `排期 · ${formatDate(task.startDate ?? '')}–${formatDate(task.endDate ?? '')}`, overdue: false };
  }
  return { text: '未设置日期', overdue: false };
}

export const WeeklyWorkloadView: React.FC<WeeklyWorkloadViewProps> = ({
  members,
  tasks,
  anchorDate,
  onChangeAnchorDate,
  selectedProjectId,
  onSelectProject,
  assignmentFilter,
  onSelectAssignmentFilter,
  selectedMemberId,
  onSelectMember,
  loading,
  error,
  onRefresh,
  onOpenTask,
}) => {
  const range = useMemo(() => getWeekRange(anchorDate), [anchorDate]);
  const today = localDateString(new Date());
  const selectedTasks = useMemo(() => selectedProjectId === 'all'
    ? tasks
    : tasks.filter((task) => task.meetingId === selectedProjectId), [selectedProjectId, tasks]);
  const projects = useMemo(() => {
    const byId = new Map<string, string>();
    tasks.forEach((task) => byId.set(task.meetingId, task.meetingTitle));
    return [...byId]
      .map(([id, title]) => ({ id, title }))
      .sort((left, right) => left.title.localeCompare(right.title, 'zh-CN'));
  }, [tasks]);
  const summary = useMemo(() => buildWeeklyWorkloads(selectedTasks, members, range, today), [members, range, selectedTasks, today]);
  const visibleWorkloads = selectedMemberId === 'all'
    ? summary.workloads
    : summary.workloads.filter(({ member }) => member.id === selectedMemberId);

  const renderTask = (task: ProjectTask, isOverdue = false) => {
    const label = taskDateLabel(task, range);
    return (
      <li key={task.id}>
        <button
          type="button"
          className="weekly-workload-task"
          aria-label={`打开任务详情：${task.title}，项目：${task.meetingTitle}，${label.text}`}
          onClick={() => onOpenTask(task.id)}
        >
          <span className="weekly-workload-task-copy">
            <strong>{task.title}</strong>
            <span>{task.meetingTitle}</span>
          </span>
          <span className={`weekly-workload-task-date${isOverdue ? ' is-overdue' : ''}`}>
            {isOverdue ? '已逾期' : label.text}{isOverdue && task.dueDate ? ` · ${formatDate(task.dueDate)}` : ''}
          </span>
        </button>
      </li>
    );
  };

  return (
    <section className="weekly-workload-view" aria-label="成员周负载">
      <header className="weekly-workload-header">
        <div>
          <h2>成员周负载</h2>
          <p className="muted">按周查看未完成任务和截止安排。点击任务可打开详情并调整负责人或截止日期。</p>
        </div>
        <div className="weekly-workload-filters">
          <label>
            按项目筛选
            <select aria-label="按项目筛选" value={selectedProjectId} onChange={(event) => onSelectProject(event.target.value)}>
              <option value="all">全部项目</option>
              {projects.map((project) => <option key={project.id} value={project.id}>{project.title}</option>)}
            </select>
          </label>
          <label>
            按分配状态筛选
            <select
              aria-label="按分配状态筛选"
              data-testid="weekly-workload-assignment-filter"
              value={assignmentFilter}
              onChange={(event) => onSelectAssignmentFilter(event.target.value as WorkloadAssignmentFilter)}
            >
              <option value="all">全部</option>
              <option value="assigned">已分配</option>
              <option value="unassigned">未分配</option>
            </select>
          </label>
          <label>
            按成员筛选
            <select
              aria-label="按成员筛选"
              aria-describedby={assignmentFilter === 'unassigned' ? 'weekly-workload-member-filter-help' : undefined}
              value={selectedMemberId}
              onChange={(event) => onSelectMember(event.target.value)}
              disabled={assignmentFilter === 'unassigned'}
            >
              <option value="all">全部成员</option>
              {members.map((member) => <option key={member.id} value={member.id}>{member.name}</option>)}
            </select>
            {assignmentFilter === 'unassigned' && (
              <small id="weekly-workload-member-filter-help" className="muted">未分配任务没有负责人，成员筛选已停用。</small>
            )}
          </label>
          <button type="button" className="weekly-workload-refresh" onClick={onRefresh} disabled={loading} aria-label="刷新成员周负载">
            <RefreshCw size={15} />{loading ? '正在刷新…' : '刷新'}
          </button>
        </div>
      </header>

      <nav className="weekly-workload-week-nav" aria-label="选择周次">
        <button type="button" onClick={() => onChangeAnchorDate(addDays(range.startDate, -7))} aria-label="上一周">
          <ChevronLeft size={17} />上一周
        </button>
        <div className="weekly-workload-week-label">
          <CalendarDays size={17} />
          <strong>{formatRange(range)}</strong>
          {today >= range.startDate && today <= range.endDate && <span>本周</span>}
        </div>
        <button type="button" onClick={() => onChangeAnchorDate(addDays(range.startDate, 7))} aria-label="下一周">
          下一周<ChevronRight size={17} />
        </button>
        <button type="button" className="weekly-workload-current-week" onClick={() => onChangeAnchorDate(today)}>回到本周</button>
      </nav>

      {error ? (
        <div className="weekly-workload-error" role="alert">
          <span>成员周负载加载失败：{error}</span>
          <button type="button" onClick={onRefresh}>重试</button>
        </div>
      ) : loading ? (
        <div className="weekly-workload-empty panel" role="status">正在加载项目任务…</div>
      ) : (
        <>
          {assignmentFilter !== 'unassigned' && (visibleWorkloads.length === 0 ? (
            <div className="weekly-workload-empty panel" role="status">
              {members.length === 0 ? '当前工作区暂无成员。' : '未找到所选成员。'}
            </div>
          ) : (
            <div className="weekly-workload-list">
              {visibleWorkloads.map(({ member, openTasks, weekTasks, dueTasks, overdueTasks }) => (
                <article className="panel weekly-workload-member" key={member.id} data-testid="weekly-workload-member">
                  <header className="weekly-workload-member-header">
                    <div>
                      <h3>{member.name}</h3>
                      {member.title && <p className="muted">{member.title}</p>}
                    </div>
                    <div className="weekly-workload-stats" aria-label={`${member.name}的任务统计`}>
                      <span>本周 {weekTasks.length} 项待办</span>
                      <span>本周截止 {dueTasks.length} 项</span>
                      <span>全部 {openTasks.length} 项待办</span>
                      {overdueTasks.length > 0 && <span className="weekly-workload-overdue-count">{overdueTasks.length} 项已逾期</span>}
                    </div>
                  </header>
                  {weekTasks.length > 0 ? (
                    <ul className="weekly-workload-task-list" aria-label={`${member.name}本周任务`}>
                      {weekTasks.map((task) => renderTask(task, today >= range.startDate && today <= range.endDate && Boolean(task.dueDate) && task.dueDate < today))}
                    </ul>
                  ) : (
                    <p className="weekly-workload-empty-tasks">本周没有安排任务。</p>
                  )}
                  {overdueTasks.length > 0 && (
                    <div className="weekly-workload-overdue">
                      <h4>已逾期</h4>
                      <ul className="weekly-workload-task-list" aria-label={`${member.name}逾期任务`}>
                        {overdueTasks.map((task) => renderTask(task, true))}
                      </ul>
                    </div>
                  )}
                </article>
              ))}
            </div>
          ))}

          {assignmentFilter !== 'assigned' && (
            <section className="panel weekly-workload-unassigned" aria-label="未分配任务" data-testid="weekly-workload-unassigned">
              <header>
                <div>
                  <h3>未分配任务</h3>
                  <p className="muted">所选项目中的未完成未分配任务：{summary.unassignedTasks.length} 项</p>
                </div>
              </header>
              {summary.unassignedTasks.length > 0 ? (
                <ul className="weekly-workload-task-list" aria-label="未分配的未完成任务">
                  {summary.unassignedTasks.map((task) => renderTask(task))}
                </ul>
              ) : (
                <p className="weekly-workload-empty-tasks">当前范围内没有未分配任务。</p>
              )}
            </section>
          )}
        </>
      )}
    </section>
  );
};
