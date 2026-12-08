import React, { useMemo, useState } from 'react';
import { ChevronLeft, ChevronRight, Download } from 'lucide-react';
import { ProjectTask, TimeEntry, WorkspaceMember } from '../types/domain';
import { escapeCsvCell } from '../utils/csv';
import './TimeEntriesView.css';

interface TimeEntriesViewProps {
  workspaceId: string;
  members: WorkspaceMember[];
  tasks: ProjectTask[];
  entries: TimeEntry[];
  onOpenOriginalTask(taskId: string): void;
}

interface TimeReportRow {
  projectId: string;
  projectName: string;
  memberId: string;
  memberName: string;
  taskId: string;
  taskTitle: string;
  minutes: number;
}

function localDateKey(date: Date): string {
  const year = date.getFullYear();
  const month = String(date.getMonth() + 1).padStart(2, '0');
  const day = String(date.getDate()).padStart(2, '0');
  return `${year}-${month}-${day}`;
}

function weekBounds(anchor: string): { start: string; end: string } {
  const date = new Date(`${anchor}T12:00:00`);
  const dayFromMonday = (date.getDay() + 6) % 7;
  date.setDate(date.getDate() - dayFromMonday);
  const start = localDateKey(date);
  date.setDate(date.getDate() + 7);
  return { start, end: localDateKey(date) };
}

function moveWeek(anchor: string, offset: number): string {
  const date = new Date(`${anchor}T12:00:00`);
  date.setDate(date.getDate() + offset * 7);
  return localDateKey(date);
}

function formatMinutes(minutes: number): string {
  const hours = Math.floor(minutes / 60);
  const remainder = minutes % 60;
  return hours ? `${hours} 小时 ${remainder} 分` : `${remainder} 分`;
}

export const TimeEntriesView: React.FC<TimeEntriesViewProps> = ({
  workspaceId,
  members,
  tasks,
  entries,
  onOpenOriginalTask,
}) => {
  const [weekAnchor, setWeekAnchor] = useState(() => localDateKey(new Date()));
  const [memberFilter, setMemberFilter] = useState('all');
  const [projectFilter, setProjectFilter] = useState('all');
  const { start: weekStart, end: weekEnd } = weekBounds(weekAnchor);

  const taskById = useMemo(() => new Map(
    tasks.filter((task) => task.workspaceId === workspaceId).map((task) => [task.id, task]),
  ), [tasks, workspaceId]);
  const memberById = useMemo(() => new Map(members.map((member) => [member.id, member])), [members]);
  const visibleEntries = useMemo(() => entries.filter((entry) =>
    entry.workspaceId === workspaceId && taskById.has(entry.taskId),
  ), [entries, taskById, workspaceId]);

  const projectOptions = useMemo(() => {
    const projects = new Map<string, string>();
    for (const task of taskById.values()) projects.set(task.meetingId, task.meetingTitle);
    return [...projects].map(([id, name]) => ({ id, name })).sort((left, right) =>
      left.name.localeCompare(right.name, 'zh-CN'),
    );
  }, [taskById]);

  const weekEntries = useMemo(() => visibleEntries.filter((entry) =>
    entry.status === 'completed' && entry.date >= weekStart && entry.date < weekEnd &&
    (memberFilter === 'all' || entry.memberId === memberFilter) &&
    (projectFilter === 'all' || entry.projectId === projectFilter),
  ), [memberFilter, projectFilter, weekEnd, weekStart, visibleEntries]);

  const reportRows = useMemo(() => {
    const groups = new Map<string, TimeReportRow>();
    for (const entry of weekEntries) {
      const task = taskById.get(entry.taskId);
      if (!task) continue;
      const key = `${entry.projectId}\u0000${entry.memberId}\u0000${entry.taskId}`;
      const group = groups.get(key) ?? {
        projectId: entry.projectId,
        projectName: task.meetingTitle,
        memberId: entry.memberId,
        memberName: memberById.get(entry.memberId)?.name ?? entry.memberName,
        taskId: entry.taskId,
        taskTitle: task.title,
        minutes: 0,
      };
      group.minutes += entry.durationMinutes;
      groups.set(key, group);
    }
    return [...groups.values()].sort((left, right) =>
      left.projectName.localeCompare(right.projectName, 'zh-CN') ||
      left.memberName.localeCompare(right.memberName, 'zh-CN') ||
      left.taskTitle.localeCompare(right.taskTitle, 'zh-CN'),
    );
  }, [memberById, taskById, weekEntries]);

  const totalMinutes = reportRows.reduce((sum, row) => sum + row.minutes, 0);
  const lastDay = localDateKey(new Date(new Date(`${weekEnd}T12:00:00`).getTime() - 24 * 60 * 60 * 1000));
  const weekLabel = `${weekStart} 至 ${lastDay}`;

  const downloadCsv = () => {
    const rows = [
      ['项目', '成员', '任务', '实际用时（分钟）', '实际用时', '周次'],
      ...reportRows.map((row) => [
        row.projectName,
        row.memberName,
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
    window.setTimeout(() => URL.revokeObjectURL(url), 0);
  };

  return (
    <section className="time-entries-page" aria-label="项目工时周报">
      <div className="time-entries-heading">
        <div>
          <h2>项目工时周报</h2>
          <p className="muted">按项目、成员和任务汇总实际记录的用时。</p>
        </div>
      </div>

      <section className="panel">
        <div className="panel-header time-report-header">
          <div>
            <h3>本周实际用时</h3>
            <span className="muted">{weekLabel} · 合计 {formatMinutes(totalMinutes)}</span>
          </div>
          <div className="time-report-controls">
            <button type="button" className="icon-btn" aria-label="上一周" onClick={() => setWeekAnchor((anchor) => moveWeek(anchor, -1))}>
              <ChevronLeft size={17} />
            </button>
            <label className="time-report-week-label">周次
              <input aria-label="选择周次日期" type="date" value={weekAnchor} onChange={(event) => event.target.value && setWeekAnchor(event.target.value)} />
            </label>
            <button type="button" className="icon-btn" aria-label="下一周" onClick={() => setWeekAnchor((anchor) => moveWeek(anchor, 1))}>
              <ChevronRight size={17} />
            </button>
            <select aria-label="按成员筛选" value={memberFilter} onChange={(event) => setMemberFilter(event.target.value)}>
              <option value="all">全部成员</option>
              {members.map((member) => <option key={member.id} value={member.id}>{member.name}</option>)}
            </select>
            <select aria-label="按项目筛选" value={projectFilter} onChange={(event) => setProjectFilter(event.target.value)}>
              <option value="all">全部项目</option>
              {projectOptions.map((project) => <option key={project.id} value={project.id}>{project.name}</option>)}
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
                <tr key={`${row.projectId}:${row.memberId}:${row.taskId}`}>
                  <td>{row.projectName}</td>
                  <td>{row.memberName}</td>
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
    </section>
  );
};
