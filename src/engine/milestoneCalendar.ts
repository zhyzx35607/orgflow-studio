import { Meeting, ProjectTask } from '../types/domain';

export interface MilestoneCalendarFilters {
  projectId: string;
  assigneeId: string;
  status: 'all' | ProjectTask['status'];
  startDate: string;
  endDate: string;
}

export interface ProjectMilestone {
  project: Meeting;
  tasks: ProjectTask[];
  totalTasks: number;
  completedTasks: number;
}

function compareTasks(left: ProjectTask, right: ProjectTask): number {
  return (left.dueDate || '\uffff').localeCompare(right.dueDate || '\uffff') ||
    left.title.localeCompare(right.title, 'zh-CN') || left.id.localeCompare(right.id);
}

export function buildMilestoneCalendar(
  projects: Meeting[],
  tasks: ProjectTask[],
  filters: MilestoneCalendarFilters,
): { milestones: ProjectMilestone[]; dueTasks: ProjectTask[] } {
  const { projectId, assigneeId, status, startDate, endDate } = filters;
  if (startDate && endDate && startDate > endDate) return { milestones: [], dueTasks: [] };

  const inRange = (value: string) => Boolean(value &&
    (!startDate || value >= startDate) && (!endDate || value <= endDate));
  const filteredTasks = tasks.filter((task) =>
    (projectId === 'all' || task.meetingId === projectId) &&
    (assigneeId === 'all' || task.assigneeId === assigneeId) &&
    (status === 'all' || task.status === status)).sort(compareTasks);
  const milestones = projects
    .filter((project) => (projectId === 'all' || project.id === projectId) && inRange(project.meetingDate))
    .map((project) => {
      const allTasks = tasks.filter((task) => task.meetingId === project.id);
      return {
        project,
        tasks: filteredTasks.filter((task) => task.meetingId === project.id),
        totalTasks: allTasks.length,
        completedTasks: allTasks.filter((task) => task.status === 'completed').length,
      };
    })
    .filter((milestone) => (assigneeId === 'all' && status === 'all') || milestone.tasks.length > 0)
    .sort((left, right) => left.project.meetingDate.localeCompare(right.project.meetingDate) ||
      left.project.title.localeCompare(right.project.title, 'zh-CN') || left.project.id.localeCompare(right.project.id));

  return { milestones, dueTasks: filteredTasks.filter((task) => inRange(task.dueDate)) };
}
