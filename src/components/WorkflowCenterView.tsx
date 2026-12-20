import React, { useState } from 'react';
import { SimulationReplay } from './SimulationReplay';
import { WorkflowDesigner } from './WorkflowDesigner';
import {
  Check,
  Clock,
  CornerUpLeft,
  Copy,
  Download,
  GitBranch,
  RotateCcw,
  Share2,
  ShieldCheck,
  XCircle,
} from 'lucide-react';
import {
  WorkflowDefinition,
  WorkflowTicket,
  WorkspaceMember,
} from '../types/domain';
import { resolveReachableNode } from '../engine/workflowEngine';
import { cloneWorkflowAsDraft } from '../utils/workflowCopy';
import { exportWorkflowHandoffMarkdown, workflowHandoffFilename } from '../utils/workflowHandoff';

interface WorkflowCenterViewProps {
  workflows: WorkflowDefinition[];
  tickets: WorkflowTicket[];
  members: WorkspaceMember[];
  currentActor: WorkspaceMember;
  canApproveTickets: boolean;
  onActOnTicket: (params: {
    ticketId: string;
    action: 'approve' | 'reject' | 'return_to_node' | 'delegate' | 'resubmit' | 'withdraw' | 'add_approver' | 'cc';
    comment: string;
    targetNodeId?: string;
    delegateToId?: string;
  }) => Promise<void>;
  onSaveWorkflow: (wf: WorkflowDefinition) => Promise<void>;
}

const STATUS_LABELS: Record<WorkflowTicket['status'], string> = {
  draft: '草稿',
  in_review: '审批流转中',
  returned: '已退回待修改',
  approved: '已批准归档',
  rejected: '已驳回终止',
  withdrawn: '已撤销',
};

function getTicketStageLabel(
  ticket: WorkflowTicket,
  workflow: WorkflowDefinition | undefined,
): string {
  if (ticket.status === 'draft') return '草稿，尚未进入流程';
  if (ticket.status === 'approved') return '流程已结束并归档';
  if (ticket.status === 'rejected') return '流程已驳回终止';
  if (ticket.status === 'withdrawn') return '流程已撤销';
  const node = workflow?.nodes.find((candidate) => candidate.id === ticket.currentNodeId);
  if (ticket.status === 'returned') return '待申请人修改';
  return node?.name ?? `未找到当前节点（${ticket.currentNodeId}）`;
}

function getTicketNextStep(
  ticket: WorkflowTicket,
  workflow: WorkflowDefinition | undefined,
): string {
  if (ticket.status === 'draft') return '提交后按表单条件进入审批流程';
  if (ticket.status === 'returned') {
    return '申请人修改并重新提交后，按修改后的表单条件继续流转';
  }
  if (ticket.status === 'approved') return '无后续步骤，流程已归档';
  if (ticket.status === 'rejected') return '无后续步骤，流程已终止';
  if (ticket.status === 'withdrawn') return '无后续步骤，工单已撤销';

  const node = workflow?.nodes.find((candidate) => candidate.id === ticket.currentNodeId);
  if (!workflow || !node || !['serial_approval', 'parallel_countersign'].includes(node.kind)) {
    return '当前节点信息不足，暂无法确认下一步';
  }
  if (!node.nextNodeId) return '当前节点通过后，流程结束并归档';
  try {
    const nextNode = resolveReachableNode(workflow, node.nextNodeId, ticket.values);
    return nextNode.kind === 'end'
      ? '当前节点通过后，流程结束并归档'
      : `当前节点通过后，进入「${nextNode.name}」`;
  } catch {
    return '当前节点通过后的流转暂无法确认';
  }
}

function getTicketAssigneesLabel(
  ticket: WorkflowTicket,
  members: WorkspaceMember[],
): string {
  if (ticket.status === 'draft') return '尚未进入待办';
  if (ticket.status === 'approved') return '无（流程已办结）';
  if (ticket.status === 'rejected') return '无（流程已驳回终止）';
  if (ticket.status === 'withdrawn') return '无（流程已撤销）';
  if (ticket.currentAssignees.length > 0) {
    return ticket.currentAssignees
      .map((id) => members.find((member) => member.id === id)?.name ?? `成员编号 ${id}`)
      .join('、');
  }
  if (ticket.status === 'in_review') return '未分配待办负责人（当前节点）';
  return '未分配待办负责人（待申请人修改后重提）';
}

