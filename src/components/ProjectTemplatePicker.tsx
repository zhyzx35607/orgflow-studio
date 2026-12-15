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
  groupName?: string | null;
  groupId?: string | null;
  dependsOnTaskIds?: string[];
  taskOrder?: number;
}

export interface ProjectChecklistTemplateSelection {
  templateId: string;
  projectStartDate: string;
  tasks: ProjectChecklistTemplateDraftTask[];
}

export type ProjectTemplatePreviewState = 'idle' | 'loading' | 'ready' | 'error';

interface TemplatePickerProps {
  workspaceId: string;
  projectId?: string;
  projectStartDate: string;
  actorId: string;
  members: WorkspaceMember[];
  templateRevision?: number;
  value?: ProjectChecklistTemplateSelection | null;
  onChange?: (selection: ProjectChecklistTemplateSelection | null) => void;
  onPreviewStateChange?: (state: ProjectTemplatePreviewState) => void;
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
  onPreviewStateChange,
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
  const templateSummaryTasks = (selectedTemplate?.tasks ?? [])
    .slice()
    .sort((left, right) => left.taskOrder - right.taskOrder);
  const templateSummaryTaskCount = selectedTemplate?.taskCount ?? templateSummaryTasks.length;
  const tasks = selection?.templateId === selectedId ? selection.tasks : [];
  const taskTitles = new Map(tasks.map((task) => [task.id, task.title]));
  const canApply = Boolean(projectId && tasks.length && tasks.every((task) => task.title.trim()));

  const publishSelection = (next: ProjectChecklistTemplateSelection | null) => {
    setLocalSelection(next);
    onChange?.(next);
    setNotice('');
  };

