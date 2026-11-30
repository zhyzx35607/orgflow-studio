import { parseExpression } from './astEvaluator';
import type { WorkflowDefinition, WorkflowNode } from '../types/domain';

export function outgoing(node: WorkflowNode): string[] {
  return node.kind === 'end' ? [] : node.kind === 'condition_gateway'
    ? [node.defaultNextNodeId ?? '', ...(node.branches ?? []).map((b) => b.targetNodeId)]
    : [node.nextNodeId ?? ''];
}

export function verifyWorkflow({ nodes }: WorkflowDefinition): string[] {
  const errors: string[] = [];
  const byId = new Map(nodes.map((n) => [n.id, n]));
  const starts = nodes.filter((n) => n.kind === 'start');
  if (!nodes.length || nodes.length > 500) errors.push('Expected 1–500 nodes');
  if (byId.size !== nodes.length || nodes.some((n) => !n.id)) errors.push('Duplicate or empty node ID');
  if (starts.length !== 1) errors.push('Exactly one start node is required');
  const check = (id: string, expression: string) => {
    try { parseExpression(expression); } catch (error) { errors.push(`${id}: ${String(error)}`); }
  };
  for (const n of nodes) {
    const approval = n.kind === 'serial_approval' || n.kind === 'parallel_countersign';
    if (!approval && !['start', 'end', 'condition_gateway'].includes(n.kind)) errors.push(`${n.id}: unknown node kind`);
    if (approval && (!n.assigneeIds?.length || n.assigneeIds.some((id) => !id) ||
      new Set(n.assigneeIds).size !== n.assigneeIds.length)) errors.push(`${n.id}: approval requires distinct assignees`);
    if (n.kind === 'parallel_countersign') {
      const ratio = n.passRatio ?? 1;
      if (!(ratio > 0 && ratio <= 1)) errors.push(`${n.id}: passRatio must be in (0, 1]`);
      if (!['unanimous', 'ratio'].includes(n.countersignPolicy ?? 'unanimous')) errors.push(`${n.id}: unknown countersign policy`);
    }
    if (n.kind === 'end' && (n.nextNodeId || n.defaultNextNodeId || n.branches?.length)) errors.push(`${n.id}: end has outgoing transitions`);
    if (n.autoSkipExpr !== undefined) {
      if (!approval) errors.push(`${n.id}: auto skip requires an approval node`);
      check(n.id, n.autoSkipExpr);
    }
    for (const b of n.branches ?? []) {
      if (!Number.isInteger(b.priority ?? 99)) errors.push(`${n.id}: priority must be an integer`);
      check(n.id, b.expression);
    }
    for (const dest of outgoing(n)) if (!dest || !byId.has(dest)) errors.push(`${n.id}: missing or unknown outgoing target ${dest}`);
  }
  if (errors.length) return errors;
  const seen = new Set<string>(), path: string[] = [];
  function visit(id: string) {
    if (path.includes(id)) {
      errors.push('Cycle: ' + [...path.slice(path.indexOf(id)), id].join(' -> '));
    } else if (!seen.has(id)) {
      seen.add(id);
      path.push(id);
      for (const next of outgoing(byId.get(id)!)) visit(next);
      path.pop();
    }
  }
  visit(starts[0].id);
  if (!nodes.some((n) => seen.has(n.id) && n.kind === 'end')) errors.push('No reachable end');
  for (const n of nodes) if (!seen.has(n.id)) errors.push(`Unreachable node: ${n.id}`);
  return errors;
}

export function returnTargets(nodes: WorkflowNode[], id: string): Set<string> {
  const seen = new Set<string>(), pending = [id];
  while (pending.length) {
    const target = pending.pop()!;
    for (const node of nodes) if (!seen.has(node.id) && outgoing(node).includes(target)) {
      seen.add(node.id);
      pending.push(node.id);
    }
  }
  return new Set(nodes.filter((n) => seen.has(n.id) && n.id !== id &&
    ['start', 'serial_approval', 'parallel_countersign'].includes(n.kind)).map((n) => n.id));
}

export function layoutWorkflow(nodes: WorkflowNode[]) {
  const depth = new Map<string, number>();
  const incoming = new Map(nodes.map((n) => [n.id, 0]));
  const byId = new Map(nodes.map((n) => [n.id, n]));
  for (const node of nodes) for (const target of outgoing(node)) if (incoming.has(target)) {
    incoming.set(target, incoming.get(target)! + 1);
  }
  const queue = nodes.filter((n) => !incoming.get(n.id));
  for (let i = 0; i < queue.length; i++) {
    const n = queue[i];
    for (const target of outgoing(n)) {
      if (!incoming.has(target)) continue;
      depth.set(target, Math.max(depth.get(target) ?? 0, (depth.get(n.id) ?? 0) + 1));
      incoming.set(target, incoming.get(target)! - 1);
      if (!incoming.get(target)) queue.push(byId.get(target)!);
    }
  }
  const rows = new Map<number, number>();
  return new Map(nodes.map((n) => {
    const col = depth.get(n.id) ?? 0, row = rows.get(col) ?? 0;
    rows.set(col, row + 1);
    return [n.id, { x: 25 + 185 * col, y: 25 + 80 * row }];
  }));
}
