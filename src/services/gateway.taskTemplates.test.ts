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
