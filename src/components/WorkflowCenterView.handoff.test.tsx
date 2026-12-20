import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import '@testing-library/jest-dom/vitest';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import type { WorkflowDefinition, WorkflowTicket, WorkspaceMember } from '../types/domain';
import { exportWorkflowHandoffMarkdown, workflowHandoffFilename } from '../utils/workflowHandoff';
import { WorkflowCenterView } from './WorkflowCenterView';

const originalCreateObjectURL = Object.getOwnPropertyDescriptor(URL, 'createObjectURL');
const originalRevokeObjectURL = Object.getOwnPropertyDescriptor(URL, 'revokeObjectURL');
const createObjectURL = vi.fn((_blob: Blob) => 'blob:workflow-handoff');
const revokeObjectURL = vi.fn();
const networkRequest = vi.fn();
let downloadedLink: HTMLAnchorElement | undefined;
let linkConnectedAtClick = false;

const member: WorkspaceMember = {
  id: 'member-handoff',
  workspaceId: 'workspace-handoff',
  departmentId: 'department-handoff',
  name: '林审批',
  title: '部门负责人',
  email: 'reviewer@example.test',
  roleIds: [],
};
const members = [member];

const makeWorkflow = (overrides: Partial<WorkflowDefinition> = {}): WorkflowDefinition => ({
  id: 'workflow-handoff',
  workspaceId: member.workspaceId,
  formSchemaId: 'schema-handoff',
  name: '采购审批流程',
  description: '采购申请的交接说明',
  version: 2,
  nodes: [
    { id: 'start', name: '申请人发起', kind: 'start', nextNodeId: 'review' },
    {
      id: 'review', name: '部门负责人审批', kind: 'serial_approval',
      assigneeIds: [member.id], nextNodeId: 'end', slaHours: 24,
    },
    { id: 'end', name: '归档完成', kind: 'end' },
  ],
  ...overrides,
});

const makeTicket = (overrides: Partial<WorkflowTicket> = {}): WorkflowTicket => ({
  id: 'ticket-handoff',
  workspaceId: member.workspaceId,
  formSchemaId: 'schema-handoff',
  formVersion: 1,
  workflowId: 'workflow-handoff',
  title: '采购测试工单',
  applicantId: member.id,
  applicantName: member.name,
  status: 'in_review',
  currentNodeId: 'review',
  currentAssignees: [member.id],
  nodeVotes: {},
  values: { purpose: '仅存于工单、不应导出的申请内容' },
  nodeEnteredAt: '2026-12-20T09:00:00.000Z',
  isOverdue: false,
  createdAt: '2026-12-20T08:00:00.000Z',
  updatedAt: '2026-12-20T09:00:00.000Z',
  auditLogs: [],
  ...overrides,
});

const renderView = (workflows: WorkflowDefinition[], tickets: WorkflowTicket[] = []) => {
  const onSaveWorkflow = vi.fn(async () => {});
  const onActOnTicket = vi.fn(async () => {});
  render(
    <WorkflowCenterView
      workflows={workflows}
      tickets={tickets}
      members={members}
      currentActor={member}
      canApproveTickets
      onSaveWorkflow={onSaveWorkflow}
      onActOnTicket={onActOnTicket}
    />,
  );
  return { onSaveWorkflow, onActOnTicket };
};

const readDownloadedMarkdown = async (workflow: WorkflowDefinition): Promise<string> => {
  expect(createObjectURL).toHaveBeenCalledOnce();
  const blob = createObjectURL.mock.calls[0][0];
  expect(blob).toBeInstanceOf(Blob);
  expect(blob.type).toBe('text/markdown;charset=utf-8');
  expect(downloadedLink?.download).toBe(workflowHandoffFilename(workflow));
  expect(downloadedLink?.download).toMatch(new RegExp(`${workflow.name}.*交接文档\\.md$`));
  expect(downloadedLink?.href).toBe('blob:workflow-handoff');
  expect(linkConnectedAtClick).toBe(true);
  expect(downloadedLink?.isConnected).toBe(false);
  const markdown = await new Promise<string>((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result));
    reader.onerror = () => reject(reader.error);
    reader.readAsText(blob, 'UTF-8');
  });
  expect(markdown).toBe(exportWorkflowHandoffMarkdown(workflow, members));
  expect(markdown).toContain(workflow.name);
  expect(markdown).toContain('部门负责人审批');
  expect(markdown).toContain(member.name);
  expect(markdown).toContain('```mermaid');
  await waitFor(() => expect(revokeObjectURL).toHaveBeenCalledOnce());
  expect(revokeObjectURL).toHaveBeenCalledWith('blob:workflow-handoff');
  return markdown;
};

beforeEach(() => {
  createObjectURL.mockClear();
  revokeObjectURL.mockClear();
  networkRequest.mockClear();
  downloadedLink = undefined;
  linkConnectedAtClick = false;
  Object.defineProperty(URL, 'createObjectURL', { configurable: true, value: createObjectURL });
  Object.defineProperty(URL, 'revokeObjectURL', { configurable: true, value: revokeObjectURL });
  vi.stubGlobal('fetch', networkRequest);
  vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) {
    downloadedLink = this;
    linkConnectedAtClick = this.isConnected;
  });
});