export const WorkflowCenterView: React.FC<WorkflowCenterViewProps> = ({
  workflows,
  tickets,
  members,
  currentActor,
  canApproveTickets,
  onActOnTicket,
  onSaveWorkflow,
}) => {
  const [selectedTicketId, setSelectedTicketId] = useState<string>(tickets[0]?.id ?? '');
  const [comment, setComment] = useState<string>('');
  const [returnNodeId, setReturnNodeId] = useState<string>('');
  const [delegateMemberId, setDelegateMemberId] = useState<string>('');
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [focusActionTicketId, setFocusActionTicketId] = useState<string | null>(null);
  const approvalActionBoxRef = React.useRef<HTMLDivElement>(null);

  React.useEffect(() => {
    if (!tickets.some((t) => t.id === selectedTicketId)) {
      setSelectedTicketId(tickets[0]?.id ?? '');
    }
  }, [tickets, selectedTicketId]);

  const activeTicket = tickets.find((t) => t.id === selectedTicketId);

  React.useEffect(() => {
    if (focusActionTicketId !== selectedTicketId || activeTicket?.status !== 'in_review') return;
    const actionBox = approvalActionBoxRef.current;
    if (!actionBox) return;
    actionBox.scrollIntoView?.({ behavior: 'smooth', block: 'start' });
    actionBox.querySelector<HTMLTextAreaElement>('textarea')?.focus();
    setFocusActionTicketId(null);
  }, [activeTicket?.status, focusActionTicketId, selectedTicketId]);

  const [designWorkflow, setDesignWorkflow] = useState<WorkflowDefinition | null>(null);
  const [designingWorkflowCopy, setDesigningWorkflowCopy] = useState(false);
  const activeWorkflow = workflows.find((w) => w.id === activeTicket?.workflowId) ?? workflows[0];
  const ticketWorkflow = activeTicket
    ? activeTicket.workflowSnapshot ?? workflows.find((w) => w.id === activeTicket.workflowId)
    : undefined;
  const displayWorkflow = ticketWorkflow ?? activeWorkflow;
  const currentNode = ticketWorkflow?.nodes.find((n) => n.id === activeTicket?.currentNodeId);

  const memberName = (id: string) => members.find((m) => m.id === id)?.name ?? `成员编号 ${id}`;

  const isCurrentAssignee = Boolean(
    activeTicket && activeTicket.currentAssignees.includes(currentActor.id),
  );
  const isActionableNode = Boolean(
    currentNode && ['serial_approval', 'parallel_countersign'].includes(currentNode.kind),
  );
  const canActOnTicket = Boolean(
    activeTicket?.status === 'in_review' &&
      activeTicket.workspaceId === currentActor.workspaceId &&
      isActionableNode &&
      isCurrentAssignee &&
      canApproveTickets,
  );
  const canResubmit = Boolean(
    activeTicket?.status === 'returned' &&
      activeTicket.workspaceId === currentActor.workspaceId &&
      activeTicket.applicantId === currentActor.id,
  );

  const actionNotice = activeTicket?.status === 'in_review'
    ? !currentNode
      ? '当前节点信息缺失，无法显示处理入口。'
      : !isActionableNode
        ? '当前节点不是人工审批节点，无法显示处理入口。'
        : activeTicket.currentAssignees.length === 0
          ? '当前节点未分配待办负责人，暂不可处理。'
          : activeTicket.workspaceId !== currentActor.workspaceId
            ? '当前身份不属于工单所在空间，无权处理。'
            : !isCurrentAssignee
            ? '当前操作者不是此工单的待办负责人，无权处理；请切换到实际负责人身份。'
            : !canApproveTickets
              ? '当前身份缺少审批权限，需具备 ticket:approve 权限或组织管理员角色。'
              : null
    : activeTicket?.status === 'returned' && !canResubmit
      ? '此工单仅限申请人本人在所属空间重新提交修改内容。'
      : null;

  const triggerAction = async (
    action: 'approve' | 'reject' | 'return_to_node' | 'delegate' | 'resubmit',
  ) => {
    if (!activeTicket) return;
    setErrorMsg(null);
    try {
      await onActOnTicket({
        ticketId: activeTicket.id,
        action,
        comment: comment.trim() || `执行 ${action} 操作`,
        targetNodeId: action === 'return_to_node' ? returnNodeId || undefined : undefined,
        delegateToId: action === 'delegate' ? delegateMemberId || undefined : undefined,
      });
      setComment('');
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    }
  };

  const toggleCountersignPolicy = async () => {
    if (!activeWorkflow) return;
    const updated: WorkflowDefinition = {
      ...activeWorkflow,
      nodes: activeWorkflow.nodes.map((node) => {
        if (node.kind !== 'parallel_countersign') return node;
        const nextPolicy = node.countersignPolicy === 'unanimous' ? 'ratio' : 'unanimous';
        return {
          ...node,
          countersignPolicy: nextPolicy,
          passRatio: nextPolicy === 'ratio' ? 0.5 : 1,
        };
      }),
    };
    await onSaveWorkflow(updated);
  };

  const downloadWorkflowHandoff = () => {
    if (!displayWorkflow) return;
    const markdown = exportWorkflowHandoffMarkdown(displayWorkflow, members);
    const blob = new Blob([markdown], { type: 'text/markdown;charset=utf-8' });
    const downloadUrl = URL.createObjectURL(blob);
    const downloadLink = document.createElement('a');
    downloadLink.href = downloadUrl;
    downloadLink.download = workflowHandoffFilename(displayWorkflow);
    try {
      document.body.appendChild(downloadLink);
      downloadLink.click();
    } finally {
      downloadLink.remove();
      window.setTimeout(() => URL.revokeObjectURL(downloadUrl), 0);
    }
  };

  return (
    <div className="workflow-layout">
      <SimulationReplay />
      <button className="btn btn-outline" onClick={() => { setDesignWorkflow(structuredClone(activeWorkflow ?? workflows[0] ?? null)); setDesigningWorkflowCopy(false); }}>打开 DAG 流程设计器</button>
      {designWorkflow && <><WorkflowDesigner key={designWorkflow.id} workflow={designWorkflow} onChange={setDesignWorkflow}/><button className="btn btn-primary" onClick={async()=>{await onSaveWorkflow(designWorkflow);setDesignWorkflow(null);setDesigningWorkflowCopy(false)}}>{designingWorkflowCopy ? '保存为新流程' : '保存已验证流程'}</button></>}
      {/* Workflow DAG Topology Bar */}
      {displayWorkflow && (
        <section className="panel dag-panel">
          <div className="panel-header">
            <div>
              <h3>
                <GitBranch size={16} /> 流程编排拓扑 · {displayWorkflow.name} (v
                {displayWorkflow.version})
              </h3>
              <span className="muted">{displayWorkflow.description}</span>
            </div>
            <button
              type="button"
              className="btn btn-outline"
              onClick={downloadWorkflowHandoff}
            >
              <Download size={14} /> 导出交接文档
            </button>
            <button
              type="button"
              className="btn btn-outline"
              onClick={() => {
                setDesignWorkflow(cloneWorkflowAsDraft(displayWorkflow));
                setDesigningWorkflowCopy(true);
              }}
            >
              <Copy size={14} /> 复制为新流程
            </button>
            {activeWorkflow?.nodes.some((n) => n.kind === 'parallel_countersign') && (
              <button
                type="button"
                className="btn btn-outline"
                onClick={toggleCountersignPolicy}
              >
                切换会签策略（全票 / 50%比例通过）
              </button>
            )}
          </div>

          <p className="muted">普通 Markdown 可查看步骤，支持 Mermaid 的阅读器可查看流程图；文档只包含现有信息。</p>

          <div className="dag-nodes-track">
            {displayWorkflow.nodes.map((node, i) => {
              const isCurrent =
                (activeTicket?.status === 'in_review' || activeTicket?.status === 'returned') &&
                activeTicket.currentNodeId === node.id;
              return (
                <React.Fragment key={node.id}>
                  <div className={`dag-node-card ${node.kind} ${isCurrent ? 'current' : ''}`}>
                    <div className="dag-node-kind">{node.kind}</div>
                    <strong>{node.name}</strong>
                    {node.assigneeIds && node.assigneeIds.length > 0 && (
                      <div className="dag-meta">
                        处理人: {node.assigneeIds.map(memberName).join('、')}
                      </div>
                    )}
                    {node.kind === 'parallel_countersign' && (
                      <div className="dag-meta highlight">
                        策略:{' '}
                        {node.countersignPolicy === 'unanimous'
                          ? '全票通过 (100%)'
                          : `按比例通过 (${Math.round((node.passRatio ?? 1) * 100)}%)`}
                      </div>
                    )}
                    {node.kind === 'condition_gateway' &&
                      (node.branches ?? []).map((b) => (
                        <div key={b.id} className="dag-meta branch">
                          若 <code>{b.expression}</code> → {b.targetNodeId}
                        </div>
                      ))}
                    {node.slaHours && <div className="dag-meta">SLA 限时: {node.slaHours}h</div>}
                  </div>
                  {i < displayWorkflow.nodes.length - 1 && <div className="dag-arrow">→</div>}
                </React.Fragment>
              );
            })}
          </div>
        </section>
      )}

      <div className="studio-split">
        {/* Ticket Queue */}
        <section className="panel">
          <div className="panel-header">
            <h3>协同审批工单队列 ({tickets.length})</h3>
            <span className="muted">当前操作身份：{currentActor.name}</span>
          </div>
          <div className="ticket-list">
            {tickets.map((t) => {
              const ticketWorkflow =
                t.workflowSnapshot ?? workflows.find((workflow) => workflow.id === t.workflowId);
              const mine = t.status === 'returned'
                ? t.applicantId === currentActor.id && t.workspaceId === currentActor.workspaceId
                : t.status === 'in_review' &&
                  t.workspaceId === currentActor.workspaceId &&
                  t.currentAssignees.includes(currentActor.id);
              const currentNode = ticketWorkflow?.nodes.find((node) => node.id === t.currentNodeId);
              const canProcess = Boolean(
                t.status === 'in_review' &&
                  t.workspaceId === currentActor.workspaceId &&
                  t.currentAssignees.includes(currentActor.id) &&
                  ['serial_approval', 'parallel_countersign'].includes(currentNode?.kind ?? '') &&
                  canApproveTickets,
              );
              return (
                <div
                  key={t.id}
                  className={`ticket-card ${t.id === selectedTicketId ? 'selected' : ''}`}
                  onClick={() => setSelectedTicketId(t.id)}
                >
                  <div className="ticket-card-top">
                    <strong>{t.title}</strong>
                    <span className={`status-pill ${t.status}`}>{STATUS_LABELS[t.status]}</span>
                  </div>
                  <div className="ticket-card-meta">
                    <span>申请人: {t.applicantName}</span>
                    <span>当前阶段: {getTicketStageLabel(t, ticketWorkflow)}</span>
                    <span>待办负责人: {getTicketAssigneesLabel(t, members)}</span>
                    {mine && <span className="todo-badge">待我处理</span>}
                    {t.isOverdue && (
                      <span className="overdue-badge">
                        <Clock size={12} /> SLA 超时预警
                      </span>
                    )}
                    {canProcess && (
                      <button
                        type="button"
                        className="btn btn-outline workflow-process-link"
                        aria-label={`处理待办：${t.title}`}
                        aria-controls="workflow-approval-actions"
                        onClick={(event) => {
                          event.stopPropagation();
                          setSelectedTicketId(t.id);
                          setFocusActionTicketId(t.id);
                        }}
                      >
                        <ShieldCheck size={13} /> 处理待办
                      </button>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        </section>

        {/* Ticket Detail, Countersign Action & Immutable Audit Trail */}
        <section className="panel">
          {activeTicket ? (
            <>
              <div className="panel-header">
                <div>
                  <h3>{activeTicket.title}</h3>
                  <span className="muted">
                    工单号: <code>{activeTicket.id}</code> · 当前
                    {activeTicket.status === 'in_review' ? '停靠' : '阶段'}:{' '}
                    <strong>{getTicketStageLabel(activeTicket, ticketWorkflow)}</strong>
                  </span>
                </div>
                <span className={`status-pill ${activeTicket.status}`}>
                  {STATUS_LABELS[activeTicket.status]}
                </span>
              </div>

              <div className="kv-summary">
                <div>
                  <span>当前待办责任人：</span>
                  <strong>{getTicketAssigneesLabel(activeTicket, members)}</strong>
                </div>
                <div className="workflow-next-step">
                  <span>下一步：</span>
                  <strong>{getTicketNextStep(activeTicket, ticketWorkflow)}</strong>
                </div>
                {activeTicket.slaDeadlineAt && (
                  <div>
                    <span>SLA 截止时间：</span>
                    <strong>
                      {new Date(activeTicket.slaDeadlineAt).toLocaleString()}{' '}
                      {activeTicket.isOverdue ? '（已超时）' : ''}
                    </strong>
                  </div>
                )}
              </div>

              <details className="payload-Collapse" open>
                <summary>表单物化数据快照 (Form Payload)</summary>
                <pre className="snapshot-json">
                  {JSON.stringify(activeTicket.values, null, 2)}
                </pre>
              </details>

              {errorMsg && <div className="field-error">{errorMsg}</div>}

              {activeTicket.status === 'in_review' && (
                <div
                  id="workflow-approval-actions"
                  ref={approvalActionBoxRef}
                  className="approval-action-box"
                >
                  <h4>
                    <ShieldCheck size={15} /> 审批/会签操作台（当前身份：{currentActor.name}）
                  </h4>
                  {!canActOnTicket && (
                    <div className="workflow-action-notice" role="status">
                      <strong>提示：当前节点待处理人为 {getTicketAssigneesLabel(activeTicket, members)}。</strong>
                      <span>{actionNotice ?? '当前身份暂不可处理此工单。'}</span>
                    </div>
                  )}
                  <textarea
                    rows={2}
                    placeholder="填写审批/会签意见或退回原因..."
                    value={comment}
                    onChange={(e) => setComment(e.target.value)}
                  />
                  <div className="action-row">
                    <button
                      type="button"
                      className="btn btn-primary"
                      disabled={!canActOnTicket}
                      onClick={() => triggerAction('approve')}
                    >
                      <Check size={14} /> 同意通过
                    </button>
                    <button
                      type="button"
                      className="btn btn-danger"
                      disabled={!canActOnTicket}
                      onClick={() => triggerAction('reject')}
                    >
                      <XCircle size={14} /> 驳回终止
                    </button>

                    <div className="inline-control">
                      <select
                        value={returnNodeId}
                        onChange={(e) => setReturnNodeId(e.target.value)}
                        disabled={!canActOnTicket}
                      >
                        <option value="">退回至发起人</option>
                        {(currentNode?.allowReturnToNodeIds ?? []).map((nid) => {
                          const targetN = ticketWorkflow?.nodes.find((n) => n.id === nid);
                          return (
                            <option key={nid} value={nid}>
                              退回至: {targetN?.name ?? nid}
                            </option>
                          );
                        })}
                      </select>
                      <button
                        type="button"
                        className="btn btn-outline"
                        disabled={!canActOnTicket}
                        onClick={() => triggerAction('return_to_node')}
                      >
                        <CornerUpLeft size={14} /> 退回节点
                      </button>
                    </div>

                    <div className="inline-control">
                      <select
                        value={delegateMemberId}
                        onChange={(e) => setDelegateMemberId(e.target.value)}
                        disabled={!canActOnTicket}
                      >
                        <option value="">-- 选择转交人 --</option>
                        {members
                          .filter((m) => m.id !== currentActor.id)
                          .map((m) => (
                            <option key={m.id} value={m.id}>
                              {m.name} ({m.title})
                            </option>
                          ))}
                      </select>
                      <button
                        type="button"
                        className="btn btn-outline"
                        disabled={!canActOnTicket || !delegateMemberId}
                        onClick={() => triggerAction('delegate')}
                      >
                        <Share2 size={14} /> 转交
                      </button>
                    </div>
                  </div>
                </div>
              )}

              {activeTicket.status === 'returned' && canResubmit && (
                <div className="approval-action-box">
                  <textarea
                    rows={2}
                    placeholder="填写补充修订说明后重新提交..."
                    value={comment}
                    onChange={(e) => setComment(e.target.value)}
                  />
                  <button
                    type="button"
                    className="btn btn-accent"
                    onClick={() => triggerAction('resubmit')}
                  >
                    <RotateCcw size={14} /> 重新提交审批
                  </button>
                </div>
              )}

              {actionNotice && activeTicket.status === 'returned' && (
                <div className="workflow-action-notice" role="status">
                  {actionNotice}
                </div>
              )}

              <div className="audit-timeline">
                <h4>全链路不可篡改审计轨迹 ({activeTicket.auditLogs.length})</h4>
                {activeTicket.auditLogs.map((log) => (
                  <div key={log.id} className="audit-item">
                    <div className="audit-dot" />
                    <div className="audit-content">
                      <div>
                        <strong>{log.actorName}</strong> 在节点「{log.nodeName}」执行{' '}
                        <code>{log.action}</code>
                        <span className="audit-time">
                          {new Date(log.createdAt).toLocaleString()}
                        </span>
                      </div>
                      <p>{log.comment}</p>
                    </div>
                  </div>
                ))}
              </div>
            </>
          ) : (
            <p className="muted">当前空间暂无审批工单。</p>
          )}
        </section>
      </div>
    </div>
  );
};
