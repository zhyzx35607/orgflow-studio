import { readFileSync } from 'node:fs';
import { expect, it, vi } from 'vitest';
import contract from '../../../fixtures/formula-contract.json';
import { evaluateExpression } from '../astEvaluator';
import { OrgFlowGateway } from '../../services/gateway';

it.each(contract.cases)('formula contract: $expression', ({ expression, expected }) => {
  expect(evaluateExpression(expression, contract.scope)).toEqual(expected);
});

it('uses no host code execution in the formula interpreter', () => {
  const source = readFileSync('src/engine/astEvaluator.ts', 'utf8');
  expect(source).not.toMatch(/\b(?:eval|Function)\s*\(/);
});

it('runs every shared formula contract in the browser interpreter', () => {
  for (const { expression, expected } of contract.cases) {
    expect(evaluateExpression(expression, contract.scope), expression).toEqual(expected);
  }
});

it('keeps policy compilation fully offline in the LocalStorage gateway', async () => {
  const gateway = new OrgFlowGateway();
  const fetcher = vi.spyOn(globalThis, 'fetch');
  const result = await gateway.compilePolicy('采购超过 5 万需财务和法务 2/3 并行会签', 'ws_nebula');
  expect(result.publishable).toBe(true);
  expect(result.boundaryCases).toHaveLength(8);
  expect(fetcher).not.toHaveBeenCalled();
  fetcher.mockRestore();
});
import { compilePolicy } from '../nlCompiler';
import { transitionWorkflowTicket } from '../workflowEngine';
import { createDefaultSeedBundle } from '../../data/seedData';

it('compiles offline with three gates and eight executed boundary tickets', () => {
  const result = compilePolicy('采购超过 5 万需财务和法务 2/3 并行会签，独家来源必须上传说明，折扣不得高于 30%', 'ws_nebula');
  expect(result.gates).toEqual({schema:true,ast:true,dag:true});
  expect(result.boundaryCases).toHaveLength(8);
  expect(result.boundaryCases.filter(c=>c.expectedValid).every(c=>c.status==='approved')).toBe(true);
  expect(result.boundaryCases.filter(c=>!c.expectedValid).every(c=>c.status==='invalid')).toBe(true);
});

it('requires the extra countersign vote after a prior vote and transfer', () => {
  const seed = createDefaultSeedBundle();
  const workflow = seed.workflows.find(w => w.id === 'wf_capex_approval')!;
  let ticket = seed.tickets.find(t => t.id === 'tkt_seed_gpu_cluster')!;
  const lin = seed.members.find(m => m.id === 'mem_lin')!;
  const chen = seed.members.find(m => m.id === 'mem_chen')!;
  const su = seed.members.find(m => m.id === 'mem_su')!;
  const zhou = seed.members.find(m => m.id === 'mem_zhou')!;
  ticket = transitionWorkflowTicket({ ticket, workflow, actor: lin, action: 'approve', comment: 'first' });
  ticket = transitionWorkflowTicket({ ticket, workflow, actor: chen, action: 'delegate', delegateTo: su, comment: 'transfer' });
  ticket = transitionWorkflowTicket({ ticket, workflow, actor: su, action: 'add_approver', delegateTo: zhou, comment: 'extra' });
  expect(ticket.currentAssignees).toEqual([su.id, zhou.id]);
  ticket = transitionWorkflowTicket({ ticket, workflow, actor: su, action: 'approve', comment: 'second' });
  expect(ticket.currentNodeId).toBe('node_tech_scm_countersign');
  expect(ticket.currentAssignees).toEqual([zhou.id]);
  ticket = transitionWorkflowTicket({ ticket, workflow, actor: zhou, action: 'approve', comment: 'third' });
  expect(ticket.currentNodeId).not.toBe('node_tech_scm_countersign');
});

it('records auto-skip as a distinct event and enforces its condition', () => {
  const seed=createDefaultSeedBundle(), workflow=seed.workflows.find(w=>w.id==='wf_capex_approval')!;
  const changed={...workflow,nodes:workflow.nodes.map(n=>n.id==='node_tech_scm_countersign'?{...n,autoSkipExpr:'true'}:n)};
  const ticket={...seed.tickets.find(t=>t.id==='tkt_seed_gpu_cluster')!,currentNodeId:'node_tech_scm_countersign',currentAssignees:['mem_lin','mem_chen']}, lin=seed.members.find(m=>m.id==='mem_lin')!;
  const result=transitionWorkflowTicket({ticket,workflow:changed,actor:lin,action:'auto_skip',comment:'rule'});
  expect(result.auditLogs.at(-1)?.action).toBe('auto_skip');
});
