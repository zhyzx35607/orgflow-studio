import { useMemo, useState } from 'react';
import { WorkflowDefinition, WorkflowNode } from '../types/domain';
import { layoutWorkflow, verifyWorkflow } from '../engine/workflowVerifier';

export function WorkflowDesigner({ workflow, onChange }: {workflow: WorkflowDefinition; onChange: (value: WorkflowDefinition) => void}) {
  const [selected, setSelected] = useState(workflow.nodes[0]?.id ?? '');
  const diagnostics = useMemo(() => verifyWorkflow(workflow), [workflow]);
  const layout = useMemo(() => layoutWorkflow(workflow.nodes), [workflow.nodes]);
  const node = workflow.nodes.find((item) => item.id === selected);
  const patch = (delta: Partial<WorkflowNode>) => onChange({ ...workflow, nodes: workflow.nodes.map((item) => item.id === selected ? {...item, ...delta} : item) });
  const add = (kind: WorkflowNode['kind']) => {
    const id = `${kind}_${Math.random().toString(36).slice(2, 7)}`;
    const next: WorkflowNode = {id, name: kind, kind, ...(kind === 'end' ? {} : {nextNodeId: workflow.nodes.find((item) => item.kind === 'end')?.id ?? ''}), ...(kind.includes('approval') || kind === 'parallel_countersign' ? {assigneeIds: []} : {})};
    onChange({...workflow, nodes:[...workflow.nodes.filter((item) => item.kind !== 'end' || kind !== 'end'), next]}); setSelected(id);
  };
  const connect = (sourceId: string, targetId: string) => {
    onChange({...workflow, nodes: workflow.nodes.map((item) => {
      if (item.id !== sourceId) return item;
      if (item.kind === 'condition_gateway') return {...item, defaultNextNodeId: targetId};
      return {...item, nextNodeId: targetId};
    })});
  };
  const points = workflow.nodes.map((item) => ({item, pos:layout.get(item.id) ?? {x:25,y:25}}));
  return <section className="studio-card" aria-label="Workflow DAG designer">
    <h3>流程 DAG 画布</h3>
    <div className="inline-control">{(['serial_approval','parallel_countersign','condition_gateway','end'] as const).map((kind) => <button className="btn btn-outline" key={kind} onClick={() => add(kind)}>添加 {kind}</button>)}</div>
    {diagnostics.length > 0 && <div role="alert" className="validation-errors">{diagnostics.map((error) => <div key={error}>🔴 {error}</div>)}</div>}
    <svg viewBox={`0 0 ${Math.max(420,...points.map(({pos})=>pos.x+170))} ${Math.max(180,...points.map(({pos})=>pos.y+72))}`} role="img" aria-label="流程节点连接图" style={{width:'100%',minHeight:200}}>
      <defs><marker id="arrow" markerWidth="8" markerHeight="8" refX="7" refY="3" orient="auto"><path d="M0,0 L0,6 L8,3 z" fill="#73839a"/></marker></defs>
      {points.flatMap(({item,pos}) => (item.kind==='condition_gateway' ? [item.defaultNextNodeId,...(item.branches??[]).map((b)=>b.targetNodeId)] : [item.nextNodeId]).filter((id): id is string => Boolean(id)).map((target) => {const dest=layout.get(target);return dest?<path key={`${item.id}-${target}`} d={`M ${pos.x+145} ${pos.y+25} C ${pos.x+180} ${pos.y+25}, ${dest.x-35} ${dest.y+25}, ${dest.x} ${dest.y+25}`} fill="none" stroke="#73839a" markerEnd="url(#arrow)"/>:null}))}
      {points.map(({item,pos})=><g key={item.id} onClick={()=>setSelected(item.id)} style={{cursor:'pointer'}}><rect x={pos.x} y={pos.y} width="145" height="50" rx="9" fill={item.id===selected?'#e8f0ff':'white'} stroke={item.id===selected?'#3976d2':'#ccd5e2'} strokeWidth="2"/><text x={pos.x+10} y={pos.y+21} fontSize="12">{item.name}</text><text x={pos.x+10} y={pos.y+39} fontSize="10" fill="#73839a">{item.kind}</text></g>)}
    </svg>
    {node && <div className="inline-control"><label>名称 <input value={node.name} onChange={(event)=>patch({name:event.target.value})}/></label>{node.kind==='parallel_countersign'&&<label>通过比例 <input type="number" min="0.01" max="1" step="0.01" value={node.passRatio??1} onChange={(event)=>patch({passRatio:Number(event.target.value)})}/></label>}{node.kind==='condition_gateway'&&<label>默认路径目标<select value={node.defaultNextNodeId??''} onChange={(event)=>patch({defaultNextNodeId:event.target.value})}><option value="">选择兜底节点</option>{workflow.nodes.filter((candidate)=>candidate.id!==node.id).map((candidate)=><option key={candidate.id} value={candidate.id}>{candidate.name}</option>)}</select></label>}<label>审批人 ID (逗号分隔)<input value={(node.assigneeIds??[]).join(',')} onChange={(event)=>patch({assigneeIds:event.target.value.split(',').map((s)=>s.trim()).filter(Boolean)})}/></label>{node.kind!=='condition_gateway'&&<label>下一节点 ID<input value={node.nextNodeId??''} onChange={(event)=>patch({nextNodeId:event.target.value||undefined})}/></label>}{node.kind==='condition_gateway'&&<label>连接目标<select value="" onChange={(event)=>connect(node.id,event.target.value)}><option value="">选择默认连接目标</option>{workflow.nodes.filter((candidate)=>candidate.id!==node.id).map((candidate)=><option key={candidate.id} value={candidate.id}>{candidate.name}</option>)}</select></label>}<button className="btn btn-danger" onClick={()=>onChange({...workflow,nodes:workflow.nodes.filter((n)=>n.id!==selected)})}>删除节点</button></div>}
  </section>;
}
