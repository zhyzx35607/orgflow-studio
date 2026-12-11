import React, { useEffect, useMemo, useState } from 'react';
import { ArrowDown, ArrowUp, Check, ClipboardList, Copy, LoaderCircle, Save, Trash2, X } from 'lucide-react';
import { defaultGateway } from '../services/gateway';
import { ProjectTask, WorkspaceMember } from '../types/domain';
import './ProjectTemplatePicker.css';

export interface ProjectChecklistTemplateDraftTask {
  id: string;
  title: string;
  sourcePassage: string;
  checklistItems: string[];
  assigneeId: string;
  dueDateOffsetDays: number | null;
  taskOrder?: number;
}

export interface ProjectChecklistTemplateSelection {
  templateId: string;
  projectStartDate: string;
  tasks: ProjectChecklistTemplateDraftTask[];
}

interface TemplatePickerProps {
  workspaceId: string;
  projectId?: string;
  projectStartDate: string;
  actorId: string;
  members: WorkspaceMember[];
  templateRevision?: number;
  value?: ProjectChecklistTemplateSelection | null;
  onChange?: (selection: ProjectChecklistTemplateSelection | null) => void;
  onApplied?: (tasks: ProjectTask[]) => void;
}

function addDays(date: string, offset: number): string {
  const [year, month, day] = date.split('-').map(Number);
  const result = new Date(Date.UTC(year, month - 1, day + offset));
  return `${result.getUTCFullYear()}-${String(result.getUTCMonth() + 1).padStart(2, '0')}-${String(result.getUTCDate()).padStart(2, '0')}`;
}

