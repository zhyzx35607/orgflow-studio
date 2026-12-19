import type { WorkflowDefinition } from '../types/domain';

export function cloneWorkflowAsDraft(workflow: WorkflowDefinition): WorkflowDefinition {
  const clonedWorkflow = structuredClone(workflow);
  const nodeIdMap = new Map<string, string>(
    clonedWorkflow.nodes.map((node): [string, string] => [node.id, `node_${crypto.randomUUID()}`]),
  );
  const remapNodeId = (nodeId: string) => nodeIdMap.get(nodeId) ?? nodeId;

  return {
    ...clonedWorkflow,
    id: `workflow_${crypto.randomUUID()}`,
    name: `${workflow.name}（副本草稿）`,
    nodes: clonedWorkflow.nodes.map((node) => ({
      ...node,
      id: nodeIdMap.get(node.id)!,
      ...(node.nextNodeId === undefined ? {} : { nextNodeId: remapNodeId(node.nextNodeId) }),
      ...(node.defaultNextNodeId === undefined
        ? {}
        : { defaultNextNodeId: remapNodeId(node.defaultNextNodeId) }),
      ...(node.branches === undefined
        ? {}
        : {
            branches: node.branches.map((branch) => ({
              ...branch,
              id: `branch_${crypto.randomUUID()}`,
              targetNodeId: remapNodeId(branch.targetNodeId),
            })),
          }),
      ...(node.allowReturnToNodeIds === undefined
        ? {}
        : { allowReturnToNodeIds: node.allowReturnToNodeIds.map(remapNodeId) }),
    })),
  };
}
