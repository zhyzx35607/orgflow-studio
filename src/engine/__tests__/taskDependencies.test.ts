import { describe, expect, it } from 'vitest';
import { ProjectTask } from '../../types/domain';
import { areTaskDependenciesComplete, orderTasksByDependencies } from '../taskDependencies';

const task = (id: string, dependsOnTaskIds: string[] = [], status: ProjectTask['status'] = 'open'): ProjectTask => ({
  id,
  workspaceId: 'workspace',
  meetingId: 'project',
  title: id,
  assigneeId: 'member',
  assigneeName: '成员',
  meetingTitle: '项目',
  dueDate: '2026-12-31',
  sourcePassage: id,
  status,
  dependsOnTaskIds,
  createdAt: `2026-01-0${id === 'a' ? '1' : id === 'b' ? '2' : '3'}`,
  updatedAt: '2026-01-01',
});

describe('task dependencies', () => {
  it('orders a multi-level chain before dependents and updates readiness when predecessors complete', () => {
    const root = task('c');
    const middle = task('b', ['c']);
    const leaf = task('a', ['b']);

    expect(orderTasksByDependencies([leaf, middle, root]).map(({ id }) => id)).toEqual(['c', 'b', 'a']);
    expect(areTaskDependenciesComplete(leaf, [leaf, middle, root])).toBe(false);
    expect(areTaskDependenciesComplete(leaf, [leaf])).toBe(false);
    expect(areTaskDependenciesComplete(middle, [leaf, task('b', ['c']), task('c', [], 'completed')])).toBe(true);
  });
});