afterEach(() => {
  cleanup();
  if (originalCreateObjectURL) Object.defineProperty(URL, 'createObjectURL', originalCreateObjectURL);
  else Reflect.deleteProperty(URL, 'createObjectURL');
  if (originalRevokeObjectURL) Object.defineProperty(URL, 'revokeObjectURL', originalRevokeObjectURL);
  else Reflect.deleteProperty(URL, 'revokeObjectURL');
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

it('downloads the displayed workflow from its topology header without a ticket or any persistence', async () => {
  const workflow = makeWorkflow();
  const workflows = [workflow];
  const tickets: WorkflowTicket[] = [];
  const originalInputs = JSON.stringify({ workflows, tickets, members });
  const { onSaveWorkflow, onActOnTicket } = renderView(workflows, tickets);
  const exportButton = screen.getByRole('button', { name: '导出交接文档' });
  expect(exportButton.closest('.panel-header')).toContainElement(
    screen.getByRole('heading', { name: /流程编排拓扑/ }),
  );
  expect(screen.getByText('普通 Markdown 可查看步骤，支持 Mermaid 的阅读器可查看流程图；文档只包含现有信息。')).toBeInTheDocument();

  fireEvent.click(exportButton);

  await readDownloadedMarkdown(workflow);
  expect(onSaveWorkflow).not.toHaveBeenCalled();
  expect(onActOnTicket).not.toHaveBeenCalled();
  expect(networkRequest).not.toHaveBeenCalled();
  expect(JSON.stringify({ workflows, tickets, members })).toBe(originalInputs);
});

it.each([true, false])('exports the active ticket snapshot even when its latest definition is present: %s', async (includeLatest) => {
  const snapshot = makeWorkflow({ name: '工单提交时的采购流程', version: 1 });
  const latest = makeWorkflow({ name: '最新修改不应导出', version: 99, description: '仅在最新流程中的说明' });
  const ticket = makeTicket({ workflowSnapshot: snapshot });
  const workflows = includeLatest ? [latest] : [];
  const tickets = [ticket];
  const originalInputs = JSON.stringify({ workflows, tickets, members });
  const { onSaveWorkflow, onActOnTicket } = renderView(workflows, tickets);

  fireEvent.click(screen.getByRole('button', { name: '导出交接文档' }));

  const markdown = await readDownloadedMarkdown(snapshot);
  expect(markdown).not.toContain(latest.name);
  expect(markdown).not.toContain(latest.description);
  expect(markdown).not.toContain(String(ticket.values.purpose));
  expect(onSaveWorkflow).not.toHaveBeenCalled();
  expect(onActOnTicket).not.toHaveBeenCalled();
  expect(networkRequest).not.toHaveBeenCalled();
  expect(JSON.stringify({ workflows, tickets, members })).toBe(originalInputs);
});

it('exports the selected ticket workflow rather than the first workflow when no snapshot exists', async () => {
  const unrelated = makeWorkflow({ id: 'workflow-unrelated', name: '其他流程不应导出' });
  const selected = makeWorkflow();
  const { onSaveWorkflow, onActOnTicket } = renderView([unrelated, selected], [makeTicket()]);

  fireEvent.click(screen.getByRole('button', { name: '导出交接文档' }));

  const markdown = await readDownloadedMarkdown(selected);
  expect(markdown).not.toContain(unrelated.name);
  expect(onSaveWorkflow).not.toHaveBeenCalled();
  expect(onActOnTicket).not.toHaveBeenCalled();
  expect(networkRequest).not.toHaveBeenCalled();
});

it('exports the newly displayed snapshot after switching tickets', async () => {
  const firstSnapshot = makeWorkflow({ name: '第一份工单的流程快照' });
  const secondSnapshot = makeWorkflow({ name: '第二份工单的流程快照', version: 1 });
  const tickets = [
    makeTicket({ workflowSnapshot: firstSnapshot }),
    makeTicket({ id: 'ticket-second', title: '第二份采购工单', workflowSnapshot: secondSnapshot }),
  ];
  const { onSaveWorkflow, onActOnTicket } = renderView([makeWorkflow()], tickets);

  fireEvent.click(screen.getByText('第二份采购工单'));
  expect(screen.getByRole('heading', { name: /流程编排拓扑/ })).toHaveTextContent(secondSnapshot.name);
  fireEvent.click(screen.getByRole('button', { name: '导出交接文档' }));

  const markdown = await readDownloadedMarkdown(secondSnapshot);
  expect(markdown).not.toContain(firstSnapshot.name);
  expect(onSaveWorkflow).not.toHaveBeenCalled();
  expect(onActOnTicket).not.toHaveBeenCalled();
  expect(networkRequest).not.toHaveBeenCalled();
});

it.each([false, true])('does not offer an export without a displayable workflow, with a ticket: %s', (includeTicket) => {
  const { onSaveWorkflow, onActOnTicket } = renderView([], includeTicket ? [makeTicket()] : []);

  expect(screen.queryByRole('button', { name: '导出交接文档' })).not.toBeInTheDocument();
  expect(screen.queryByRole('heading', { name: /流程编排拓扑/ })).not.toBeInTheDocument();
  expect(createObjectURL).not.toHaveBeenCalled();
  expect(revokeObjectURL).not.toHaveBeenCalled();
  expect(onSaveWorkflow).not.toHaveBeenCalled();
  expect(onActOnTicket).not.toHaveBeenCalled();
  expect(networkRequest).not.toHaveBeenCalled();
});
