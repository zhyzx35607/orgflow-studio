import { useState } from 'react';
import type { FormSchema } from '../types/domain';

interface Props {
  schema: FormSchema;
  canEdit: boolean;
  load: () => Promise<FormSchema[]>;
  restore: (version: number) => Promise<void>;
}

export function SchemaVersions({ schema, canEdit, load, restore }: Props) {
  const [versions, setVersions] = useState<FormSchema[]>([]);
  const [selected, setSelected] = useState(0);
  const [error, setError] = useState('');
  const older = versions.find((version) => version.version === selected);
  const previousFields = new Map(older?.fields.map((field) => [field.key, field]));
  const currentFields = new Map(schema.fields.map((field) => [field.key, field]));
  const changes = [...new Set([...previousFields.keys(), ...currentFields.keys()])].flatMap((key) => {
    const before = previousFields.get(key) ?? null;
    const after = currentFields.get(key) ?? null;
    return JSON.stringify(before) === JSON.stringify(after) ? [] : [{ key, before, after }];
  });

  async function showHistory() {
    try {
      const history = (await load()).filter((version) => version.version < schema.version);
      setVersions(history);
      setSelected(history[0]?.version ?? 0);
      setError('');
    } catch (cause) {
      setError(String(cause));
    }
  }

  return <section className="studio-card" aria-label="Schema versions">
    <button className="btn btn-outline" onClick={showHistory}>查看历史版本</button>
    {older && <>
      <label>比较历史版本<select value={selected} onChange={(event) => setSelected(Number(event.target.value))}>
        {versions.map((version) => <option key={version.version} value={version.version}>v{version.version}</option>)}
      </select></label>
      <pre aria-label="Schema diff" className="snapshot-json">{JSON.stringify({
        beforeVersion: older.version,
        afterVersion: schema.version,
        fields: changes,
        metadata: (['title', 'code', 'description', 'crossFieldRules'] as const)
          .filter((key) => JSON.stringify(older[key]) !== JSON.stringify(schema[key]))
          .map((key) => ({ key, before: older[key], after: schema[key] })),
      }, null, 2)}</pre>
      <button className="btn btn-outline" disabled={!canEdit} onClick={async () => {
        try {
          await restore(selected);
        } catch (cause) {
          setError(String(cause));
        }
      }}>回滚到 v{selected}</button>
    </>}
    {error && <p role="alert">{error}</p>}
  </section>;
}
