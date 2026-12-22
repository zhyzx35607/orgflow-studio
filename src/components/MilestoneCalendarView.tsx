import React, { useEffect, useMemo, useState } from 'react';
import { buildMilestoneCalendar, MilestoneCalendarFilters } from '../engine/milestoneCalendar';
import { buildProjectCalendarExport } from '../engine/projectCalendarExport';
import { Meeting, ProjectTask } from '../types/domain';
import './MilestoneCalendarView.css';

interface MilestoneCalendarViewProps {
  workspaceId: string;
  projects: Meeting[];
  tasks: ProjectTask[];
  filters: MilestoneCalendarFilters;
  loading: boolean;
  refreshing?: boolean;
  error?: string;
  onSelectRange(days: number): void;
  onOpenTask(taskId: string): void;
  onOpenProject?: (projectId: string) => void;
}

const TaskList: React.FC<{
  tasks: ProjectTask[];
  kind: '关联' | '到期';
  onOpenTask(taskId: string): void;
}> = ({ tasks, kind, onOpenTask }) => (
  <ul className="milestone-task-list">
    {tasks.map((task) => <li key={task.id}>
      <button type="button" className="milestone-task-link" aria-label={`查看${kind}任务：${task.title}`} onClick={() => onOpenTask(task.id)}>
        {task.title} · {task.assigneeName}
      </button>
      {kind === '到期' && <span className="muted">{task.meetingTitle}</span>}
      <div className="milestone-task-meta">
        {task.dueDate ? <time dateTime={task.dueDate}>截止 {task.dueDate}</time> : <span>未设置截止日期</span>}
        <span className={`milestone-status ${task.status}`}>{task.status === 'completed' ? '已完成' : '进行中'}</span>
      </div>
    </li>)}
  </ul>
);

export const MilestoneCalendarView: React.FC<MilestoneCalendarViewProps> = ({
  workspaceId, projects, tasks, filters, loading, refreshing = false, error = '', onSelectRange, onOpenTask, onOpenProject,
}) => {
  const [exportFeedback, setExportFeedback] = useState<{ message: string; error: boolean } | null>(null);
  const { milestones, dueTasks } = useMemo(
    () => buildMilestoneCalendar(projects, tasks, filters), [projects, tasks, filters],
  );
  const invalidRange = Boolean(filters.startDate && filters.endDate && filters.startDate > filters.endDate);
  const exportDisabled = loading || refreshing || Boolean(error) || invalidRange;

  useEffect(() => {
    setExportFeedback(null);
  }, [workspaceId, projects, tasks, filters.projectId, filters.assigneeId, filters.status,
    filters.startDate, filters.endDate, loading, refreshing, error]);

  const exportCalendar = () => {
    if (exportDisabled) return;
    setExportFeedback(null);
    try {
      const baseUrl = new URL(window.location.href);
      baseUrl.hash = '';
      const { calendar, eventCount } = buildProjectCalendarExport({
        workspaceId, projects, tasks, filters, baseUrl: baseUrl.toString(),
      });
      if (!eventCount) {
        setExportFeedback({ message: '当前筛选范围内没有有效日期的未完成里程碑或到期任务可导出。', error: false });
        return;
      }
      const downloadUrl = URL.createObjectURL(new Blob([calendar], { type: 'text/calendar;charset=utf-8' }));
      const link = document.createElement('a');
      link.href = downloadUrl;
      link.download = '项目日历.ics';
      document.body.appendChild(link);
      try {
        link.click();
      } finally {
        link.remove();
        window.setTimeout(() => URL.revokeObjectURL(downloadUrl), 1000);
      }
      setExportFeedback({ message: `已导出当前筛选范围内的 ${eventCount} 项未完成事项。`, error: false });
    } catch (cause) {
      setExportFeedback({ message: `日历导出失败：${cause instanceof Error ? cause.message : String(cause)}`, error: true });
    }
  };

  return <section className="panel milestone-calendar" aria-label="近期里程碑与到期任务">
    <div className="milestone-calendar-header">
      <div>
        <h3>近期里程碑与到期任务</h3>
        <p className="muted">{filters.startDate || '不限开始日期'} 至 {filters.endDate || '不限结束日期'}（含起止日）</p>
      </div>
      <div className="milestone-range-actions" aria-label="近期交付时间范围">
        <button type="button" className="btn btn-outline" onClick={() => onSelectRange(7)}>近 7 天</button>
        <button type="button" className="btn btn-outline" onClick={() => onSelectRange(30)}>近 30 天</button>
        <button type="button" className="btn btn-outline" onClick={exportCalendar} disabled={exportDisabled} aria-describedby="project-calendar-export-scope">导出日历（.ics）</button>
      </div>
    </div>
    <p className="muted">默认查看从今天起的 7 天；可用上方日期自定义范围。里程碑沿用项目日期，完成进度按项目全部关联任务计算，任务列表遵循负责人和状态筛选。</p>
    <p className="muted" id="project-calendar-export-scope">日历仅导出当前项目、负责人、状态和日期筛选范围内有有效日期的未完成里程碑及到期任务；已完成事项、无日期和无效日期不会导出。</p>
    {exportFeedback && <p role={exportFeedback.error ? 'alert' : 'status'}>{exportFeedback.message}</p>}
    {loading ? <p role="status">正在加载近期交付…</p> : invalidRange ? <p>请调整起止日期后查看近期交付。</p> : <div className="milestone-calendar-columns">
      <section aria-label="近期项目里程碑">
        <h4>里程碑（{milestones.length}）</h4>
        {!milestones.length && <p className="muted">所选范围内暂无项目里程碑。</p>}
        <div className="milestone-project-list">
          {milestones.map(({ project, tasks: linkedTasks, totalTasks, completedTasks }) => <article key={project.id} className="milestone-project" aria-label={`里程碑：${project.title}`}>
            <h5>{onOpenProject ? <button type="button" className="milestone-task-link" aria-label={`打开里程碑项目：${project.title}`} onClick={() => onOpenProject(project.id)}>
              {project.title} · 里程碑
            </button> : `${project.title} · 里程碑`}</h5>
            <div className="milestone-task-meta">
              <time dateTime={project.meetingDate}>目标日期 {project.meetingDate}</time>
              <span className={`milestone-status ${totalTasks && totalTasks === completedTasks ? 'completed' : 'open'}`}>
                {!totalTasks ? '暂无关联任务' : totalTasks === completedTasks ? '已完成' : '进行中'}
              </span>
              {totalTasks > 0 && <span>已完成 {completedTasks} / {totalTasks} 项</span>}
            </div>
            {linkedTasks.length > 0 && <TaskList tasks={linkedTasks} kind="关联" onOpenTask={onOpenTask} />}
          </article>)}
        </div>
      </section>
      <section aria-label="近期到期任务">
        <h4>到期任务（{dueTasks.length}）</h4>
        <p className="muted">按截止日期排序，仅包含截止日在所选范围内的任务。</p>
        {dueTasks.length ? <TaskList tasks={dueTasks} kind="到期" onOpenTask={onOpenTask} /> : <p className="muted">所选范围内暂无到期任务。</p>}
      </section>
    </div>}
  </section>;
};
