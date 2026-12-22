import { describe, expect, it } from 'vitest';
import { Meeting, ProjectTask } from '../types/domain';
import { buildMilestoneCalendar, MilestoneCalendarFilters } from './milestoneCalendar';

const filters: MilestoneCalendarFilters = {
  projectId: 'all', assigneeId: 'all', status: 'all',
  startDate: '2026-12-22', endDate: '2026-12-28',
};

function project(id: string, meetingDate = '2026-12-22'): Meeting {
  return {
    id, workspaceId: 'ws_nebula', title: `项目${id}`, meetingDate, notes: '',
    createdBy: 'mem_lin', createdAt: '', updatedAt: '',
  };
}

function task(id: string, changes: Partial<ProjectTask> = {}): ProjectTask {
  return {
    id, workspaceId: 'ws_nebula', meetingId: 'alpha', title: `任务${id}`,
    assigneeId: 'mem_lin', assigneeName: '林知夏', meetingTitle: '项目alpha',
    dueDate: '2026-12-22', status: 'open', sourcePassage: '', dependsOnTaskIds: [],
    createdAt: '', updatedAt: '', ...changes,
  };
}

describe('近期里程碑与到期任务', () => {
  it('包含起止边界和已完成任务，仅按截止日而不是排期筛选到期任务', () => {
    const tasks = [
      task('end', { dueDate: '2026-12-28', status: 'completed' }),
      task('after', { dueDate: '2026-12-29', startDate: '2026-12-22', endDate: '2026-12-28' }),
      task('before', { dueDate: '2026-12-21' }),
      task('start'),
      task('undated', { dueDate: '' }),
    ];
    const result = buildMilestoneCalendar([project('alpha')], tasks, filters);
    expect(result.dueTasks.map(({ id }) => id)).toEqual(['start', 'end']);
    expect(result.milestones[0].tasks).toHaveLength(5);
    expect(tasks[0].id).toBe('end');
  });

  it('按项目日期排序里程碑，保留无任务项目并排除范围外项目', () => {
    const result = buildMilestoneCalendar([
      project('last', '2026-12-28'), project('after', '2026-12-29'),
      project('first'), project('before', '2026-12-21'),
    ], [], filters);
    expect(result.milestones.map(({ project: value }) => value.id)).toEqual(['first', 'last']);
    expect(result.milestones[0]).toMatchObject({ totalTasks: 0, completedTasks: 0, tasks: [] });
  });

  it('联动项目、负责人和状态，但进度始终使用项目全部关联任务', () => {
    const tasks = [
      task('completed', { status: 'completed', dueDate: '2027-01-10' }),
      task('open', { assigneeId: 'mem_zhou' }),
      task('other', { meetingId: 'beta', status: 'completed' }),
    ];
    const result = buildMilestoneCalendar([project('alpha'), project('beta')], tasks, {
      ...filters, projectId: 'alpha', assigneeId: 'mem_lin', status: 'completed',
    });
    expect(result.milestones).toHaveLength(1);
    expect(result.milestones[0]).toMatchObject({ totalTasks: 2, completedTasks: 1 });
    expect(result.milestones[0].tasks.map(({ id }) => id)).toEqual(['completed']);
    expect(result.dueTasks).toEqual([]);
    expect(buildMilestoneCalendar([project('alpha')], tasks, {
      ...filters, assigneeId: 'mem_zhou', status: 'completed',
    }).milestones).toEqual([]);
  });

  it('支持单边或不限日期，开始日期晚于结束日期时返回空结果', () => {
    const tasks = [task('before', { dueDate: '2026-12-21' }), task('after', { dueDate: '2027-01-02' })];
    expect(buildMilestoneCalendar([], tasks, { ...filters, startDate: '' }).dueTasks.map(({ id }) => id)).toEqual(['before']);
    expect(buildMilestoneCalendar([], tasks, { ...filters, endDate: '' }).dueTasks.map(({ id }) => id)).toEqual(['after']);
    expect(buildMilestoneCalendar([], tasks, { ...filters, startDate: '', endDate: '' }).dueTasks).toHaveLength(2);
    expect(buildMilestoneCalendar([project('alpha')], tasks, {
      ...filters, startDate: '2026-12-29',
    })).toEqual({ milestones: [], dueTasks: [] });
  });
});
