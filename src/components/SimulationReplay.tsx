import { useState } from 'react';
import replay from '../../fixtures/workflow-replay.json';

export function SimulationReplay() {
  const [workflow, setWorkflow] = useState(0);
  const [step, setStep] = useState(0);
  const trace = replay[workflow];
  const actorCount = new Set(replay.flatMap((item) => item.events.map((event) => event.actorId))).size;

  return <details className="studio-card">
    <summary>{actorCount} 角色仿真回放</summary>
    <label>仿真流程<select value={workflow} onChange={(event) => {
      setWorkflow(Number(event.target.value));
      setStep(0);
    }}>
      {replay.map((item, index) => <option key={item.workflowId} value={index}>
        {item.workflowId} · {item.workspaceId}
      </option>)}
    </select></label>
    <button className="btn btn-outline" disabled={step === 0} onClick={() => setStep(0)}>重新播放</button>
    <button className="btn btn-outline" disabled={step === trace.events.length}
      onClick={() => setStep(step + 1)}>下一事件</button>
    <output aria-live="polite">{step} / {trace.events.length}</output>
    <ol>{trace.events.slice(0, step).map((event, index) =>
      <li key={index}>{event.actorId} · {event.action}</li>
    )}</ol>
  </details>;
}
