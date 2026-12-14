import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import '@testing-library/jest-dom/vitest';
import { afterEach, expect, it, vi } from 'vitest';
import { WorkflowCenterView } from './WorkflowCenterView';
import type { WorkflowDefinition, WorkflowTicket, WorkspaceMember } from '../types/domain';

afterEach(cleanup);

const applicant: WorkspaceMember = {
  id: 'member-applicant',
  workspaceId: 'workspace-test',
  departmentId: 'department-test',
  name: '申请人',
  title: '员工',
  email: 'applicant@example.test',
  roleIds: [],
};

const configuredApprover: WorkspaceMember = {
  id: 'member-configured',
  workspaceId: 'workspace-test',
  departmentId: 'department-test',
  name: '流程配置审批人',
  title: '部门负责人',
  email: 'configured@example.test',
  roleIds: [],
};

const currentApprover: WorkspaceMember = {
  id: 'member-current',
  workspaceId: 'workspace-test',
  departmentId: 'department-test',
  name: '当前实际审批人',
  title: '代理审批人',
  email: 'current@example.test',
  roleIds: [],
};

const observer: WorkspaceMember = {
  id: 'member-observer',
  workspaceId: 'workspace-test',
  departmentId: 'department-test',
  name: '无权查看人',
  title: '观察员',
  email: 'observer@example.test',
  roleIds: [],
};

const members = [applicant, configuredApprover, currentApprover, observer];

const workflow: WorkflowDefinition = {
  id: 'workflow-test',
  workspaceId: 'workspace-test',
  formSchemaId: 'schema-test',
  name: '采购审批流程',
  description: '采购申请审批',
  version: 1,
  nodes: [
    { id: 'start', name: '申请人发起', kind: 'start', nextNodeId: 'department-review' },
    {
      id: 'department-review',
      name: '部门负责人初审',
      kind: 'serial_approval',
      assigneeIds: [configuredApprover.id],
      nextNodeId: 'end',
    },
    { id: 'end', name: '归档完成', kind: 'end' },
  ],
};

const makeTicket = (overrides: Partial<WorkflowTicket> = {}): WorkflowTicket => ({
  id: 'ticket-test',
  workspaceId: 'workspace-test',
  formSchemaId: 'schema-test',
  formVersion: 1,
  workflowId: workflow.id,
  title: '采购申请测试工单',
  applicantId: applicant.id,
  applicantName: applicant.name,
  status: 'in_review',
  currentNodeId: 'department-review',
  currentAssignees: [currentApprover.id],
  nodeVotes: {},
  values: { purpose: '采购测试设备' },
  nodeEnteredAt: '2026-12-14T09:00:00.000Z',
  isOverdue: false,
  createdAt: '2026-12-14T08:00:00.000Z',
  updatedAt: '2026-12-14T09:00:00.000Z',
  auditLogs: [],
  ...overrides,
});

const renderView = (
  ticket: WorkflowTicket,
  currentActor: WorkspaceMember,
  onActOnTicket: (params: {
    ticketId: string;
    action: 'approve' | 'reject' | 'return_to_node' | 'delegate' | 'resubmit' | 'withdraw' | 'add_approver' | 'cc';
    comment: string;
    targetNodeId?: string;
    delegateToId?: string;
  }) => Promise<void> = vi.fn(async () => {}),
  canApproveTickets = true,
) => {
  render(
    <WorkflowCenterView
      workflows={[workflow]}
      tickets={[ticket]}
      members={members}
      currentActor={currentActor}
      canApproveTickets={canApproveTickets}
      onActOnTicket={onActOnTicket}
      onSaveWorkflow={vi.fn(async () => {})}
    />,
  );
  return onActOnTicket;
};

it('shows the current node and actual todo owner, then routes approval through the callback', async () => {
  const onActOnTicket = vi.fn(async () => {});
  const ticket = makeTicket();
  renderView(ticket, currentApprover, onActOnTicket);

  expect(screen.getByText(/工单号:/).textContent).toContain('当前停靠: 部门负责人初审');
  expect(screen.getByText('当前待办责任人：').parentElement).toHaveTextContent(
    '当前待办责任人：当前实际审批人',
  );
  expect(screen.getByText('当前待办责任人：').parentElement).not.toHaveTextContent(
    configuredApprover.name,
  );
  expect(screen.getByText('下一步：').parentElement).toHaveTextContent(
    '当前节点通过后，流程结束并归档',
  );
  expect(screen.getByText('待我处理')).toBeTruthy();
  expect(screen.getByRole('button', { name: /处理待办/ })).toBeEnabled();
  expect(screen.getByRole('button', { name: '同意通过' })).toBeEnabled();

  fireEvent.click(screen.getByRole('button', { name: /处理待办/ }));
  expect(screen.getByPlaceholderText('填写审批/会签意见或退回原因...')).toHaveFocus();

  fireEvent.change(screen.getByPlaceholderText('填写审批/会签意见或退回原因...'), {
    target: { value: '  同意采购申请  ' },
  });
  fireEvent.click(screen.getByRole('button', { name: '同意通过' }));

  await waitFor(() => expect(onActOnTicket).toHaveBeenCalledTimes(1));
  expect(onActOnTicket).toHaveBeenCalledWith({
    ticketId: ticket.id,
    action: 'approve',
    comment: '同意采购申请',
    targetNodeId: undefined,
    delegateToId: undefined,
  });
  expect(screen.getByText('当前待办责任人：').parentElement).toHaveTextContent(
    '当前待办责任人：当前实际审批人',
  );
  expect(screen.getAllByText('审批流转中')).toHaveLength(2);
});

