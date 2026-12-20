import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { WorkflowDefinition, WorkflowTicket, WorkspaceMember } from '../types/domain';
import {
  downloadWorkflowHandoffReport,
  formatWorkflowHandoffReport,
} from './workflowHandoffReport';

const workflow: WorkflowDefinition = {
  id: 'workflow-1',
  workspaceId: 'workspace-1',
  formSchemaId: 'schema-1',
  name: '备用流程名称',
  description: '',
  version: 1,
  nodes: [{ id: 'review', name: '部门审批', kind: 'serial_approval', assigneeIds: ['member-1'] }],
};

const members: WorkspaceMember[] = [
  {
    id: 'member-1',
    workspaceId: 'workspace-1',
    departmentId: 'department-1',
    name: '李明',
    title: '审批人',
    email: 'li@example.test',
    roleIds: [],
  },
];

function makeTicket(changes: Partial<WorkflowTicket> = {}): WorkflowTicket {
  return {
    id: 'ticket-123',
    workspaceId: 'workspace-1',
    formSchemaId: 'schema-1',
    formVersion: 1,
    workflowId: 'workflow-1',
    title: '采购申请',
    applicantId: 'applicant-1',
    applicantName: '申请人',
    status: 'in_review',
    currentNodeId: 'review',
    currentAssignees: ['member-1'],
    nodeVotes: {},
    values: { credential: 'must-not-export' },
    nodeEnteredAt: '2026-12-20T08:00:00.000Z',
    isOverdue: false,
    createdAt: '2026-12-20T08:00:00.000Z',
    updatedAt: '2026-12-20T08:00:00.000Z',
    auditLogs: [
      {
        id: 'audit-2',
        ticketId: 'ticket-123',
        workspaceId: 'workspace-1',
        nodeId: 'review',
        nodeName: '部门审批',
        actorId: 'member-1',
        actorName: '李明',
        action: 'approve',
        comment: '第二条事件',
        targetNodeId: 'next-node',
        createdAt: '2026-12-20T09:00:00.000Z',
      },
      {
        id: 'audit-1',
        ticketId: 'ticket-123',
        workspaceId: 'workspace-1',
        nodeId: 'start',
        nodeName: '发起',
        actorId: 'applicant-1',
        actorName: '申请人',
        action: 'submit',
        comment: '首行意见\n第二行意见',
        createdAt: '2026-12-20T08:30:00.000Z',
      },
    ],
    ...changes,
  };
}

