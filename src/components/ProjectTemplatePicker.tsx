import React, { useEffect, useMemo, useState } from 'react';
import { Check, ClipboardList, LoaderCircle, X } from 'lucide-react';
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
  const [loadingTemplates, setLoadingTemplates] = useState(false);
  const [loadingPreview, setLoadingPreview] = useState(false);
  const [applying, setApplying] = useState(false);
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
    if (!open || !selectedId || !projectStartDate) return;
    if (selection?.templateId === selectedId && selection.projectStartDate === projectStartDate) return;
    const template = templates.find((item) => item.id === selectedId);
    if (!template) return;
    const tasksToPreview = selection?.templateId === selectedId
      ? selection.tasks
      : (template.tasks ?? []).map((task) => ({
        id: task.id ?? task.templateTaskId ?? '',
        title: task.title,
        sourcePassage: task.sourcePassage,
        checklistItems: [...task.checklistItems],
        assigneeId: members.some((member) => member.id === task.assigneeId) ? task.assigneeId : '',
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
  }, [actorId, members, open, projectStartDate, selectedId, selection?.projectStartDate, selection?.templateId, templates, workspaceId]);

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

  const openPicker = () => {
    setOpen((current) => !current);
    setError('');
    setNotice('');
  };

  const empty = useMemo(() => !loadingTemplates && templates.length === 0, [loadingTemplates, templates.length]);

  return (
    <section className="project-template-picker">
      <button type="button" className="btn btn-outline project-template-toggle" onClick={openPicker} aria-expanded={open}>
        <ClipboardList size={15} /> {open ? '收起模板' : '套用模板'}
      </button>
      {open && <div className="project-template-panel">
        <div className="project-template-heading">
          <div><h3>套用任务清单模板</h3><p className="muted">可调整任务名称、负责人和相对截止日期；任务说明和检查项会一并保留。</p></div>
        </div>
        {loadingTemplates ? <p className="muted">正在读取清单模板…</p> : empty ? (
          <p className="muted">当前空间还没有任务清单模板。可先从现有项目任务列表保存模板。</p>
        ) : <>
          <div className="project-template-controls">
            <label>清单模板
              <select aria-label="清单模板" value={selectedId} onChange={(event) => {
                setSelectedId(event.target.value);
                publishSelection(null);
              }}>
                {templates.map((template) => <option key={template.id} value={template.id}>{template.name}（{template.taskCount ?? template.tasks?.length ?? 0} 项）</option>)}
              </select>
            </label>
            <div className="project-template-start-date"><span>项目开始日</span><strong>{projectStartDate || '请选择项目开始日'}</strong></div>
          </div>
          {selectedTemplate && <p className="project-template-source muted">模板来源：{selectedTemplate.sourceProjectTitle}</p>}
          {loadingPreview ? <p className="muted">正在生成预览…</p> : <>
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
                {task.sourcePassage && <p className="project-template-task-description"><strong>任务说明</strong>{task.sourcePassage}</p>}
                {task.checklistItems.length > 0 && <div className="project-template-checklist"><strong>检查项</strong><ul>{task.checklistItems.map((item, itemIndex) => <li key={itemIndex}>{item}</li>)}</ul></div>}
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
