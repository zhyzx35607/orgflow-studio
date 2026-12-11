import React, { useEffect, useState } from 'react';
import { defaultGateway } from '../services/gateway';
import { ProjectTask, TaskAttachment, TaskComment, WorkspaceMember } from '../types/domain';
import './TaskCommentsAttachments.css';

interface TaskCommentsAttachmentsProps {
  workspaceId: string;
  task: ProjectTask;
  currentActor: WorkspaceMember;
  onCountsChanged?(): Promise<void> | void;
}

function formatDate(value: string): string {
  return new Intl.DateTimeFormat('zh-CN', {
    year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit',
  }).format(new Date(value));
}

export const TaskCommentsAttachments: React.FC<TaskCommentsAttachmentsProps> = ({
  workspaceId,
  task,
  currentActor,
  onCountsChanged,
}) => {
  const [comments, setComments] = useState<TaskComment[]>([]);
  const [attachments, setAttachments] = useState<TaskAttachment[]>([]);
  const [unreadCount, setUnreadCount] = useState(task.unreadCommentCount ?? 0);
  const [draft, setDraft] = useState('');
  const [editingCommentId, setEditingCommentId] = useState('');
  const [editingContent, setEditingContent] = useState('');
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    let current = true;
    setLoading(true);
    setError('');
    Promise.all([
      defaultGateway.listTaskComments(workspaceId, task.id, currentActor.id),
      defaultGateway.listTaskAttachments(workspaceId, task.id),
    ]).then(([discussion, nextAttachments]) => {
      if (!current) return;
      setComments(discussion.comments);
      setAttachments(nextAttachments);
      setUnreadCount(discussion.unreadCount);
      void onCountsChanged?.();
    }).catch((cause) => {
      if (current) setError(cause instanceof Error ? cause.message : String(cause));
    }).finally(() => {
      if (current) setLoading(false);
    });
    return () => { current = false; };
  }, [workspaceId, task.id, currentActor.id]);

  const submitComment = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!draft.trim() || busy) return;
    setBusy(true);
    setError('');
    try {
      const created = await defaultGateway.createTaskComment(
        workspaceId, task.id, currentActor.id, currentActor.name, draft,
      );
      setComments((current) => [...current, created].sort((left, right) => left.createdAt.localeCompare(right.createdAt)));
      setDraft('');
      setUnreadCount(0);
      await onCountsChanged?.();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : String(cause));
    } finally {
      setBusy(false);
    }
  };

  const saveComment = async (commentId: string) => {
    if (!editingContent.trim() || busy) return;
    setBusy(true);
    setError('');
    try {
      const updated = await defaultGateway.updateTaskComment(
        workspaceId, task.id, commentId, currentActor.id, editingContent,
      );
      setComments((current) => current.map((comment) => comment.id === commentId ? updated : comment));
      setEditingCommentId('');
      setEditingContent('');
      await onCountsChanged?.();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : String(cause));
    } finally {
      setBusy(false);
    }
  };

  const deleteComment = async (commentId: string) => {
    setBusy(true);
    setError('');
    try {
      await defaultGateway.deleteTaskComment(workspaceId, task.id, commentId, currentActor.id);
      setComments((current) => current.filter((comment) => comment.id !== commentId));
      await onCountsChanged?.();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : String(cause));
    } finally {
      setBusy(false);
    }
  };

  const uploadFiles = async (event: React.ChangeEvent<HTMLInputElement>) => {
    const files = Array.from(event.currentTarget.files ?? []);
    event.currentTarget.value = '';
    if (!files.length || busy) return;
    setBusy(true);
    setError('');
    try {
      const uploaded: TaskAttachment[] = [];
      for (const file of files) {
        uploaded.push(await defaultGateway.uploadTaskAttachment(
          workspaceId, task.id, currentActor.id, currentActor.name, file,
        ));
      }
      setAttachments((current) => [...current, ...uploaded].sort((left, right) => left.createdAt.localeCompare(right.createdAt)));
      await onCountsChanged?.();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : String(cause));
      try {
        setAttachments(await defaultGateway.listTaskAttachments(workspaceId, task.id));
        await onCountsChanged?.();
      } catch {
        // Keep the original upload error visible.
      }
    } finally {
      setBusy(false);
    }
  };

  const deleteAttachment = async (attachmentId: string) => {
    setBusy(true);
    setError('');
    try {
      await defaultGateway.deleteTaskAttachment(workspaceId, task.id, attachmentId, currentActor.id);
      setAttachments((current) => current.filter((attachment) => attachment.id !== attachmentId));
      await onCountsChanged?.();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : String(cause));
    } finally {
      setBusy(false);
    }
  };

  const attachmentCount = attachments.length;

  return <section className="task-comments-attachments" aria-label={`${task.title}的评论与附件`}>
    <div className="task-comments-attachments-header">
      <h4>讨论与附件</h4>
      {unreadCount > 0 && <span className="task-unread-count">未读 {unreadCount}</span>}
    </div>
    {error && <p className="task-comments-error" role="alert">{error}</p>}
    {loading ? <p className="muted">正在加载任务讨论与附件…</p> : <>
      <section className="task-comments-section" aria-label="任务评论">
        <h5>评论 <span>{comments.length}</span></h5>
        {comments.length ? <ol className="task-comment-list">
          {comments.map((comment) => <li key={comment.id} className="task-comment">
            <div className="task-comment-meta">
              <strong>{comment.authorName}</strong>
              <time dateTime={comment.createdAt}>{formatDate(comment.createdAt)}</time>
              {comment.updatedAt !== comment.createdAt && <span>已编辑</span>}
            </div>
            {editingCommentId === comment.id ? <div className="task-comment-edit">
              <label>
                <span className="sr-only">编辑评论</span>
                <textarea aria-label="编辑评论内容" rows={3} value={editingContent} onChange={(event) => setEditingContent(event.target.value)} />
              </label>
              <div className="task-discussion-actions">
                <button type="button" className="btn btn-primary" disabled={busy || !editingContent.trim()} onClick={() => void saveComment(comment.id)}>保存评论</button>
                <button type="button" className="btn btn-outline" disabled={busy} onClick={() => { setEditingCommentId(''); setEditingContent(''); }}>取消</button>
              </div>
            </div> : <p className="task-comment-content">{comment.content}</p>}
            {comment.authorId === currentActor.id && editingCommentId !== comment.id && <div className="task-discussion-actions">
              <button type="button" className="btn btn-outline" aria-label="编辑评论" disabled={busy} onClick={() => { setEditingCommentId(comment.id); setEditingContent(comment.content); }}>编辑</button>
              <button type="button" className="btn btn-outline" aria-label="删除评论" disabled={busy} onClick={() => void deleteComment(comment.id)}>删除</button>
            </div>}
          </li>)}
        </ol> : <p className="muted task-discussion-empty">还没有评论。</p>}
        <form className="task-comment-form" onSubmit={(event) => void submitComment(event)}>
          <label htmlFor={`task-comment-draft-${task.id}`}>添加评论</label>
          <textarea id={`task-comment-draft-${task.id}`} aria-label="评论内容" rows={3} value={draft} disabled={busy} onChange={(event) => setDraft(event.target.value)} placeholder="记录讨论、补充说明或决策…" />
          <button type="submit" className="btn btn-primary" disabled={busy || !draft.trim()}>{busy ? '正在保存…' : '发表评论'}</button>
        </form>
      </section>
      <section className="task-attachments-section" aria-label="任务附件">
        <h5>附件 <span>{attachmentCount}</span></h5>
        <label className="task-attachment-upload">
          <span>上传附件</span>
          <input aria-label="上传任务附件" type="file" multiple disabled={busy}
            accept=".pdf,.doc,.docx,.xls,.xlsx,.ppt,.pptx,.txt,.md,.csv,.rtf,.odt,.ods,.odp,.png,.jpg,.jpeg,.gif,.webp,.bmp,.tif,.tiff,.avif" onChange={(event) => void uploadFiles(event)} />
          <small>支持常见文档和图片</small>
        </label>
        {attachments.length ? <ul className="task-attachment-list">
          {attachments.map((attachment) => <li key={attachment.id}>
            <div className="task-attachment-info">
              <a href={attachment.downloadUrl} download={attachment.fileName} aria-label={`下载${attachment.fileName}`}>{attachment.fileName}</a>
              <small>{attachment.uploaderName} · {formatDate(attachment.createdAt)} · {(attachment.size / 1024).toLocaleString('zh-CN', { maximumFractionDigits: 1 })} KB</small>
            </div>
            {attachment.uploaderId === currentActor.id && <button type="button" className="btn btn-outline" aria-label={`删除附件 ${attachment.fileName}`} disabled={busy} onClick={() => void deleteAttachment(attachment.id)}>删除</button>}
          </li>)}
        </ul> : <p className="muted task-discussion-empty">还没有附件。</p>}
      </section>
    </>}
  </section>;
};
