import { ProjectTask } from '../types/domain';

export interface PersonalAgendaBuckets {
  overdue: ProjectTask[];
  today: ProjectTask[];
  upcoming: ProjectTask[];
}

function localDateString(date: Date): string {
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(date.getDate()).padStart(2, '0')}`;
}

export function addPersonalAgendaDays(date: string, count: number): string {
  const [year, month, day] = date.split('-').map(Number);
  const result = new Date(year, month - 1, day);
  result.setDate(result.getDate() + count);
  return localDateString(result);
}

export function getPersonalAgendaBuckets(
  tasks: ProjectTask[],
  currentActorId: string,
  today: string,
  upcomingDays = 14,
): PersonalAgendaBuckets {
  const horizon = addPersonalAgendaDays(today, upcomingDays);
  const assigned = tasks
    .filter((task) => task.assigneeId === currentActorId && task.status === 'open' && Boolean(task.dueDate))
    .filter((task) => task.dueDate <= horizon)
    .sort((left, right) => left.dueDate.localeCompare(right.dueDate)
      || left.title.localeCompare(right.title, 'zh-CN'));

  return {
    overdue: assigned.filter((task) => task.dueDate < today),
    today: assigned.filter((task) => task.dueDate === today),
    upcoming: assigned.filter((task) => task.dueDate > today),
  };
}
