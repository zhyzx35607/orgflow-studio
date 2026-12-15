import type { WorkflowDefinition, WorkflowTemplate } from '../types/domain';

export type WorkflowTemplateOverrides = Partial<WorkflowDefinition>;

function createWorkflowId(): string {
  const suffix = typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function'
    ? crypto.randomUUID()
    : `${Date.now().toString(36)}_${Math.random().toString(36).slice(2)}`;
  return `wf_${suffix}`;
}

export function createWorkflowTemplateSnapshot(
  workspaceId: string,
  workflow: WorkflowDefinition,
): WorkflowDefinition {
  if (workflow.workspaceId !== workspaceId) {
    throw new Error('Workflow does not belong to the requested workspace');
  }

  return {
    ...structuredClone(workflow),
    id: '',
    workspaceId,
    version: 1,
  };
}

export function instantiateWorkflowTemplate(
  template: WorkflowTemplate,
  workspaceId: string,
  overrides: WorkflowTemplateOverrides = {},
): WorkflowDefinition {
  if (template.workspaceId !== workspaceId || template.workflowSnapshot.workspaceId !== workspaceId) {
    throw new Error('Workflow template does not belong to the requested workspace');
  }
  if (overrides.workspaceId !== undefined && overrides.workspaceId !== workspaceId) {
    throw new Error('Workflow overrides cannot change the workspace');
  }

  return {
    ...structuredClone(template.workflowSnapshot),
    ...structuredClone(overrides),
    id: createWorkflowId(),
    workspaceId,
    version: 1,
  };
}

export const instantiateWorkflowFromTemplate = instantiateWorkflowTemplate;