it('shows the assigned owner and disables handling actions for an unauthorized actor', () => {
  renderView(makeTicket(), observer);

  expect(screen.getByText('当前待办责任人：').parentElement).toHaveTextContent(
    '当前待办责任人：当前实际审批人',
  );
  expect(screen.getByText(/提示：当前节点待处理人为/)).toHaveTextContent(currentApprover.name);
  expect(screen.getAllByText('审批流转中')).toHaveLength(2);
  expect(screen.queryByRole('button', { name: /处理待办/ })).toBeNull();
  expect(screen.getByRole('button', { name: '同意通过' })).toBeDisabled();
  expect(screen.getByRole('button', { name: '驳回终止' })).toBeDisabled();
  expect(screen.getByRole('button', { name: '退回节点' })).toBeDisabled();
});

it('disables handling actions when the current todo owner lacks approval permission', () => {
  renderView(makeTicket(), currentApprover, undefined, false);

  expect(screen.getByRole('button', { name: '同意通过' })).toBeDisabled();
  expect(screen.getByRole('button', { name: '驳回终止' })).toBeDisabled();
  expect(screen.getByRole('button', { name: '退回节点' })).toBeDisabled();
  expect(screen.queryByRole('button', { name: /处理待办/ })).toBeNull();
  expect(screen.getByText(/当前身份缺少审批权限/)).toBeInTheDocument();
});

it('distinguishes an unassigned in-progress ticket from a completed ticket', () => {
  renderView(makeTicket({ currentAssignees: [] }), observer);

  expect(screen.getAllByText('审批流转中')).toHaveLength(2);
  const responsibleSummary = screen.getByText('当前待办责任人：').parentElement;
  expect(responsibleSummary).toHaveTextContent('未分配');
  expect(responsibleSummary).not.toHaveTextContent('已办结');
  expect(screen.queryByRole('button', { name: /处理待办/ })).toBeNull();
  const approveButton = screen.queryByRole('button', { name: '同意通过' });
  if (approveButton) expect(approveButton).toBeDisabled();
});

it('shows the completed state and no approval actions for an approved ticket', () => {
  renderView(makeTicket({ status: 'approved', currentAssignees: [] }), observer);

  expect(screen.getAllByText('已批准归档')).toHaveLength(2);
  expect(screen.getByText('当前待办责任人：').parentElement).toHaveTextContent('已办结');
  expect(screen.queryByRole('button', { name: /处理待办/ })).toBeNull();
  expect(screen.queryByRole('button', { name: '同意通过' })).toBeNull();
  expect(screen.queryByRole('button', { name: '驳回终止' })).toBeNull();
});

it('resolves the next approval node from the ticket snapshot and submitted values', () => {
  const workflowSnapshot: WorkflowDefinition = {
    ...workflow,
    nodes: [
      { id: 'start', name: '申请人发起', kind: 'start', nextNodeId: 'department-review' },
      {
        id: 'department-review',
        name: '部门负责人初审',
        kind: 'serial_approval',
        nextNodeId: 'amount-gateway',
      },
      {
        id: 'amount-gateway',
        name: '金额判断',
        kind: 'condition_gateway',
        branches: [
          {
            id: 'high-amount',
            label: '高额采购',
            expression: 'grandTotal >= 50000',
            targetNodeId: 'finance-review',
            priority: 1,
          },
        ],
        defaultNextNodeId: 'standard-review',
      },
      {
        id: 'finance-review',
        name: '财务复核',
        kind: 'serial_approval',
        nextNodeId: 'end',
      },
      {
        id: 'standard-review',
        name: '常规复核',
        kind: 'serial_approval',
        nextNodeId: 'end',
      },
      { id: 'end', name: '归档完成', kind: 'end' },
    ],
  };

  renderView(
    makeTicket({
      workflowSnapshot,
      values: { grandTotal: 50000 },
    }),
    currentApprover,
  );

  expect(screen.getByText('下一步：').parentElement).toHaveTextContent(
    '当前节点通过后，进入「财务复核」',
  );
});

it('prevents a non-applicant from resubmitting a returned ticket', () => {
  renderView(makeTicket({ status: 'returned', currentAssignees: [] }), observer);

  expect(screen.queryByRole('button', { name: '重新提交审批' })).toBeNull();
  expect(screen.getByText('此工单仅限申请人本人在所属空间重新提交修改内容。')).toBeTruthy();
});
