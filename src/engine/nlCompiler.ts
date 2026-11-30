import { compileForm, evaluateFormSchema } from './formEngine';
import { verifyWorkflow } from './workflowVerifier';
import type { FormSchema, WorkflowDefinition } from '../types/domain';

export function compilePolicy(text: string, workspaceId: string) {
  if (!text.trim() || text.length > 20000) throw new Error('制度文本必须在 1 到 20000 字符之间');
  const amount = Number(text.match(/(?:超过|高于|大于)\s*(\d+(?:\.\d+)?)\s*(万|千)?/)?.[1] ?? 5) *
    ({万:10000,千:1000,undefined:10000} as Record<string,number>)[text.match(/(?:超过|高于|大于)\s*\d+(?:\.\d+)?\s*(万|千)?/)?.[1] ?? 'undefined'];
  const threshold = Number.isFinite(amount) ? amount : 50000;
  const ratioMatch=text.match(/(\d+)\s*\/\s*(\d+)/);
  const ratio=ratioMatch ? Number(ratioMatch[1])/Number(ratioMatch[2]) : 2/3;
  if (!(ratio>0 && ratio<=1)) throw new Error('会签比例必须在 (0, 1]');
  const fields: FormSchema['fields']=[{key:'amount',label:'采购金额',type:'currency',required:true,min:0,max:threshold}];
  if(/独家|唯一来源/.test(text)) fields.push({key:'exclusiveSource',label:'是否独家来源',type:'select',required:true,options:[{label:'是',value:'yes'},{label:'否',value:'no'}]},{key:'sourceReason',label:'独家来源说明',type:'text',required:true,visibleWhen:"exclusiveSource == 'yes'"});
  const discount=text.match(/折扣(?:不得)?(?:高于|超过|大于|不超过)?\s*(\d+(?:\.\d+)?)\s*%/);
  if(discount) fields.push({key:'discount',label:'折扣',type:'number',required:true,min:0,max:Number(discount[1])});
  const schema: FormSchema={id:'schema_policy_draft',workspaceId,code:'POLICY-DRAFT',title:'制度申请',description:'离线规则编译草案',version:1,updatedAt:new Date(0).toISOString(),fields,crossFieldRules:[]};
  const workflow: WorkflowDefinition={id:'wf_policy_draft',workspaceId,formSchemaId:schema.id,name:'制度会签',description:'',version:1,nodes:[
    {id:'start',name:'申请人提交',kind:'start',nextNodeId:'amount_gate'},
    {id:'amount_gate',name:'金额判断',kind:'condition_gateway',branches:[{id:'threshold',label:'超门槛',expression:`amount > ${threshold}`,targetNodeId:'countersign',priority:1}],defaultNextNodeId:'end'},
    {id:'countersign',name:'财务与法务会签',kind:'parallel_countersign',assigneeIds:['mem_finance','mem_legal'],countersignPolicy:'ratio',passRatio:ratio,nextNodeId:'end'},
    {id:'end',name:'归档',kind:'end'},
  ]};
  const ordered=compileForm(schema);const errors=verifyWorkflow(workflow);if(errors.length)throw new Error(errors.join('; '));
  const base:any={amount:threshold,exclusiveSource:'no',sourceReason:'',discount:30};
  const changes=[{}, {amount:0},{amount:threshold},{amount:threshold+1},{amount:-1},{amount:'invalid'},{discount:30},{discount:31,exclusiveSource:'yes',sourceReason:''}];
  const boundaryCases=changes.map(change=>{const values={...base,...change};const snapshot=evaluateFormSchema(schema,values);return{values,evaluated:snapshot.evaluatedValues,errors:snapshot.errors}});
  return {schema,workflow,formulaOrder:ordered.ordered.map(f=>f.key),boundaryCases,publishable:true};
}
