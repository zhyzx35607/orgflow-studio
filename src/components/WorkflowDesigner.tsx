import { useMemo, useState } from 'react';
import { WorkflowConditionBranch, WorkflowDefinition, WorkflowNode } from '../types/domain';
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
    onChange({...workflow, nodes:[...workflow.nodes, next]}); setSelected(id);
  };
  const branches = node?.branches ?? [];
  const patchBranch = (id: string, changes: Partial<WorkflowConditionBranch>) =>
    patch({ branches: branches.map((branch) => branch.id === id ? { ...branch, ...changes } : branch) });
  const targets = workflow.nodes.filter((candidate) => candidate.id !== selected);
  const points = workflow.nodes.map((item) => ({item, pos:layout.get(item.id) ?? {x:25,y:25}}));
  return <section className="studio-card" aria-label="Workflow DAG designer">
    <h3>流程 DAG 画布</h3>
    <div className="inline-control">{(['serial_approval','parallel_countersign','condition_gateway','end'] as const).map((kind) => <button className="btn btn-outline" key={kind} onClick={() => add(kind)}>添加 {kind}</button>)}</div>
    {diagnostics.length > 0 && <div role="alert" className="validation-errors">{diagnostics.map((error) => <div key={error}>🔴 {error}</div>)}</div>}
    <svg viewBox={`0 0 ${Math.max(420,...points.map(({pos})=>pos.x+170))} ${Math.max(180,...points.map(({pos})=>pos.y+72))}`} role="img" aria-label="流程节点连接图" style={{width:'100%',minHeight:200}}>
      <defs><marker id="arrow" markerWidth="8" markerHeight="8" refX="7" refY="3" orient="auto"><path d="M0,0 L0,6 L8,3 z" fill="#73839a"/></marker></defs>
      {points.flatMap(({item,pos}) => (item.kind==='condition_gateway' ? [item.defaultNextNodeId,...(item.branches??[]).map((b)=>b.targetNodeId)] : [item.nextNodeId]).filter((id): id is string => Boolean(id)).map((target, index) => {const dest=layout.get(target);return dest?<path key={`${item.id}-${index}`} d={`M ${pos.x+145} ${pos.y+25} C ${pos.x+180} ${pos.y+25}, ${dest.x-35} ${dest.y+25}, ${dest.x} ${dest.y+25}`} fill="none" stroke="#73839a" markerEnd="url(#arrow)"/>:null}))}
      {points.map(({item,pos})=><g key={item.id} onClick={()=>setSelected(item.id)} style={{cursor:'pointer'}}><rect x={pos.x} y={pos.y} width="145" height="50" rx="9" fill={item.id===selected?'#e8f0ff':'white'} stroke={item.id===selected?'#3976d2':'#ccd5e2'} strokeWidth="2"/><text x={pos.x+10} y={pos.y+21} fontSize="12">{item.name}</text><text x={pos.x+10} y={pos.y+39} fontSize="10" fill="#73839a">{item.kind}</text></g>)}
    </svg>
    {node && <div className="inline-control">
      <label>名称 <input value={node.name} onChange={(event) => patch({ name: event.target.value })}/></label>
      {node.kind === 'parallel_countersign' && <>
        <label>会签模式<select value={node.countersignPolicy ?? 'unanimous'} onChange={(event) =>
          patch({ countersignPolicy: event.target.value === 'ratio' ? 'ratio' : 'unanimous' })}>
          <option value="unanimous">全票通过</option><option value="ratio">按比例通过</option>
        </select></label>
        <label>通过比例 <input type="number" min="0.01" max="1" step="any" value={node.passRatio ?? 1}
          onChange={(event) => patch({ passRatio: Number(event.target.value) })}/></label>
      </>}
      {(node.kind === 'serial_approval' || node.kind === 'parallel_countersign') && <>
        <label>审批人 ID (逗号分隔)<input key={node.id} defaultValue={(node.assigneeIds ?? []).join(',')}
          onBlur={(event) => patch({ assigneeIds: event.target.value.split(',').map((id) => id.trim()).filter(Boolean) })}/></label>
        <label>自动跳过条件<input value={node.autoSkipExpr ?? ''}
          onChange={(event) => patch({ autoSkipExpr: event.target.value || undefined })}/></label>
      </>}
      {node.kind !== 'end' && <label>{node.kind === 'condition_gateway' ? '默认路径目标' : '下一节点'}
        <select value={(node.kind === 'condition_gateway' ? node.defaultNextNodeId : node.nextNodeId) ?? ''}
          onChange={(event) => patch(node.kind === 'condition_gateway'
            ? { defaultNextNodeId: event.target.value || undefined }
            : { nextNodeId: event.target.value || undefined })}>
          <option value="">选择节点</option>
          {targets.map((candidate) => <option key={candidate.id} value={candidate.id}>{candidate.name}</option>)}
        </select>
      </label>}
      {node.kind === 'condition_gateway' && <fieldset>
        <legend>条件分支</legend>
        {branches.map((branch) => <fieldset key={branch.id}>
          <legend>{branch.label}</legend>
          <label>分支名称<input value={branch.label}
            onChange={(event) => patchBranch(branch.id, { label: event.target.value })}/></label>
          <label>条件表达式<input value={branch.expression}
            onChange={(event) => patchBranch(branch.id, { expression: event.target.value })}/></label>
          <label>分支目标<select value={branch.targetNodeId}
            onChange={(event) => patchBranch(branch.id, { targetNodeId: event.target.value })}>
            <option value="">选择节点</option>
            {targets.map((candidate) => <option key={candidate.id} value={candidate.id}>{candidate.name}</option>)}
          </select></label>
          <label>优先级<input type="number" value={branch.priority}
            onChange={(event) => patchBranch(branch.id, { priority: Number(event.target.value) })}/></label>
          <button className="btn btn-danger"
            onClick={() => patch({ branches: branches.filter((item) => item.id !== branch.id) })}>删除分支</button>
        </fieldset>)}
        <button className="btn btn-outline" onClick={() => patch({ branches: [...branches, {
          id: `branch_${Math.random().toString(36).slice(2, 10)}`, label: '新条件', expression: 'true', targetNodeId: '',
          priority: Math.max(0, ...branches.map((branch) => branch.priority)) + 1,
        }] })}>添加条件分支</button>
      </fieldset>}
      <button className="btn btn-danger"
        onClick={() => onChange({ ...workflow, nodes: workflow.nodes.filter((item) => item.id !== selected) })}>删除节点</button>
    </div>}
  </section>;
}