  const publishPreviewState = (state: ProjectTemplatePreviewState) => {
    onPreviewStateChange?.(state);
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
        groupName: task.groupName ?? null,
        groupId: task.groupId ?? null,
        dependsOnTaskIds: [...(task.dependsOnTaskIds ?? [])],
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
        if (!nextId) publishPreviewState('ready');
      })
      .catch((cause) => {
        if (!active) return;
        setError(cause instanceof Error ? cause.message : String(cause));
        publishPreviewState('ready');
      })
      .finally(() => active && setLoadingTemplates(false));
    return () => { active = false; };
  }, [open, templateRevision, workspaceId]);

  useEffect(() => {
    if (!open || managing || !selectedId || !projectStartDate) return;
    if (selection?.templateId === selectedId && selection.projectStartDate === projectStartDate) return;
    const template = templates.find((item) => item.id === selectedId);
    if (!template) {
      publishPreviewState('error');
      return;
    }
    const tasksToPreview = selection?.templateId === selectedId
      ? selection.tasks
      : (template.tasks ?? []).map((task) => ({
        id: task.id ?? task.templateTaskId ?? '',
        title: task.title,
        sourcePassage: task.sourcePassage,
        checklistItems: [...task.checklistItems],
        assigneeId: projectId && members.some((member) => member.id === task.assigneeId) ? task.assigneeId : '',
        dueDateOffsetDays: projectId ? task.dueDateOffsetDays ?? null : null,
        groupName: task.groupName ?? null,
        groupId: task.groupId ?? null,
        dependsOnTaskIds: [...(task.dependsOnTaskIds ?? [])],
      }));
    if (!tasksToPreview.length || tasksToPreview.some((task) => !task.id)) {
      setError('模板任务数据不完整，暂时无法生成预览。');
      publishPreviewState('error');
      return;
    }
    let active = true;
    setLoadingPreview(true);
    publishPreviewState('loading');
    setError('');
    defaultGateway.previewProjectChecklistTemplate(
      workspaceId,
      selectedId,
      actorId,
      projectStartDate,
      tasksToPreview.map(({ id, title, sourcePassage, checklistItems, assigneeId, dueDateOffsetDays, groupName, groupId, dependsOnTaskIds }) => ({
        id, title, sourcePassage, checklistItems, assigneeId, dueDateOffsetDays, groupName, groupId, dependsOnTaskIds,
      })),
    )
      .then((preview) => {
        if (!active) return;
        const draftById = new Map(tasksToPreview.map((task) => [task.id, task]));
        const next: ProjectChecklistTemplateSelection = {
          templateId: selectedId,
          projectStartDate,
          tasks: preview.tasks.map((task, index) => {
            const taskId = task.id ?? task.templateTaskId ?? '';
            const draft = draftById.get(taskId) ?? tasksToPreview[index];
            return {
              id: taskId,
              title: task.title,
              sourcePassage: task.sourcePassage,
              checklistItems: [...task.checklistItems],
              assigneeId: projectId && members.some((member) => member.id === task.assigneeId)
                ? task.assigneeId
                : draft?.assigneeId ?? '',
              dueDateOffsetDays: draft?.dueDateOffsetDays ?? null,
              groupName: task.groupName ?? draft?.groupName ?? null,
              groupId: task.groupId ?? draft?.groupId ?? null,
              dependsOnTaskIds: [...(task.dependsOnTaskIds ?? draft?.dependsOnTaskIds ?? [])],
            };
          }),
        };
        publishSelection(next);
        publishPreviewState('ready');
      })
      .catch((cause) => {
        if (!active) return;
        setError(cause instanceof Error ? cause.message : String(cause));
        publishPreviewState('error');
      })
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
    const removedTaskId = selection.tasks[index]?.id;
    publishSelection({
      ...selection,
      projectStartDate,
      tasks: selection.tasks
        .filter((_, taskIndex) => taskIndex !== index)
        .map((task) => ({
          ...task,
          dependsOnTaskIds: (task.dependsOnTaskIds ?? []).filter((taskId) => taskId !== removedTaskId),
        })),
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
        selection.tasks.map(({ id, title, sourcePassage, checklistItems, assigneeId, dueDateOffsetDays, groupName, groupId, dependsOnTaskIds }) => ({
          id, title, sourcePassage, checklistItems, assigneeId, dueDateOffsetDays, groupName, groupId, dependsOnTaskIds,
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
    if (!selectedTemplate || !window.confirm(`确定删除任务清单模板“${selectedTemplate.name}”吗？删除后无法恢复；已创建的项目任务不会受影响。`)) return;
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
    const nextOpen = !open;
    setOpen(nextOpen);
    publishPreviewState(nextOpen ? 'loading' : 'ready');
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
            publishPreviewState(next || (selection?.templateId === selectedId && selection.projectStartDate === projectStartDate) ? 'ready' : 'loading');
            setError('');
            setNotice('');
            return next;
          });
        }}>{managing ? '完成管理' : '管理模板'}</button>}
      </div>
      {open && <div className="project-template-panel">
        <div className="project-template-heading">
          <div><h3>{managing ? '管理任务清单模板' : '套用任务清单模板'}</h3><p className="muted">{managing
            ? '可修改模板名称、任务名称、任务说明和顺序；保存只影响模板，不会改动已创建的项目任务。'
            : projectId
              ? '预览中可编辑任务名称、负责人、截止日期、任务说明和检查项；分组与依赖按模板保留。'
              : '新项目默认不分配人员、不复制截止日期。预览中可编辑任务名称、说明和检查项，并设置负责人、截止日期；分组与依赖按模板保留。'}</p></div>
        </div>
        {loadingTemplates ? <p className="muted">正在读取清单模板…</p> : empty ? (
          <p className="muted">当前空间还没有任务清单模板。请先在“项目任务列表”中点击“从项目任务创建模板”，保存一份可复用的清单。</p>
        ) : <>
          <div className="project-template-controls">
            <label>清单模板
              <select aria-label="清单模板" value={selectedId} onChange={(event) => {
                const nextId = event.target.value;
                setSelectedId(nextId);
                publishSelection(null);
                publishPreviewState('loading');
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
          {selectedTemplate && !managing && <div className="project-template-summary" aria-label="模板摘要">
            <div className="project-template-summary-heading">
              <strong>模板摘要</strong>
              <span>{selectedTemplate.name}</span>
            </div>
            <dl className="project-template-summary-meta">
              <div><dt>任务数量</dt><dd>{templateSummaryTaskCount} 项</dd></div>
              <div><dt>来源项目</dt><dd>{selectedTemplate.sourceProjectTitle}</dd></div>
            </dl>
            <div className="project-template-summary-tasks">
              <strong>任务清单</strong>
              {templateSummaryTasks.length ? <ul>
                {templateSummaryTasks.slice(0, 6).map((task) => <li key={task.id ?? task.templateTaskId ?? task.taskOrder}>{task.title}</li>)}
                {templateSummaryTasks.length > 6 && <li>还有 {templateSummaryTasks.length - 6} 项任务</li>}
              </ul> : <span className="muted">暂无任务数据</span>}
            </div>
          </div>}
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
              <button type="button" className="btn btn-outline" aria-label="复制模板" onClick={() => void copyTemplate()} disabled={savingTemplate || templateActionBusy}>
                {templateActionBusy ? <LoaderCircle size={15} className="project-template-spinner" /> : <Copy size={15} />} 复制为可编辑副本
              </button>
              <button type="button" className="btn btn-outline project-template-delete" onClick={() => void deleteTemplate()} disabled={savingTemplate || templateActionBusy}>
                <Trash2 size={15} /> 删除模板
              </button>
            </div>
          </> : <p className="muted">当前空间还没有可管理的任务清单模板。</p> : loadingPreview ? <p className="muted">正在生成预览…</p> : <>
            <div className="project-template-task-list">
              {tasks.map((task, index) => {
                const dependencyTitles = (task.dependsOnTaskIds ?? [])
                  .map((taskId) => taskTitles.get(taskId) ?? '未纳入本次套用的任务')
                  .join('、');
                return <article className="project-template-task" key={`${selectedId}-${index}`}>
                <div className="project-template-task-title"><span>{index + 1}</span><label>任务名称<input aria-label={`任务名称 ${index + 1}`} value={task.title} onChange={(event) => updateTask(index, { title: event.target.value })} /></label><button type="button" className="project-template-remove-task" aria-label={`移除任务 ${index + 1}`} title={tasks.length === 1 ? '模板至少需要保留一项任务' : '从本次套用中移除此任务'} disabled={tasks.length === 1} onClick={() => removeTask(index)}><X size={15} />移除</button></div>
                <p className="project-template-task-description"><strong>分组</strong>{task.groupName || '未分组'}</p>
                <p className="project-template-task-description"><strong>前置任务</strong>{dependencyTitles || '无'}</p>
                <label>负责人
                  <select aria-label={`负责人 ${index + 1}`} value={task.assigneeId} onChange={(event) => updateTask(index, { assigneeId: event.target.value })}>
                    <option value="">暂不分配</option>
                    {members.map((member) => <option key={member.id} value={member.id}>{member.name}</option>)}
                  </select>
                </label>
                <label>截止日期（项目开始后天数）
                  <div className="project-template-due-editor">
                    <input aria-label={`截止日期偏移 ${index + 1}`} type="number" step="1" value={task.dueDateOffsetDays ?? ''} onChange={(event) => updateTask(index, { dueDateOffsetDays: event.target.value === '' ? null : Number.parseInt(event.target.value, 10) || 0 })} />
                    <span>{task.dueDateOffsetDays === null ? '暂不设置日期' : `天 · ${addDays(projectStartDate, task.dueDateOffsetDays)}`}</span>
                  </div>
                </label>
                <label>任务说明<textarea aria-label={`任务说明 ${index + 1}`} value={task.sourcePassage} onChange={(event) => updateTask(index, { sourcePassage: event.target.value })} rows={3} /></label>
                <label>检查项<textarea aria-label={`检查项 ${index + 1}`} value={task.checklistItems.join('\n')} onChange={(event) => updateTask(index, { checklistItems: event.target.value.split('\n').map((item) => item.trim()).filter(Boolean) })} rows={3} placeholder="每行一项" /></label>
              </article>;
              })}
            </div>
            {projectId ? <button type="button" className="btn btn-primary" onClick={() => void handleApply()} disabled={!canApply || applying || loadingPreview}>
              {applying ? <LoaderCircle size={15} className="project-template-spinner" /> : <Check size={15} />} 套用到当前项目（{tasks.length} 项）
            </button> : <p className="project-template-ready muted">预览中的 {tasks.length} 项任务会在新项目创建成功后生成，并加入该项目任务列表。</p>}
          </>}
        </>}
        {error && <p className="project-template-error" role="alert">{error}</p>}
        {notice && <p className="project-template-notice" role="status">{notice}</p>}
      </div>}
    </section>
  );
};
