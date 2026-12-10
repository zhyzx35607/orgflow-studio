import { ProjectTask, WorkspaceMember } from '../types/domain';

export interface WeekRange {
  startDate: string;
  endDate: string;
}

export interface WeeklyMemberWorkload {
  member: WorkspaceMember;
  openTasks: ProjectTask[];
  weekTasks: ProjectTask[];
  dueTasks: ProjectTask[];
  overdueTasks: ProjectTask[];
  overdueCount: number;
}

export interface WeeklyWorkloadSummary {
  workloads: WeeklyMemberWorkload[];
  unassignedTasks: ProjectTask[];
}

function dateString(value: Date): string {
  return `${value.getFullYear()}-${String(value.getMonth() + 1).padStart(2, '0')}-${String(value.getDate()).padStart(2, '0')}`;
}

export function getWeekRange(anchorDate: string): WeekRange {
  const [year, month, day] = anchorDate.split('-').map(Number);
  const start = new Date(year, month - 1, day);
  start.setDate(start.getDate() - ((start.getDay() + 6) % 7));
  const end = new Date(start);
  end.setDate(end.getDate() + 6);
  return { startDate: dateString(start), endDate: dateString(end) };
}

function taskFallsInWeek(task: ProjectTask, range: WeekRange): boolean {
  const dueDateInWeek = Boolean(task.dueDate) && task.dueDate >= range.startDate && task.dueDate <= range.endDate;
  const scheduledInWeek = Boolean(task.startDate && task.endDate) &&
    task.endDate! >= range.startDate && task.startDate! <= range.endDate;
  return dueDateInWeek || scheduledInWeek;
}

function compareTasks(left: ProjectTask, right: ProjectTask): number {
  return left.dueDate.localeCompare(right.dueDate) || left.title.localeCompare(right.title, 'zh-CN');
}

export function buildWeeklyWorkloads(
  tasks: ProjectTask[],
  members: WorkspaceMember[],
  range: WeekRange,
  today: string,
): WeeklyWorkloadSummary {
  const currentWeek = today >= range.startDate && today <= range.endDate;
  const openTasks = tasks.filter((task) => task.status === 'open');
  const weekTasks = openTasks.filter((task) => taskFallsInWeek(task, range));
  const overdueTasks = currentWeek
    ? openTasks.filter((task) => Boolean(task.dueDate) && task.dueDate < today)
    : [];
  const memberIds = new Set(members.map((member) => member.id));
  const workloads = members.map((member): WeeklyMemberWorkload => {
    const memberTasks = openTasks.filter((task) => task.assigneeId === member.id).sort(compareTasks);
    const memberWeekTasks = weekTasks.filter((task) => task.assigneeId === member.id).sort(compareTasks);
    const memberDueTasks = memberWeekTasks.filter((task) =>
      Boolean(task.dueDate) && task.dueDate >= range.startDate && task.dueDate <= range.endDate,
    );
    const memberOverdueTasks = overdueTasks.filter((task) => task.assigneeId === member.id).sort(compareTasks);
    return {
      member,
      openTasks: memberTasks,
      weekTasks: memberWeekTasks,
      dueTasks: memberDueTasks,
      overdueTasks: memberOverdueTasks,
      overdueCount: memberOverdueTasks.length,
    };
  }).sort((left, right) => right.weekTasks.length - left.weekTasks.length || right.openTasks.length - left.openTasks.length || left.member.name.localeCompare(right.member.name, 'zh-CN'));
  const unassignedTasks = openTasks
    .filter((task) => !task.assigneeId || !memberIds.has(task.assigneeId))
    .sort(compareTasks);

  return { workloads, unassignedTasks };
}
