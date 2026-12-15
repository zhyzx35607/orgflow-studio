import { afterEach, expect, it } from 'vitest';
import { defaultGateway } from './gateway';

afterEach(() => localStorage.clear());

it('creates a task from an edited template draft in another project', async () => {
  defaultGateway.setMode('local');
  defaultGateway.resetLocalDemoData();
  const sourcePassage = '确认发布检查项。';
  const sourceProject = await defaultGateway.createMeeting('ws_nebula', {
    title: '模板来源项目', meetingDate: '2026-12-11', notes: sourcePassage, createdBy: 'mem_zhou',
  });
  const [sourceTask] = await defaultGateway.createProjectTasks('ws_nebula', sourceProject.id, 'mem_zhou', [{
    title: '确认发布', assigneeId: 'mem_zhou', dueDate: '2026-12-13', sourcePassage,
  }]);
  await defaultGateway.updateProjectTask('ws_nebula', sourceTask.id, 'mem_zhou', { checklistItems: ['检查环境'] });
  const template = await defaultGateway.saveProjectChecklistTemplate(
    'ws_nebula', 'mem_zhou', '发布检查模板', sourceProject.id, [sourceTask.id],
  );
  expect(template.tasks![0]).toMatchObject({ assigneeId: '', assigneeName: '', dueDateOffsetDays: null });
  const targetProject = await defaultGateway.createMeeting('ws_nebula', {
    title: '模板目标项目', meetingDate: '2026-12-20', notes: '', createdBy: 'mem_zhou',
  });
  const editedDraft = {
    id: template.tasks![0].id,
    title: '确认客户环境发布',
    sourcePassage: '更新后的任务说明',
    checklistItems: ['更新后的检查项'],
    assigneeId: 'mem_zhou',
    dueDateOffsetDays: 2,
  };

  const preview = await defaultGateway.previewProjectChecklistTemplate(
    'ws_nebula', template.id, 'mem_zhou', '2026-12-20', [editedDraft],
  );
  expect(preview.tasks[0]).toMatchObject({
    sourcePassage: '更新后的任务说明', checklistItems: ['更新后的检查项'],
  });
  const [created] = await defaultGateway.applyProjectChecklistTemplate(
    'ws_nebula', 'mem_zhou', targetProject.id, template.id, '2026-12-20', [editedDraft],
  );

  expect(created).toMatchObject({
    meetingId: targetProject.id,
    title: '确认客户环境发布',
    sourcePassage: '更新后的任务说明',
    checklistItems: ['更新后的检查项'],
    dueDate: '2026-12-22',
  });
});

it('copies local template dependencies with copied task IDs', async () => {
  defaultGateway.setMode('local');
  defaultGateway.resetLocalDemoData();
  const sourceProject = await defaultGateway.createMeeting('ws_nebula', {
    title: '依赖来源项目',
    meetingDate: '2026-12-11',
    notes: '准备发布。完成发布。',
    createdBy: 'mem_zhou',
  });
  const [firstTask, secondTask] = await defaultGateway.createProjectTasks('ws_nebula', sourceProject.id, 'mem_zhou', [
    { title: '准备发布', assigneeId: 'mem_zhou', dueDate: '2026-12-13', sourcePassage: '准备发布。' },
    { title: '完成发布', assigneeId: 'mem_zhou', dueDate: '2026-12-14', sourcePassage: '完成发布。' },
  ]);
  await defaultGateway.updateProjectTask('ws_nebula', secondTask.id, 'mem_zhou', {
    dependsOnTaskIds: [firstTask.id],
  });
  const template = await defaultGateway.saveProjectChecklistTemplate(
    'ws_nebula', 'mem_zhou', '依赖模板', sourceProject.id, [firstTask.id, secondTask.id],
  );
  const copied = await defaultGateway.copyProjectChecklistTemplate('ws_nebula', 'mem_zhou', template.id);
  const [copiedFirst, copiedSecond] = copied.tasks!;

  expect(copied.id).not.toBe(template.id);
  expect(copiedFirst.id).not.toBe(template.tasks![0].id);
  expect(copiedSecond.id).not.toBe(template.tasks![1].id);
  expect(copiedSecond.dependsOnTaskIds).toEqual([copiedFirst.id]);

  const targetProject = await defaultGateway.createMeeting('ws_nebula', {
    title: '依赖目标项目', meetingDate: '2026-12-20', notes: '', createdBy: 'mem_zhou',
  });
  const [createdFirst, createdSecond] = await defaultGateway.applyProjectChecklistTemplate(
    'ws_nebula',
    'mem_zhou',
    targetProject.id,
    copied.id,
    '2026-12-20',
    copied.tasks!.map((task) => ({
      id: task.id,
      title: task.title,
      sourcePassage: task.sourcePassage,
      checklistItems: [...task.checklistItems],
      assigneeId: '',
      dueDateOffsetDays: null,
      groupName: task.groupName ?? null,
      dependsOnTaskIds: [...(task.dependsOnTaskIds ?? [])],
    })),
  );

  expect(createdSecond.dependsOnTaskIds).toEqual([createdFirst.id]);
});
