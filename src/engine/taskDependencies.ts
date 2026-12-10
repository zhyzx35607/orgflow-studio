import { ProjectTask } from '../types/domain';

const compareTaskOrder = (left: ProjectTask, right: ProjectTask) =>
  (left.taskOrder ?? 0) - (right.taskOrder ?? 0) ||
  left.createdAt.localeCompare(right.createdAt) ||
  left.id.localeCompare(right.id);

/** Returns tasks in a stable topological order, keeping malformed cycles visible at the end. */
export function orderTasksByDependencies(tasks: ProjectTask[]): ProjectTask[] {
  const taskById = new Map(tasks.map((task) => [task.id, task]));
  const dependencies = new Map(tasks.map((task) => [
    task.id,
    [...new Set(task.dependsOnTaskIds ?? [])].filter((id) => taskById.has(id)),
  ]));
  const dependents = new Map(tasks.map((task) => [task.id, [] as string[]]));
  const remainingDependencies = new Map<string, number>();

  for (const task of tasks) {
    const taskDependencies = dependencies.get(task.id) ?? [];
    remainingDependencies.set(task.id, taskDependencies.length);
    for (const dependencyId of taskDependencies) dependents.get(dependencyId)?.push(task.id);
  }

  const ready = tasks.filter((task) => remainingDependencies.get(task.id) === 0).sort(compareTaskOrder);
  const ordered: ProjectTask[] = [];
  while (ready.length) {
    const task = ready.shift();
    if (!task) break;
    ordered.push(task);
    for (const dependentId of dependents.get(task.id) ?? []) {
      const remaining = (remainingDependencies.get(dependentId) ?? 1) - 1;
      remainingDependencies.set(dependentId, remaining);
      if (remaining === 0) {
        const dependent = taskById.get(dependentId);
        if (dependent) {
          ready.push(dependent);
          ready.sort(compareTaskOrder);
        }
      }
    }
  }

  const orderedIds = new Set(ordered.map((task) => task.id));
  return [...ordered, ...tasks.filter((task) => !orderedIds.has(task.id)).sort(compareTaskOrder)];
}

export function areTaskDependenciesComplete(task: ProjectTask, tasks: ProjectTask[]): boolean {
  const taskById = new Map(tasks.map((candidate) => [candidate.id, candidate]));
  return (task.dependsOnTaskIds ?? []).every((dependencyId) => {
    const dependency = taskById.get(dependencyId);
    return dependency?.status === 'completed';
  });
}
