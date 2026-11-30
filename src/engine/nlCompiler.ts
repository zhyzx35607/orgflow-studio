import { compileForm, evaluateFormSchema } from './formEngine';
import { verifyWorkflow } from './workflowVerifier';
import { createWorkflowTicket, transitionWorkflowTicket } from './workflowEngine';
import type { FormSchema, FormValues, WorkflowDefinition, WorkspaceMember } from '../types/domain';

export function compilePolicy(text: string, workspaceId: string) {
  if (!text.trim() || text.length > 20000) throw new Error('制度文本必须在 1 到 20000 字符之间');
  const amount = text.match(/(?:超过|高于|大于)\s*(\d+(?:\.\d+)?)\s*(万|千)?/);
  const threshold = amount ? Number(amount[1]) * (amount[2] === '万' ? 10000 : amount[2] === '千' ? 1000 : 1) : 50000;
  if (!Number.isFinite(threshold)) throw new Error('金额门槛必须为有效数字');
  const ratioMatch = text.match(/(\d+)\s*\/\s*(\d+)/);
  const ratio = ratioMatch ? Number(ratioMatch[1]) / Number(ratioMatch[2]) : 2/3;
  if (!(ratio > 0 && ratio <= 1)) throw new Error('会签比例必须在 (0, 1]');
  const assignees = [/财务/.test(text) ? 'mem_finance' : '', /法务/.test(text) ? 'mem_legal' : ''].filter(Boolean);
  const fields: FormSchema['fields'] = [{ key:'amount', label:'采购金额', type:'currency', required:true, min:0 }];
  const exclusive = /独家|唯一来源/.test(text);
  if (exclusive) fields.push(
    {key:'exclusiveSource',label:'是否独家来源',type:'select',required:true,options:[{label:'是',value:'yes'},{label:'否',value:'no'}]},
    {key:'sourceReason',label:'独家来源说明',type:'attachment',required:true,visibleWhen:"exclusiveSource == 'yes'"},
  );
  const discountMatch = text.match(/折扣(?:不得)?(?:高于|超过|大于|不超过)?\s*(\d+(?:\.\d+)?)\s*%/);
  const discount = discountMatch ? Number(discountMatch[1]) : undefined;
  if (discount !== undefined) fields.push({key:'discount',label:'折扣',type:'number',required:true,min:0,max:discount});
  const schema: FormSchema = {id:'schema_policy_draft',workspaceId,code:'POLICY-DRAFT',title:'制度申请',description:'离线规则编译草案',version:1,updatedAt:new Date(0).toISOString(),fields,crossFieldRules:[]};
  const workflow: WorkflowDefinition = {id:'wf_policy_draft',workspaceId,formSchemaId:schema.id,name:'制度会签',description:'',version:1,nodes:[
    {id:'start',name:'申请人提交',kind:'start',nextNodeId:'amount_gate'},
    {id:'amount_gate',name:'金额判断',kind:'condition_gateway',branches:[{id:'threshold',label:'超门槛',expression:`amount > ${threshold}`,targetNodeId:'countersign',priority:1}],defaultNextNodeId:'end'},
    {id:'countersign',name:'财务与法务会签',kind:'parallel_countersign',assigneeIds:assignees.length ? assignees : ['mem_finance','mem_legal'],countersignPolicy:'ratio',passRatio:ratio,nextNodeId:'end'},
    {id:'end',name:'归档',kind:'end'},
  ]};
  const ordered = compileForm(schema);
  const errors = verifyWorkflow(workflow);
  if (errors.length) throw new Error(errors.join('; '));
  const base: FormValues = { amount: threshold };
  if (exclusive) Object.assign(base, { exclusiveSource: 'no', sourceReason: '' });
  if (discount !== undefined) base.discount = discount;
  let extra: [FormValues, string | null][] = discount !== undefined
    ? [[{discount: 0}, 'end'], [{discount: discount + 1}, null]]
    : [[{amount: threshold + 2}, 'countersign'], [{amount: null}, null]];
  if (exclusive) extra = [extra[1], [{exclusiveSource:'yes',sourceReason:'sandbox-upload.pdf'}, 'end']];
  const scenarios: [FormValues, string | null][] = [
    [{}, 'end'], [{amount: 0}, 'end'], [{amount: threshold + 1}, 'countersign'],
    [{amount: -1}, null], [{amount: 'invalid'}, null],
    [{amount: Math.max(0, threshold - 0.01)}, 'end'], ...extra,
  ];
  const actor = (id: string): WorkspaceMember => ({
    id, workspaceId, name: id, departmentId: 'sandbox', roleIds: ['role_nb_admin'], title: '', email: '',
  });
  const nowIso = new Date(0).toISOString();
  const boundaryCases = scenarios.map(([change, expectedNode], index) => {
    const values = {...base, ...change};
    const expectedValid = expectedNode !== null;
    if (expectedValid && exclusive && values.exclusiveSource === 'yes') values.sourceReason = [{name:'sandbox-upload.pdf',size:1}];
    const finalSnapshot = evaluateFormSchema(schema, values);
    if (finalSnapshot.valid !== expectedValid) throw new Error(`Boundary case ${index + 1}: unexpected validation result`);
    let initialNode = null;
    let auditActions: string[] = [];
    if (expectedValid) {
      let ticket = createWorkflowTicket({workspaceId, formSchemaId: schema.id, formVersion: 1,
        workflow, title: 'Boundary case', applicant: actor('sandbox_applicant'), values: finalSnapshot.evaluatedValues, nowIso});
      initialNode = ticket.currentNodeId;
      if (initialNode !== expectedNode) throw new Error(`Boundary case ${index + 1}: unexpected routing`);
      while (ticket.status === 'in_review' && ticket.currentAssignees.length) {
        ticket = transitionWorkflowTicket({ticket, workflow, actor: actor(ticket.currentAssignees[0]),
          action: 'approve', comment: 'Compiler sandbox', nowIso});
      }
      if (ticket.status !== 'approved') throw new Error(`Boundary case ${index + 1}: workflow did not complete`);
      auditActions = ticket.auditLogs.map(log => log.action);
    }
    return {values, evaluated: finalSnapshot.evaluatedValues, errors: finalSnapshot.errors, expectedValid,
      initialNode, expectedNode, status: expectedValid ? 'approved' : 'invalid', auditActions};
  });
  return {schema, workflow, formulas: {}, gates: {schema:true, ast:true, dag:true},
    formulaOrder: ordered.ordered.map(f => f.key), subtableOrder: Object.fromEntries([...ordered.plans].map(([key,plan])=>[key,plan.map(field=>field.key)])), boundaryCases, publishable:true};
}
