import React, { useState } from 'react';
import { ProjectTask } from '../types/domain';

interface SaveTaskAsTemplateButtonProps {
  task: ProjectTask;
  onSave(task: ProjectTask, name: string): Promise<void>;
}

export const SaveTaskAsTemplateButton: React.FC<SaveTaskAsTemplateButtonProps> = ({ task, onSave }) => {
  const [open, setOpen] = useState(false);
  const [name, setName] = useState(task.title);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');

  const startSaving = () => {
    setName(task.title);
    setError('');
    setOpen(true);
  };

  const save = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!name.trim() || saving) return;
    setSaving(true);
    setError('');
    try {
      await onSave(task, name.trim());
      setOpen(false);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : String(cause));
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="save-task-template">
      <button type="button" className="btn btn-outline" aria-expanded={open} onClick={startSaving}>
        保存为模板
      </button>
      {open && <form className="save-task-template-form" onSubmit={(event) => void save(event)}>
        <label>
          模板名称
          <input aria-label={`模板名称 ${task.title}`} value={name} onChange={(event) => setName(event.target.value)} required />
        </label>
        <p className="muted">任务说明、检查项、负责人和相对截止日期会保留，完成状态、实际用时、排期和前置关系不会复制。</p>
        {error && <p className="error-message" role="alert">{error}</p>}
        <div className="save-task-template-actions">
          <button type="submit" className="btn btn-primary" disabled={!name.trim() || saving}>
            {saving ? '正在保存…' : '保存模板'}
          </button>
          <button type="button" className="btn btn-outline" disabled={saving} onClick={() => setOpen(false)}>
            取消
          </button>
        </div>
      </form>}
    </div>
  );
};
