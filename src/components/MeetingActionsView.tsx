import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { CalendarDays, Check, Download, FilePlus2, ListChecks, Save } from 'lucide-react';
import { defaultGateway } from '../services/gateway';
import { Meeting, MeetingAction, WorkspaceMember } from '../types/domain';

interface MeetingActionsViewProps {
  workspaceId: string;
  members: WorkspaceMember[];
  currentActor: WorkspaceMember;
}

type MeetingActionsPage = 'meetings' | 'mine';
type ActionFilter = 'all' | 'open' | 'completed';

const today = () => new Date().toISOString().slice(0, 10);

export const MeetingActionsView: React.FC<MeetingActionsViewProps> = ({
  workspaceId,
  members,
  currentActor,
}) => {
  const [page, setPage] = useState<MeetingActionsPage>('meetings');
  const [meetings, setMeetings] = useState<Meeting[]>([]);
  const [actions, setActions] = useState<MeetingAction[]>([]);
  const [myActions, setMyActions] = useState<MeetingAction[]>([]);
  const [selectedMeetingId, setSelectedMeetingId] = useState('');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [newMeetingOpen, setNewMeetingOpen] = useState(false);
  const [newMeetingTitle, setNewMeetingTitle] = useState('');
  const [newMeetingDate, setNewMeetingDate] = useState(today());
  const [meetingTitle, setMeetingTitle] = useState('');
  const [meetingDate, setMeetingDate] = useState('');
  const [meetingNotes, setMeetingNotes] = useState('');
  const [selectedPassage, setSelectedPassage] = useState('');
  const [actionTitle, setActionTitle] = useState('');
  const [assigneeId, setAssigneeId] = useState(currentActor.id);
  const [dueDate, setDueDate] = useState('');
  const [actionFilter, setActionFilter] = useState<ActionFilter>('all');
  const [passageToFocus, setPassageToFocus] = useState('');
  const notesRef = useRef<HTMLTextAreaElement>(null);

  const selectedMeeting = meetings.find((meeting) => meeting.id === selectedMeetingId);
  const meetingActions = useMemo(
    () => actions.filter((action) => action.meetingId === selectedMeetingId),
    [actions, selectedMeetingId],
  );
  const visibleMeetingActions = meetingActions.filter(
    (action) => actionFilter === 'all' || action.status === actionFilter,
  );
  const openMyActions = myActions.filter((action) => action.status === 'open');
  const completedMyActions = myActions.filter((action) => action.status === 'completed');
  const meetingDirty = selectedMeeting && (
    meetingTitle !== selectedMeeting.title ||
    meetingDate !== selectedMeeting.meetingDate ||
    meetingNotes !== selectedMeeting.notes
  );

  const refreshData = useCallback(async (preferredMeetingId?: string) => {
    setLoading(true);
    setError('');
    try {
      const [nextMeetings, nextActions, nextMyActions] = await Promise.all([
        defaultGateway.listMeetings(workspaceId),
        defaultGateway.listMeetingActions(workspaceId),
        defaultGateway.listMeetingActions(workspaceId, currentActor.id),
      ]);
      const requestedId = preferredMeetingId ?? selectedMeetingId;
      const nextSelectedId = nextMeetings.some((meeting) => meeting.id === requestedId)
        ? requestedId
        : nextMeetings[0]?.id ?? '';
      setMeetings(nextMeetings);
      setActions(nextActions);
      setMyActions(nextMyActions);
      setSelectedMeetingId(nextSelectedId);
      if (nextSelectedId) {
        const meeting = await defaultGateway.getMeeting(workspaceId, nextSelectedId);
        setMeetings((current) => current.map((item) => item.id === meeting.id ? meeting : item));
      }
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : String(cause));
    } finally {
      setLoading(false);
    }
  }, [currentActor.id, selectedMeetingId, workspaceId]);

  useEffect(() => {
    void refreshData();
  }, [refreshData]);

  useEffect(() => {
    if (!selectedMeeting) return;
    setMeetingTitle(selectedMeeting.title);
    setMeetingDate(selectedMeeting.meetingDate);
    setMeetingNotes(selectedMeeting.notes);
    setSelectedPassage('');
    setActionTitle('');
  }, [selectedMeeting?.id, selectedMeeting?.updatedAt]);

  useEffect(() => {
    if (!passageToFocus || !selectedMeeting) return;
    const passageStart = selectedMeeting.notes.indexOf(passageToFocus);
    if (passageStart >= 0 && notesRef.current) {
      notesRef.current.focus();
      notesRef.current.setSelectionRange(passageStart, passageStart + passageToFocus.length);
    }
    setPassageToFocus('');
  }, [passageToFocus, selectedMeeting]);

  const saveMeeting = async () => {
    if (!selectedMeeting) return;
    try {
      await defaultGateway.updateMeeting(workspaceId, selectedMeeting.id, {
        title: meetingTitle.trim(),
        meetingDate,
        notes: meetingNotes,
      });
      setNotice('Meeting saved');
      await refreshData(selectedMeeting.id);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : String(cause));
    }
  };

  const createMeeting = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!newMeetingTitle.trim()) return;
    try {
      const created = await defaultGateway.createMeeting(workspaceId, {
        title: newMeetingTitle.trim(),
        meetingDate: newMeetingDate,
        notes: '',
        createdBy: currentActor.id,
      });
      setNewMeetingTitle('');
      setNewMeetingDate(today());
      setNewMeetingOpen(false);
      setPage('meetings');
      await refreshData(created.id);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : String(cause));
    }
  };

  const createAction = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!selectedMeeting || !selectedPassage.trim() || !actionTitle.trim() || !assigneeId || !dueDate) return;
    try {
      if (meetingDirty) {
        await defaultGateway.updateMeeting(workspaceId, selectedMeeting.id, {
          title: meetingTitle.trim(),
          meetingDate,
          notes: meetingNotes,
        });
      }
      await defaultGateway.createMeetingAction(workspaceId, selectedMeeting.id, {
        title: actionTitle.trim(),
        assigneeId,
        dueDate,
        sourcePassage: selectedPassage,
        actorId: currentActor.id,
      });
      setNotice('Action assigned');
      setSelectedPassage('');
      setActionTitle('');
      setDueDate('');
      await refreshData(selectedMeeting.id);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : String(cause));
    }
  };

  const updateActionStatus = async (action: MeetingAction) => {
    try {
      await defaultGateway.updateMeetingAction(
        workspaceId,
        action.id,
        currentActor.id,
        action.status === 'open' ? 'completed' : 'open',
      );
      setNotice(action.status === 'open' ? 'Action completed' : 'Action reopened');
      await refreshData(selectedMeetingId);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : String(cause));
    }
  };

  const downloadSummary = async () => {
    if (!selectedMeeting) return;
    try {
      const markdown = await defaultGateway.exportMeetingMarkdown(workspaceId, selectedMeeting.id);
      const url = URL.createObjectURL(new Blob([markdown], { type: 'text/markdown;charset=utf-8' }));
      const link = document.createElement('a');
      link.href = url;
      link.download = `${selectedMeeting.title.replace(/[^\p{L}\p{N}-]+/gu, '-') || 'meeting'}-summary.md`;
      link.click();
      URL.revokeObjectURL(url);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : String(cause));
    }
  };

  const openActionSource = (action: MeetingAction) => {
    setPage('meetings');
    setSelectedMeetingId(action.meetingId);
    setPassageToFocus(action.sourcePassage);
  };

  const capturePassage = (event: React.SyntheticEvent<HTMLTextAreaElement>) => {
    const { selectionStart, selectionEnd, value } = event.currentTarget;
    const passage = value.slice(selectionStart, selectionEnd).trim();
    setSelectedPassage(passage);
    if (passage) setActionTitle(passage.slice(0, 120));
  };

  const renderAction = (action: MeetingAction, includeMeeting: boolean) => {
    const meeting = meetings.find((item) => item.id === action.meetingId);
    return (
      <article className="meeting-action-row" key={action.id}>
        <div className="meeting-action-copy">
          <div className="meeting-action-title-line">
            <strong>{action.title}</strong>
            <span className={`meeting-status ${action.status}`}>{action.status}</span>
          </div>
          <div className="muted">
            {includeMeeting && <span>{meeting?.title ?? 'Meeting'} · </span>}
            Owner {action.assigneeName} · Due {action.dueDate}
          </div>
          <button type="button" className="meeting-passage-link" onClick={() => openActionSource(action)}>
            “{action.sourcePassage}”
          </button>
        </div>
        <div className="meeting-action-controls">
          <button type="button" className="btn btn-outline" onClick={() => openActionSource(action)}>
            Open meeting
          </button>
          {action.assigneeId === currentActor.id && (
            <button type="button" className="btn btn-outline" onClick={() => void updateActionStatus(action)}>
              <Check size={14} /> {action.status === 'open' ? 'Complete' : 'Reopen'}
            </button>
          )}
        </div>
      </article>
    );
  };

  return (
    <section className="meeting-actions-view">
      <div className="meeting-page-header">
        <div>
          <h2>Meeting Actions</h2>
          <p className="muted">Turn meeting notes into owned, dated follow-up work.</p>
        </div>
        <div className="meeting-page-tabs">
          <button type="button" className={page === 'meetings' ? 'active' : ''} onClick={() => setPage('meetings')}>
            <CalendarDays size={15} /> Meetings
          </button>
          <button type="button" className={page === 'mine' ? 'active' : ''} onClick={() => setPage('mine')}>
            <ListChecks size={15} /> My Meeting Actions
            {openMyActions.length > 0 && <span className="nav-count">{openMyActions.length}</span>}
          </button>
        </div>
      </div>

      {error && <p className="meeting-message error" role="alert">{error}</p>}
      {notice && <p className="meeting-message" role="status">{notice}</p>}

      {page === 'meetings' ? (
        <div className="meeting-layout">
          <aside className="panel meeting-list-panel">
            <div className="panel-header">
              <h3>Meetings</h3>
              <button type="button" className="icon-btn" title="Create meeting" onClick={() => setNewMeetingOpen((open) => !open)}>
                <FilePlus2 size={17} />
              </button>
            </div>
            {newMeetingOpen && (
              <form className="meeting-create-form" onSubmit={createMeeting}>
                <input aria-label="Meeting title" type="text" placeholder="Meeting title" value={newMeetingTitle} onChange={(event) => setNewMeetingTitle(event.target.value)} required />
                <input aria-label="Meeting date" type="date" value={newMeetingDate} onChange={(event) => setNewMeetingDate(event.target.value)} required />
                <button type="submit" className="btn btn-primary">Create meeting</button>
              </form>
            )}
            {meetings.map((meeting) => (
              <button
                type="button"
                key={meeting.id}
                className={`meeting-list-item ${meeting.id === selectedMeetingId ? 'active' : ''}`}
                onClick={() => setSelectedMeetingId(meeting.id)}
              >
                <strong>{meeting.title}</strong>
                <span className="muted">{meeting.meetingDate}</span>
              </button>
            ))}
            {!loading && meetings.length === 0 && <p className="muted">No meetings yet.</p>}
          </aside>

          <div className="meeting-main-column">
            {selectedMeeting ? (
              <>
                <section className="panel">
                  <div className="panel-header">
                    <div><h3>Meeting notes</h3><span className="muted">Select a passage below to assign follow-up work.</span></div>
                    <div className="meeting-header-actions">
                      <button type="button" className="btn btn-outline" onClick={() => void downloadSummary()}>
                        <Download size={14} /> Export Markdown
                      </button>
                      <button type="button" className="btn btn-primary" onClick={() => void saveMeeting()} disabled={!meetingDirty || !meetingTitle.trim() || !meetingDate}>
                        <Save size={14} /> Save
                      </button>
                    </div>
                  </div>
                  <div className="meeting-fields">
                    <label>Title<input type="text" value={meetingTitle} onChange={(event) => setMeetingTitle(event.target.value)} /></label>
                    <label>Date<input type="date" value={meetingDate} onChange={(event) => setMeetingDate(event.target.value)} /></label>
                  </div>
                  <textarea
                    ref={notesRef}
                    className="meeting-notes"
                    aria-label="Meeting notes"
                    value={meetingNotes}
                    onChange={(event) => setMeetingNotes(event.target.value)}
                    onSelect={capturePassage}
                    rows={10}
                    placeholder="Paste meeting notes here…"
                  />
                  {selectedPassage && <p className="meeting-selected-passage">Selected passage: “{selectedPassage}”</p>}
                </section>

                {selectedPassage && (
                  <form className="panel meeting-action-form" onSubmit={createAction}>
                    <div className="panel-header"><div><h3>Assign an action</h3><span className="muted">The selected passage stays linked to this action.</span></div></div>
                    <label>Action<input type="text" value={actionTitle} onChange={(event) => setActionTitle(event.target.value)} required /></label>
                    <div className="meeting-fields">
                      <label>Assignee<select value={assigneeId} onChange={(event) => setAssigneeId(event.target.value)} required>
                        {members.map((member) => <option key={member.id} value={member.id}>{member.name} · {member.title}</option>)}
                      </select></label>
                      <label>Due date<input type="date" value={dueDate} onChange={(event) => setDueDate(event.target.value)} required /></label>
                    </div>
                    <button type="submit" className="btn btn-primary" disabled={!actionTitle.trim() || !dueDate}>Assign action</button>
                  </form>
                )}

                <section className="panel meeting-board">
                  <div className="panel-header">
                    <div><h3>Action board</h3><span className="muted">{meetingActions.filter((action) => action.status === 'open').length} open · {meetingActions.filter((action) => action.status === 'completed').length} completed</span></div>
                    <select aria-label="Filter meeting actions" value={actionFilter} onChange={(event) => setActionFilter(event.target.value as ActionFilter)}>
                      <option value="all">All actions</option><option value="open">Open</option><option value="completed">Completed</option>
                    </select>
                  </div>
                  {visibleMeetingActions.length > 0 ? visibleMeetingActions.map((action) => renderAction(action, false)) : <p className="muted">No actions in this view.</p>}
                </section>
              </>
            ) : (
              <section className="panel meeting-empty"><h3>Create a meeting to get started</h3><p className="muted">Add a title and date, then paste your notes to assign action items.</p></section>
            )}
          </div>
        </div>
      ) : (
        <div className="meeting-main-column">
          <section className="panel meeting-board">
            <div className="panel-header">
              <div><h3>My Meeting Actions</h3><span className="muted">Assigned to {currentActor.name}</span></div>
              <span className="meeting-action-counts">{openMyActions.length} open · {completedMyActions.length} completed</span>
            </div>
            <h4 className="meeting-list-heading">Open</h4>
            {openMyActions.length ? openMyActions.map((action) => renderAction(action, true)) : <p className="muted">No open actions assigned to you.</p>}
            <h4 className="meeting-list-heading">Completed</h4>
            {completedMyActions.length ? completedMyActions.map((action) => renderAction(action, true)) : <p className="muted">No completed actions yet.</p>}
          </section>
        </div>
      )}
    </section>
  );
};
