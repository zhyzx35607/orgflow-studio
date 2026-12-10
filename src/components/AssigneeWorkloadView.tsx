import React, { useMemo } from 'react';
import { ProjectTask, WorkspaceMember } from '../types/domain';
import './AssigneeWorkloadView.css';

interface AssigneeWorkloadViewProps {
  members: WorkspaceMember[];
  tasks: ProjectTask[];
  selectedProjectId: string;
  onSelectProject(id: string): void;
  selectedMemberId: string;
  onSelectMember(id: string): void;
  loading: boolean;
  error: string;
  onRefresh(): void;
  onOpenTask(taskId: string): void;
}

interface MemberWorkload {
  member: WorkspaceMember;
  openTasks: ProjectTask[];
  dueTasks: ProjectTask[];
  overdueCount: number;
}

function localDateString(value: Date): string {
  return `${value.getFullYear()}-${String(value.getMonth() + 1).padStart(2, '0')}-${String(value.getDate()).padStart(2, '0')}`;
}

function formatDueDate(value: string): string {
  const [, month, day] = value.split('-');
  return `${Number(month)}月${Number(day)}日`;
}

export const AssigneeWorkloadView: React.FC<AssigneeWorkloadViewProps> = ({
  members,
  tasks,
  selectedProjectId,
  onSelectProject,
  selectedMemberId,
  onSelectMember,
  loading,
  error,
  onRefresh,
  onOpenTask,
}) => {
  const today = localDateString(new Date());
  const horizonDate = new Date();
  horizonDate.setDate(horizonDate.getDate() + 14);
  const horizon = localDateString(horizonDate);
  const allMembersSelected = !selectedMemberId || selectedMemberId === 'all';
  const projects = useMemo(() => {
    const byId = new Map<string, string>();
    tasks.forEach((task) => byId.set(task.meetingId, task.meetingTitle));
    return [...byId]
      .map(([id, title]) => ({ id, title }))
      .sort((left, right) => left.title.localeCompare(right.title, 'zh-CN'));
  }, [tasks]);
  const projectTasks = useMemo(() => selectedProjectId === 'all'
    ? tasks
    : tasks.filter((task) => task.meetingId === selectedProjectId), [selectedProjectId, tasks]);

  const workloads = useMemo(() => {
    const openTasksByMember = new Map<string, ProjectTask[]>();
    projectTasks.filter((task) => task.status === 'open').forEach((task) => {
      const assignedTasks = openTasksByMember.get(task.assigneeId) ?? [];
      assignedTasks.push(task);
      openTasksByMember.set(task.assigneeId, assignedTasks);
    });

    return members.map((member): MemberWorkload => {
      const openTasks = openTasksByMember.get(member.id) ?? [];
      const dueTasks = openTasks
        .filter((task) => Boolean(task.dueDate) && task.dueDate <= horizon)
        .sort((left, right) => left.dueDate.localeCompare(right.dueDate) || left.title.localeCompare(right.title, 'zh-CN'));
      return {
        member,
        openTasks,
        dueTasks,
        overdueCount: dueTasks.filter((task) => task.dueDate < today).length,
      };
    }).sort((left, right) => right.openTasks.length - left.openTasks.length
      || left.member.name.localeCompare(right.member.name, 'zh-CN'));
  }, [horizon, members, projectTasks, today]);

  const visibleWorkloads = allMembersSelected
    ? workloads
    : workloads.filter((workload) => workload.member.id === selectedMemberId);

  return (
    <section className="assignee-workload-view" aria-label="成员任务负载">
      <header className="assignee-workload-header">
        <div>
          <h2>成员任务负载</h2>
          <p className="muted">按未完成任务数由高到低排列；查看未来 14 天内到期的任务，包含已逾期任务。</p>
        </div>
        <div className="assignee-workload-filters">
          <label className="assignee-workload-filter">
            按项目筛选
            <select
              aria-label="按项目筛选"
              value={selectedProjectId}
              onChange={(event) => onSelectProject(event.target.value)}
            >
              <option value="all">全部项目</option>
              {projects.map((project) => <option key={project.id} value={project.id}>{project.title}</option>)}
            </select>
          </label>
          <label className="assignee-workload-filter">
            按成员筛选
            <select
              aria-label="按成员筛选"
              value={allMembersSelected ? 'all' : selectedMemberId}
              onChange={(event) => onSelectMember(event.target.value === 'all' ? '' : event.target.value)}
            >
              <option value="all">全部成员</option>
              {members.map((member) => <option key={member.id} value={member.id}>{member.name}</option>)}
            </select>
          </label>
          <button
            type="button"
            className="assignee-workload-refresh"
            onClick={onRefresh}
            disabled={loading}
            aria-label="刷新成员任务负载"
          >
            {loading ? '正在刷新…' : '刷新'}
          </button>
        </div>
      </header>

      {error ? (
        <div className="assignee-workload-error" role="alert">
          <span>成员任务负载加载失败：{error}</span>
          <button type="button" onClick={onRefresh}>重试</button>
        </div>
      ) : loading ? (
        <div className="assignee-workload-empty panel" role="status">正在加载项目任务…</div>
      ) : visibleWorkloads.length === 0 ? (
        <div className="assignee-workload-empty panel" role="status">
          {members.length === 0 ? '当前筛选范围内暂无成员。' : '未找到所选成员。'}
        </div>
      ) : (
        <div className="assignee-workload-list">
          {visibleWorkloads.map(({ member, openTasks, dueTasks, overdueCount }) => (
            <article className="panel assignee-workload-member" key={member.id}>
              <header className="assignee-workload-member-header">
                <div>
                  <h3>{member.name}</h3>
                  {member.title && <p className="muted">{member.title}</p>}
                </div>
                <div className="assignee-workload-stats" aria-label={`${member.name}的任务统计`}>
                  <span><strong>{openTasks.length}</strong> 项未完成</span>
                  <span><strong>{dueTasks.length}</strong> 项近期到期（含逾期）</span>
                  {overdueCount > 0 && <span className="assignee-workload-overdue-count">其中 {overdueCount} 项已逾期</span>}
                </div>
              </header>

              {dueTasks.length > 0 ? (
                <ul className="assignee-workload-task-list" aria-label={`${member.name}近期到期任务`}>
                  {dueTasks.map((task) => {
                    const overdue = task.dueDate < today;
                    return (
                      <li key={task.id}>
                        <button
                          type="button"
                          className="assignee-workload-task-link"
                          aria-label={`打开任务详情：${task.title}，项目：${task.meetingTitle}，截止日期：${task.dueDate}`}
                          onClick={() => onOpenTask(task.id)}
                        >
                          <span className="assignee-workload-task-copy">
                            <strong>{task.title}</strong>
                            <span>{task.meetingTitle}</span>
                          </span>
                          <time className={`assignee-workload-due ${overdue ? 'overdue' : ''}`} dateTime={task.dueDate}>
                            {overdue ? '已逾期' : '截止'} · {formatDueDate(task.dueDate)}
                          </time>
                        </button>
                      </li>
                    );
                  })}
                </ul>
              ) : (
                <p className="assignee-workload-empty-tasks">
                  {openTasks.length > 0 ? '未来 14 天内没有到期任务。' : '暂无未完成任务。'}
                </p>
              )}
            </article>
          ))}
        </div>
      )}
    </section>
  );
};