describe('formatWorkflowHandoffReport', () => {
  it('labels recorded step results, reports actual pending assignees, and preserves order and multiline opinions', () => {
    const ticket = makeTicket({
      workflowSnapshot: { ...workflow, name: '工单快照中的流程' },
    });

    const report = formatWorkflowHandoffReport(ticket, workflow, members);

    expect(report).toContain('# 审批运行交接报告');
    expect(report).toContain('- **流程名称：** 工单快照中的流程');
    expect(report).toContain('- **工单/运行标识：** ticket-123');
    expect(report).toContain('- **工单状态：** 审批流转中');
    expect(report).toContain('## 当前待处理\n\n- **节点：** 部门审批\n- **负责人：** 李明');
    expect(report).toContain('## 实际步骤与结果（按记录顺序，共 2 条记录）');
    expect(report).toContain('单人通过仅表示其提交了通过意见，不代表节点全部完成');
    expect(report.indexOf('节点「部门审批」｜步骤状态：已提交通过意见｜操作人：李明'))
      .toBeLessThan(report.indexOf('节点「发起」｜步骤状态：已提交｜操作人：申请人'));
    expect(report).toContain('意见：\n     首行意见\n     第二行意见');
    expect(report).not.toContain('must-not-export');
  });

  it('falls back to a matching workflow name or workflow ID and omits pending details outside review', () => {
    const returned = makeTicket({
      workflowSnapshot: undefined,
      status: 'returned',
      currentNodeId: 'review',
      currentAssignees: ['member-1'],
    });

    const report = formatWorkflowHandoffReport(returned, workflow, members);
    const mismatchedWorkflowReport = formatWorkflowHandoffReport(returned, {
      ...workflow,
      id: 'other-workflow',
      name: '不应使用的流程',
    });

    expect(report).toContain('- **流程名称：** 备用流程名称');
    expect(report).toContain('- **工单状态：** 已退回待修改');
    expect(report).not.toContain('## 当前待处理');
    expect(mismatchedWorkflowReport).toContain('- **流程名称：** workflow-1');
    expect(mismatchedWorkflowReport).not.toContain('不应使用的流程');
  });

  it('shows unassigned only from the actual current assignee list and keeps an empty audit section clear', () => {
    const report = formatWorkflowHandoffReport(makeTicket({
      currentAssignees: [],
      auditLogs: [],
    }));

    expect(report).toContain('- **负责人：** 未分配');
    expect(report).toContain('## 实际步骤与结果（按记录顺序，共 0 条记录）\n\n暂无已记录的步骤操作。');
  });

  it('uses recorded rejection status without listing steps absent from the run record', () => {
    const report = formatWorkflowHandoffReport(makeTicket({
      workflowSnapshot: {
        ...workflow,
        nodes: [...workflow.nodes, { id: 'unvisited', name: '未经过的节点', kind: 'end' }],
      },
      status: 'rejected',
      currentAssignees: [],
      auditLogs: [{
        id: 'audit-reject',
        ticketId: 'ticket-123',
        workspaceId: 'workspace-1',
        nodeId: 'review',
        nodeName: '部门审批',
        actorId: 'member-1',
        actorName: '李明',
        action: 'reject',
        comment: '资料不完整，暂不通过。',
        createdAt: '2026-12-20T09:00:00.000Z',
      }],
    }));

    expect(report).toContain('- **工单状态：** 已驳回终止');
    expect(report).toContain('步骤状态：已驳回');
    expect(report).not.toContain('未经过的节点');
  });
});

describe('downloadWorkflowHandoffReport', () => {
  const originalCreateObjectURL = Object.getOwnPropertyDescriptor(URL, 'createObjectURL');
  const originalRevokeObjectURL = Object.getOwnPropertyDescriptor(URL, 'revokeObjectURL');

  beforeEach(() => {
    vi.useFakeTimers();
    Object.defineProperty(URL, 'createObjectURL', {
      configurable: true,
      value: vi.fn(() => 'blob:workflow-report'),
    });
    Object.defineProperty(URL, 'revokeObjectURL', { configurable: true, value: vi.fn() });
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => undefined);
  });

  afterEach(() => {
    vi.useRealTimers();
    if (originalCreateObjectURL) Object.defineProperty(URL, 'createObjectURL', originalCreateObjectURL);
    else Reflect.deleteProperty(URL, 'createObjectURL');
    if (originalRevokeObjectURL) Object.defineProperty(URL, 'revokeObjectURL', originalRevokeObjectURL);
    else Reflect.deleteProperty(URL, 'revokeObjectURL');
    vi.restoreAllMocks();
  });

  it('downloads UTF-8 Markdown with Chinese content and a safe ticket-based filename', () => {
    const appendChild = vi.spyOn(document.body, 'appendChild');

    downloadWorkflowHandoffReport(makeTicket({ id: 'ticket/123' }), workflow, members);
    vi.runAllTimers();

    const link = appendChild.mock.calls[0][0] as HTMLAnchorElement;
    expect(link.download).toBe('workflow-handoff-ticket-123.md');
    expect(link.href).toBe('blob:workflow-report');
    const blob = vi.mocked(URL.createObjectURL).mock.calls[0][0] as Blob;
    expect(blob.type).toBe('text/markdown;charset=utf-8');
    expect(URL.revokeObjectURL).toHaveBeenCalledWith('blob:workflow-report');
  });
});
