import { describe, expect, it } from 'vitest';
import { createDefaultSeedBundle } from '../../data/seedData';
import {
  createWorkflowTemplateSnapshot,
  instantiateWorkflowTemplate,
} from '../workflowTemplates';

describe('workflow templates', () => {
  it('creates an independent editable workflow with a new ID', () => {
    const source = createDefaultSeedBundle().workflows[0];
    const snapshot = createWorkflowTemplateSnapshot(source.workspaceId, source);
    const template = {
      id: 'template_1',
      workspaceId: source.workspaceId,
      name: '采购审批模板',
      description: '采购申请审批流程',
      workflowSnapshot: snapshot,
      createdAt: '2026-12-15T00:00:00.000Z',
      updatedAt: '2026-12-15T00:00:00.000Z',
    };

    const copy = instantiateWorkflowTemplate(template, source.workspaceId);
    copy.name = '新的采购流程';
    copy.nodes[0].name = '副本起点';

    expect(copy.id).not.toBe(source.id);
    expect(copy.version).toBe(1);
    expect(copy.name).toBe('新的采购流程');
    expect(source.nodes[0].name).not.toBe('副本起点');
    expect(snapshot.nodes[0].name).not.toBe('副本起点');
  });

  it('rejects saving or launching a template across workspaces', () => {
    const source = createDefaultSeedBundle().workflows[0];
    expect(() => createWorkflowTemplateSnapshot('ws_other', source)).toThrow(/workspace/i);
    const snapshot = createWorkflowTemplateSnapshot(source.workspaceId, source);
    expect(() => instantiateWorkflowTemplate({
      id: 'template_1',
      workspaceId: 'ws_other',
      name: '其他空间模板',
      description: '',
      workflowSnapshot: snapshot,
      createdAt: '',
      updatedAt: '',
    }, 'ws_other')).toThrow(/workspace/i);
  });
});
