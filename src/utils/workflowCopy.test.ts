import { describe, expect, it } from 'vitest';
import type { WorkflowDefinition } from '../types/domain';
import { cloneWorkflowAsDraft } from './workflowCopy';

const workflow: WorkflowDefinition = {
  id: 'workflow-source',
  workspaceId: 'workspace-1',
  formSchemaId: 'schema-1',
  name: '采购审批',
  description: '用于采购申请的审批流程',
  version: 4,
  nodes: [
    {
      id: 'start',
      name: '开始',
      kind: 'start',
      nextNodeId: 'review',
    },
    {
      id: 'review',
      name: '部门审批',
      kind: 'serial_approval',
      assigneeIds: ['member-1', 'member-2'],
      roleCode: 'department_lead',
      slaHours: 24,
      nextNodeId: 'gate',
      allowReturnToNodeIds: ['start'],
    },
    {
      id: 'gate',
      name: '金额判断',
      kind: 'condition_gateway',
      branches: [
        {
          id: 'high-value',
          label: '高金额',
          expression: 'amount > 5000',
          targetNodeId: 'high-review',
          priority: 1,
        },
      ],
      defaultNextNodeId: 'end',
    },
    {
      id: 'high-review',
      name: '财务审批',
      kind: 'serial_approval',
      assigneeIds: ['member-3'],
      nextNodeId: 'end',
      allowReturnToNodeIds: ['start', 'review'],
    },
    {
      id: 'end',
      name: '结束',
      kind: 'end',
    },
  ],
};

describe('cloneWorkflowAsDraft', () => {
  it('preserves workflow content while creating new workflow, node, and branch IDs', () => {
    const draft = cloneWorkflowAsDraft(workflow);
    const restoredDraft: WorkflowDefinition = {
      ...draft,
      id: workflow.id,
      name: workflow.name,
      nodes: draft.nodes.map((node, index) => {
        const originalNode = workflow.nodes[index];
        return {
          ...node,
          id: originalNode.id,
          ...(originalNode.nextNodeId === undefined ? {} : { nextNodeId: originalNode.nextNodeId }),
          ...(originalNode.defaultNextNodeId === undefined
            ? {}
            : { defaultNextNodeId: originalNode.defaultNextNodeId }),
          ...(originalNode.branches === undefined
            ? {}
            : {
                branches: node.branches?.map((branch, branchIndex) => ({
                  ...branch,
                  id: originalNode.branches![branchIndex].id,
                  targetNodeId: originalNode.branches![branchIndex].targetNodeId,
                })),
              }),
          ...(originalNode.allowReturnToNodeIds === undefined
            ? {}
            : { allowReturnToNodeIds: originalNode.allowReturnToNodeIds }),
        };
      }),
    };
    const originalBranchIds = workflow.nodes.flatMap((node) => node.branches ?? []).map((branch) => branch.id);
    const draftBranchIds = draft.nodes.flatMap((node) => node.branches ?? []).map((branch) => branch.id);

    expect(draft.name).toBe('采购审批（副本草稿）');
    expect(draft.id).not.toBe(workflow.id);
    expect(draft.nodes.map((node) => node.id)).not.toEqual(workflow.nodes.map((node) => node.id));
    expect(draftBranchIds).not.toEqual(originalBranchIds);
    expect(restoredDraft).toEqual(workflow);
  });

  it('remaps every node reference to the corresponding copied node', () => {
    const draft = cloneWorkflowAsDraft(workflow);
    const copiedIdByOriginalId = new Map(
      workflow.nodes.map((node, index) => [node.id, draft.nodes[index].id]),
    );

    expect(draft.nodes[0].nextNodeId).toBe(copiedIdByOriginalId.get('review'));
    expect(draft.nodes[1].nextNodeId).toBe(copiedIdByOriginalId.get('gate'));
    expect(draft.nodes[1].allowReturnToNodeIds)
      .toEqual([copiedIdByOriginalId.get('start')]);
    expect(draft.nodes[2].defaultNextNodeId).toBe(copiedIdByOriginalId.get('end'));
    expect(draft.nodes[2].branches?.[0].targetNodeId).toBe(copiedIdByOriginalId.get('high-review'));
    expect(draft.nodes[3].allowReturnToNodeIds).toEqual([
      copiedIdByOriginalId.get('start'),
      copiedIdByOriginalId.get('review'),
    ]);
  });

  it('keeps the copy independent from the source workflow', () => {
    const draft = cloneWorkflowAsDraft(workflow);
    draft.nodes[1].assigneeIds?.push('member-4');
    const copiedBranch = draft.nodes[2].branches?.[0];
    if (copiedBranch) copiedBranch.label = '已修改';
    draft.nodes[3].allowReturnToNodeIds?.push('end');

    expect(workflow.nodes[1].assigneeIds).toEqual(['member-1', 'member-2']);
    expect(workflow.nodes[2].branches?.[0].label).toBe('高金额');
    expect(workflow.nodes[3].allowReturnToNodeIds).toEqual(['start', 'review']);
  });
});