export const ProjectTemplatePicker: React.FC<TemplatePickerProps> = ({
  workspaceId,
  projectId,
  projectStartDate,
  actorId,
  members,
  templateRevision = 0,
  value,
  onChange,
  onApplied,
}) => {
  const [open, setOpen] = useState(false);
  const [templates, setTemplates] = useState<Awaited<ReturnType<typeof defaultGateway.listProjectChecklistTemplates>>>([]);
  const [selectedId, setSelectedId] = useState('');
  const [localSelection, setLocalSelection] = useState<ProjectChecklistTemplateSelection | null>(null);
  const [managing, setManaging] = useState(false);
  const [templateName, setTemplateName] = useState('');
  const [editableTasks, setEditableTasks] = useState<ProjectChecklistTemplateDraftTask[]>([]);
  const [loadingTemplates, setLoadingTemplates] = useState(false);
  const [loadingPreview, setLoadingPreview] = useState(false);
  const [applying, setApplying] = useState(false);
  const [savingTemplate, setSavingTemplate] = useState(false);
  const [templateActionBusy, setTemplateActionBusy] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const selection = value === undefined ? localSelection : value;
  const selectedTemplate = templates.find((template) => template.id === selectedId);
  const tasks = selection?.templateId === selectedId ? selection.tasks : [];
  const canApply = Boolean(projectId && tasks.length && tasks.every((task) =>
    task.title.trim() && members.some((member) => member.id === task.assigneeId),
  ));

  const publishSelection = (next: ProjectChecklistTemplateSelection | null) => {
    setLocalSelection(next);
    onChange?.(next);
    setNotice('');
  };

  const loadTemplateDraft = (template: NonNullable<typeof selectedTemplate>) => {
    setTemplateName(template.name);
    setEditableTasks((template.tasks ?? [])
      .slice()
      .sort((left, right) => left.taskOrder - right.taskOrder)
      .map((task) => ({
        id: task.id ?? task.templateTaskId ?? '',
        title: task.title,
        sourcePassage: task.sourcePassage,
        checklistItems: [...task.checklistItems],
        assigneeId: task.assigneeId,
        dueDateOffsetDays: task.dueDateOffsetDays,
        taskOrder: task.taskOrder,
      })));
  };

  useEffect(() => {
    if (!open) return;
    let active = true;
    setLoadingTemplates(true);
    setError('');
    defaultGateway.listProjectChecklistTemplates(workspaceId)
      .then((items) => {
        if (!active) return;
        setTemplates(items);
        const nextId = selection?.templateId && items.some((item) => item.id === selection.templateId)
          ? selection.templateId
          : items[0]?.id ?? '';
        setSelectedId(nextId);
      })
      .catch((cause) => active && setError(cause instanceof Error ? cause.message : String(cause)))
      .finally(() => active && setLoadingTemplates(false));
    return () => { active = false; };
  }, [open, templateRevision, workspaceId]);

  useEffect(() => {
    if (!open || managing || !selectedId || !projectStartDate) return;
    if (selection?.templateId === selectedId && selection.projectStartDate === projectStartDate) return;
    const template = templates.find((item) => item.id === selectedId);
    if (!template) return;
    const fallbackAssigneeId = members.some((member) => member.id === actorId)
      ? actorId
      : members[0]?.id ?? '';
    const tasksToPreview = selection?.templateId === selectedId
      ? selection.tasks
      : (template.tasks ?? []).map((task) => ({
        id: task.id ?? task.templateTaskId ?? '',
        title: task.title,
        sourcePassage: task.sourcePassage,
        checklistItems: [...task.checklistItems],
        assigneeId: members.some((member) => member.id === task.assigneeId) ? task.assigneeId : fallbackAssigneeId,
        dueDateOffsetDays: task.dueDateOffsetDays ?? null,
      }));
    if (!tasksToPreview.length || tasksToPreview.some((task) => !task.id)) {
      setError('模板任务数据不完整，暂时无法生成预览。');
      return;
    }
    let active = true;
    setLoadingPreview(true);
    setError('');
    defaultGateway.previewProjectChecklistTemplate(
      workspaceId,
      selectedId,
      actorId,
      projectStartDate,
      tasksToPreview.map(({ id, title, sourcePassage, checklistItems, assigneeId, dueDateOffsetDays }) => ({
        id, title, sourcePassage, checklistItems, assigneeId, dueDateOffsetDays,
      })),
    )
      .then((preview) => {
        if (!active) return;
        const next: ProjectChecklistTemplateSelection = {
          templateId: selectedId,
          projectStartDate,
          tasks: preview.tasks.map((task) => ({
            id: task.id ?? task.templateTaskId ?? '',
            title: task.title,
            sourcePassage: task.sourcePassage,
            checklistItems: [...task.checklistItems],
            assigneeId: members.some((member) => member.id === task.assigneeId) ? task.assigneeId : '',
            dueDateOffsetDays: task.dueDateOffsetDays ?? null,
          })),
        };
        publishSelection(next);
      })
      .catch((cause) => active && setError(cause instanceof Error ? cause.message : String(cause)))
      .finally(() => active && setLoadingPreview(false));
    return () => { active = false; };
  }, [actorId, managing, members, open, projectStartDate, selectedId, selection?.projectStartDate, selection?.templateId, templates, workspaceId]);

  const updateTask = (index: number, edits: Partial<ProjectChecklistTemplateDraftTask>) => {
    if (!selection || selection.templateId !== selectedId) return;
    publishSelection({
      ...selection,
      projectStartDate,
      tasks: selection.tasks.map((task, taskIndex) => taskIndex === index ? { ...task, ...edits } : task),
    });
  };

  const removeTask = (index: number) => {
    if (!selection || selection.templateId !== selectedId || selection.tasks.length <= 1) return;
    publishSelection({
      ...selection,
      projectStartDate,
      tasks: selection.tasks.filter((_, taskIndex) => taskIndex !== index),
    });
  };

  const handleApply = async () => {
    if (!projectId || !selection || !canApply) return;
    setApplying(true);
    setError('');
    setNotice('');
    try {
      const created = await defaultGateway.applyProjectChecklistTemplate(
        workspaceId,
        actorId,
        projectId,
        selection.templateId,
        projectStartDate,
        selection.tasks.map(({ id, title, sourcePassage, checklistItems, assigneeId, dueDateOffsetDays }) => ({
          id, title, sourcePassage, checklistItems, assigneeId, dueDateOffsetDays,
        })),
      );
      onApplied?.(created);
      setNotice(`已创建 ${created.length} 项任务。它们已加入当前项目任务列表。`);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : String(cause));
    } finally {
      setApplying(false);
    }
  };

  const updateTemplateTask = (index: number, edits: Partial<ProjectChecklistTemplateDraftTask>) => {
    setEditableTasks((current) => current.map((task, taskIndex) => taskIndex === index ? { ...task, ...edits } : task));
  };

  const moveTemplateTask = (index: number, direction: -1 | 1) => {
    setEditableTasks((current) => {
      const targetIndex = index + direction;
      if (targetIndex < 0 || targetIndex >= current.length) return current;
      const reordered = [...current];
      [reordered[index], reordered[targetIndex]] = [reordered[targetIndex], reordered[index]];
      return reordered.map((task, taskIndex) => ({ ...task, taskOrder: taskIndex + 1 }));
    });
  };

  const saveTemplateChanges = async () => {
    if (!selectedTemplate || !templateName.trim() || !editableTasks.length || editableTasks.some((task) => !task.id || !task.title.trim())) {
      setError('请填写模板名称和每项任务名称。');
      return;
    }
    setSavingTemplate(true);
    setError('');
    setNotice('');
    try {
      const saved = await defaultGateway.updateProjectChecklistTemplate(
        workspaceId,
        actorId,
        selectedTemplate.id,
        templateName,
        editableTasks.map((task, index) => ({ ...task, taskOrder: index + 1 })),
      );
      setTemplates((current) => current.map((template) => template.id === saved.id ? saved : template));
      loadTemplateDraft(saved);
      publishSelection(null);
      setNotice('模板已保存。');
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : String(cause));
    } finally {
      setSavingTemplate(false);
    }
  };

  const copyTemplate = async () => {
    if (!selectedTemplate) return;
    setTemplateActionBusy(true);
    setError('');
    setNotice('');
    try {
      const copy = await defaultGateway.copyProjectChecklistTemplate(workspaceId, actorId, selectedTemplate.id);
      setTemplates((current) => [copy, ...current]);
      setSelectedId(copy.id);
      loadTemplateDraft(copy);
      publishSelection(null);
      setNotice(`已复制模板“${copy.name}”。`);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : String(cause));
    } finally {
      setTemplateActionBusy(false);
    }
  };

  const deleteTemplate = async () => {
    if (!selectedTemplate) return;
    setTemplateActionBusy(true);
    setError('');
    setNotice('');
    try {
      await defaultGateway.deleteProjectChecklistTemplate(workspaceId, actorId, selectedTemplate.id);
      const remaining = templates.filter((template) => template.id !== selectedTemplate.id);
      const nextId = remaining[0]?.id ?? '';
      setTemplates(remaining);
      setSelectedId(nextId);
      if (remaining[0]) loadTemplateDraft(remaining[0]);
      else {
        setTemplateName('');
        setEditableTasks([]);
      }
      publishSelection(null);
      setNotice('模板已删除。');
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : String(cause));
    } finally {
      setTemplateActionBusy(false);
    }
  };

  const openPicker = () => {
    setOpen((current) => !current);
    setError('');
    setNotice('');
  };

  const empty = useMemo(() => !loadingTemplates && templates.length === 0, [loadingTemplates, templates.length]);

  return (
    <section className="project-template-picker">
      <div className="project-template-actions">
        <button type="button" className="btn btn-outline project-template-toggle" onClick={openPicker} aria-expanded={open}>
          <ClipboardList size={15} /> {open ? '收起模板' : '套用模板'}
        </button>
        {open && <button type="button" className="btn btn-outline project-template-toggle" aria-pressed={managing} onClick={() => {
          setManaging((current) => {
            const next = !current;
            if (next && selectedTemplate) loadTemplateDraft(selectedTemplate);
            setError('');
            setNotice('');
            return next;
          });
        }}>{managing ? '完成管理' : '管理模板'}</button>}
      </div>
      {open && <div className="project-template-panel">
        <div className="project-template-heading">
          <div><h3>{managing ? '管理任务清单模板' : '套用任务清单模板'}</h3><p className="muted">{managing ? '编辑模板名称、任务说明和顺序。' : '可调整任务名称、负责人和相对截止日期；任务说明和检查项会一并保留。'}</p></div>
        </div>
        {loadingTemplates ? <p className="muted">正在读取清单模板…</p> : empty ? (
          <p className="muted">当前空间还没有任务清单模板。可先从现有项目任务列表保存模板。</p>
        ) : <>
          <div className="project-template-controls">
            <label>清单模板
              <select aria-label="清单模板" value={selectedId} onChange={(event) => {
                const nextId = event.target.value;
                setSelectedId(nextId);
                publishSelection(null);
                if (managing) {
                  const nextTemplate = templates.find((template) => template.id === nextId);
                  if (nextTemplate) loadTemplateDraft(nextTemplate);
                }
              }}>
                {templates.map((template) => <option key={template.id} value={template.id}>{template.name}（{template.taskCount ?? template.tasks?.length ?? 0} 项）</option>)}
              </select>
            </label>
            {!managing && <div className="project-template-start-date"><span>项目开始日</span><strong>{projectStartDate || '请选择项目开始日'}</strong></div>}
          </div>
          {selectedTemplate && !managing && <p className="project-template-source muted">模板来源：{selectedTemplate.sourceProjectTitle}</p>}
          {managing ? selectedTemplate ? <>
            <label className="project-template-name-editor">模板名称<input aria-label="模板名称" value={templateName} onChange={(event) => setTemplateName(event.target.value)} /></label>
            <div className="project-template-manage-list">
              {editableTasks.map((task, index) => <article className="project-template-manage-task" key={`${selectedId}-${task.id}`}>
                <div className="project-template-manage-heading">
                  <strong>任务 {index + 1}</strong>
                  <div>
                    <button type="button" className="project-template-icon-button" aria-label={`上移任务 ${index + 1}`} title="上移" disabled={index === 0 || savingTemplate || templateActionBusy} onClick={() => moveTemplateTask(index, -1)}><ArrowUp size={15} /></button>
                    <button type="button" className="project-template-icon-button" aria-label={`下移任务 ${index + 1}`} title="下移" disabled={index === editableTasks.length - 1 || savingTemplate || templateActionBusy} onClick={() => moveTemplateTask(index, 1)}><ArrowDown size={15} /></button>
                  </div>
                </div>
                <label>任务名称<input aria-label={`模板任务名称 ${index + 1}`} value={task.title} onChange={(event) => updateTemplateTask(index, { title: event.target.value })} /></label>
                <label>任务说明<textarea aria-label={`模板任务说明 ${index + 1}`} value={task.sourcePassage} onChange={(event) => updateTemplateTask(index, { sourcePassage: event.target.value })} rows={3} /></label>
              </article>)}
            </div>
            <div className="project-template-manage-actions">
              <button type="button" className="btn btn-primary" onClick={() => void saveTemplateChanges()} disabled={savingTemplate || templateActionBusy || !editableTasks.length}>
                {savingTemplate ? <LoaderCircle size={15} className="project-template-spinner" /> : <Save size={15} />} 保存模板修改
              </button>
              <button type="button" className="btn btn-outline" onClick={() => void copyTemplate()} disabled={savingTemplate || templateActionBusy}>
                {templateActionBusy ? <LoaderCircle size={15} className="project-template-spinner" /> : <Copy size={15} />} 复制模板
              </button>
              <button type="button" className="btn btn-outline project-template-delete" onClick={() => void deleteTemplate()} disabled={savingTemplate || templateActionBusy}>
                <Trash2 size={15} /> 删除模板
              </button>
            </div>
          </> : <p className="muted">当前空间还没有可管理的任务清单模板。</p> : loadingPreview ? <p className="muted">正在生成预览…</p> : <>
            <div className="project-template-task-list">
              {tasks.map((task, index) => <article className="project-template-task" key={`${selectedId}-${index}`}>
                <div className="project-template-task-title"><span>{index + 1}</span><label>任务名称<input aria-label={`任务名称 ${index + 1}`} value={task.title} onChange={(event) => updateTask(index, { title: event.target.value })} /></label><button type="button" className="project-template-remove-task" aria-label={`移除任务 ${index + 1}`} title={tasks.length === 1 ? '模板至少需要保留一项任务' : '从本次套用中移除此任务'} disabled={tasks.length === 1} onClick={() => removeTask(index)}><X size={15} />移除</button></div>
                <label>负责人映射
                  <select aria-label={`负责人 ${index + 1}`} value={task.assigneeId} onChange={(event) => updateTask(index, { assigneeId: event.target.value })}>
                    <option value="">请选择负责人</option>
                    {members.map((member) => <option key={member.id} value={member.id}>{member.name}</option>)}
                  </select>
                </label>
                <label>截止日期（项目开始后天数）
                  <div className="project-template-due-editor">
                    <input aria-label={`截止日期偏移 ${index + 1}`} type="number" step="1" value={task.dueDateOffsetDays ?? ''} onChange={(event) => updateTask(index, { dueDateOffsetDays: event.target.value === '' ? null : Number.parseInt(event.target.value, 10) || 0 })} />
                    <span>{task.dueDateOffsetDays === null ? '无截止日期' : `天 · ${addDays(projectStartDate, task.dueDateOffsetDays)}`}</span>
                  </div>
                </label>
                <label>任务说明<textarea aria-label={`任务说明 ${index + 1}`} value={task.sourcePassage} onChange={(event) => updateTask(index, { sourcePassage: event.target.value })} rows={3} /></label>
                <label>检查项<textarea aria-label={`检查项 ${index + 1}`} value={task.checklistItems.join('\n')} onChange={(event) => updateTask(index, { checklistItems: event.target.value.split('\n').map((item) => item.trim()).filter(Boolean) })} rows={3} placeholder="每行一项" /></label>
              </article>)}
            </div>
            {projectId ? <button type="button" className="btn btn-primary" onClick={() => void handleApply()} disabled={!canApply || applying || loadingPreview}>
              {applying ? <LoaderCircle size={15} className="project-template-spinner" /> : <Check size={15} />} 套用到当前项目（{tasks.length} 项）
            </button> : <p className="project-template-ready muted">{tasks.length} 项任务将在新项目创建后一起生成。</p>}
          </>}
        </>}
        {error && <p className="project-template-error" role="alert">{error}</p>}
        {notice && <p className="project-template-notice" role="status">{notice}</p>}
      </div>}
    </section>
  );
};
