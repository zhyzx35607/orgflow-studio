import React, { FormEvent, useEffect, useMemo, useState } from 'react';
import {
  CalendarDays,
  Check,
  ChevronLeft,
  ChevronRight,
  Clock3,
  Download,
  Plus,
  X,
} from 'lucide-react';
import { DepartmentNode, LeaveAvailability, LeaveRequest, WorkspaceMember } from '../types/domain';
import './LeaveCalendarView.css';

type LeaveDecision = 'approved' | 'declined';
type ViewTab = 'request' | 'mine' | 'inbox' | 'calendar' | 'availability';

interface LeaveRequestInput {
  employeeId: string;
  startDate: string;
  endDate: string;
  note: string;
}

interface LeaveDecisionInput {
  requestId: string;
  decision: LeaveDecision;
  managerId: string;
  decisionNote: string;
}

interface LeaveCancellationInput {
  requestId: string;
  employeeId: string;
}

interface LeaveCalendarViewProps {
  workspaceId: string;
  members: WorkspaceMember[];
  departments: DepartmentNode[];
  currentActor: WorkspaceMember;
  requests: LeaveRequest[];
  managers?: string[];
  onSubmit: (request: LeaveRequestInput) => Promise<void>;
  onDecide: (decision: LeaveDecisionInput) => Promise<void>;
  onCancel?: (cancellation: LeaveCancellationInput) => Promise<void>;
  onLoadAvailability?: (startDate: string, endDate: string) => Promise<LeaveAvailability[]>;
  onExportAvailability?: (startDate: string, endDate: string) => Promise<string>;
  onExport?: () => void;
}

const isoToday = () => {
  const now = new Date();
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')}`;
};

const monthStart = (date: Date) => new Date(date.getFullYear(), date.getMonth(), 1, 12);
const dateKey = (date: Date) =>
  `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(date.getDate()).padStart(2, '0')}`;

const formatDate = (isoDate: string) => {
  const [year, month, day] = isoDate.split('-').map(Number);
  return new Intl.DateTimeFormat('zh-CN', { month: 'long', day: 'numeric', year: 'numeric' })
    .format(new Date(year, month - 1, day, 12));
};

const dayCount = (start: string, end: string) => {
  const [sy, sm, sd] = start.split('-').map(Number);
  const [ey, em, ed] = end.split('-').map(Number);
  return Math.round((Date.UTC(ey, em - 1, ed) - Date.UTC(sy, sm - 1, sd)) / 86400000) + 1;
};

const escapeICalendarText = (value: string) => value
  .replace(/\\/g, '\\\\')
  .replace(/\r?\n/g, '\\n')
  .replace(/,/g, '\\,')
  .replace(/;/g, '\\;');

const addOneDay = (isoDate: string) => {
  const [year, month, day] = isoDate.split('-').map(Number);
  const next = new Date(Date.UTC(year, month - 1, day + 1));
  return `${next.getUTCFullYear()}-${String(next.getUTCMonth() + 1).padStart(2, '0')}-${String(next.getUTCDate()).padStart(2, '0')}`;
};

const addDays = (isoDate: string, count: number) => {
  const [year, month, day] = isoDate.split('-').map(Number);
  const next = new Date(Date.UTC(year, month - 1, day + count));
  return `${next.getUTCFullYear()}-${String(next.getUTCMonth() + 1).padStart(2, '0')}-${String(next.getUTCDate()).padStart(2, '0')}`;
};

const statusText: Record<LeaveRequest['status'], string> = {
  pending: '待审批',
  approved: '已批准',
  declined: '已拒绝',
  cancelled: '已取消',
};

export const LeaveCalendarView: React.FC<LeaveCalendarViewProps> = ({
  workspaceId,
  members,
  departments,
  currentActor,
  requests,
  managers = [],
  onSubmit,
  onDecide,
  onCancel,
  onLoadAvailability,
  onExportAvailability,
  onExport,
}) => {
  const [tab, setTab] = useState<ViewTab>('request');
  const [startDate, setStartDate] = useState(isoToday());
  const [endDate, setEndDate] = useState(isoToday());
  const [note, setNote] = useState('');
  const [availabilityStartDate, setAvailabilityStartDate] = useState(isoToday());
  const [availabilityEndDate, setAvailabilityEndDate] = useState(() => addDays(isoToday(), 13));
  const [availabilityRequests, setAvailabilityRequests] = useState<LeaveAvailability[]>([]);
  const [availabilityLoading, setAvailabilityLoading] = useState(false);
  const [decisionNotes, setDecisionNotes] = useState<Record<string, string>>({});
  const [busyId, setBusyId] = useState<string | null>(null);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [visibleMonth, setVisibleMonth] = useState(() => monthStart(new Date()));

  const isManager = managers.includes(currentActor.id);
  const workspaceMembers = useMemo(
    () => members.filter((member) => member.workspaceId === workspaceId),
    [members, workspaceId],
  );
  const workspaceRequests = useMemo(
    () => requests.filter((request) => request.workspaceId === workspaceId),
    [requests, workspaceId],
  );
  const myRequests = useMemo(
    () => workspaceRequests
      .filter((request) => request.employeeId === currentActor.id)
      .sort((a, b) => b.startDate.localeCompare(a.startDate)),
    [workspaceRequests, currentActor.id],
  );
  const pendingRequests = useMemo(
    () => workspaceRequests
      .filter((request) => request.status === 'pending')
      .sort((a, b) => a.startDate.localeCompare(b.startDate)),
    [workspaceRequests],
  );
  const approvedRequests = useMemo(
    () => workspaceRequests.filter((request) => request.status === 'approved'),
    [workspaceRequests],
  );
  const memberById = useMemo(
    () => new Map(workspaceMembers.map((member) => [member.id, member])),
    [workspaceMembers],
  );
  const departmentById = useMemo(
    () => new Map(departments.map((department) => [department.id, department.name])),
    [departments],
  );

  const calendarDays = useMemo(() => {
    const firstDay = monthStart(visibleMonth);
    const offset = firstDay.getDay();
    const dayCountInMonth = new Date(firstDay.getFullYear(), firstDay.getMonth() + 1, 0).getDate();
    const cells = Math.ceil((offset + dayCountInMonth) / 7) * 7;
    return Array.from({ length: cells }, (_, index) => {
      const date = new Date(firstDay.getFullYear(), firstDay.getMonth(), index - offset + 1, 12);
      const key = dateKey(date);
      return {
        key,
        date,
        inMonth: date.getMonth() === firstDay.getMonth(),
        requests: approvedRequests.filter((request) => request.startDate <= key && request.endDate >= key),
      };
    });
  }, [approvedRequests, visibleMonth]);

  useEffect(() => {
    if (tab !== 'availability') return undefined;
    if (availabilityEndDate < availabilityStartDate) {
      setAvailabilityRequests([]);
      setAvailabilityLoading(false);
      return undefined;
    }
    let current = true;
    setAvailabilityLoading(true);
    const loadAvailability = onLoadAvailability
      ? onLoadAvailability(availabilityStartDate, availabilityEndDate)
      : Promise.resolve(workspaceRequests
        .filter((request) => request.status === 'approved' &&
          request.startDate <= availabilityEndDate && request.endDate >= availabilityStartDate)
        .map((request) => ({
          ...request,
          overlapStartDate: request.startDate > availabilityStartDate ? request.startDate : availabilityStartDate,
          overlapEndDate: request.endDate < availabilityEndDate ? request.endDate : availabilityEndDate,
        })));
    loadAvailability
      .then((loadedRequests) => {
        if (current) setAvailabilityRequests(loadedRequests);
      })
      .catch((loadError) => {
        if (current) setError(loadError instanceof Error ? loadError.message : '无法加载团队可用情况。');
      })
      .finally(() => {
        if (current) setAvailabilityLoading(false);
      });
    return () => {
      current = false;
    };
  }, [tab, availabilityStartDate, availabilityEndDate, onLoadAvailability, workspaceRequests]);

  const availabilityDays = useMemo(() => {
    if (availabilityEndDate < availabilityStartDate) return [];
    const days = [];
    for (let day = availabilityStartDate; day <= availabilityEndDate; day = addOneDay(day)) {
      const requestsForDay = availabilityRequests.filter((request) =>
        request.startDate <= day && request.endDate >= day,
      );
      const awayMemberIds = new Set(requestsForDay.map((request) => request.employeeId));
      days.push({
        key: day,
        awayMembers: [...awayMemberIds]
          .map((memberId) => memberById.get(memberId))
          .filter((member): member is WorkspaceMember => Boolean(member)),
        availableCount: Math.max(workspaceMembers.length - awayMemberIds.size, 0),
      });
    }
    return days;
  }, [availabilityRequests, availabilityStartDate, availabilityEndDate, memberById, workspaceMembers.length]);

  const availabilityRows = useMemo(() => availabilityRequests.map((request) => ({
    request,
    employeeName: request.employeeName || memberById.get(request.employeeId)?.name || '团队成员',
    overlapStartDate: request.overlapStartDate || (request.startDate > availabilityStartDate ? request.startDate : availabilityStartDate),
    overlapEndDate: request.overlapEndDate || (request.endDate < availabilityEndDate ? request.endDate : availabilityEndDate),
  })), [availabilityRequests, availabilityStartDate, availabilityEndDate, memberById]);

  const changeTab = (nextTab: ViewTab) => {
    setTab(nextTab);
    setError('');
    setNotice('');
  };

  const submitRequest = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setError('');
    setNotice('');
    if (endDate < startDate) {
      setError('结束日期不能早于开始日期。');
      return;
    }
    setBusyId('new-request');
    try {
      await onSubmit({ employeeId: currentActor.id, startDate, endDate, note: note.trim() });
      setNote('');
      setStartDate(isoToday());
      setEndDate(isoToday());
      setNotice('申请已提交。你可以在「我的申请」中查看进度。');
      setTab('mine');
    } catch (submitError) {
      setError(submitError instanceof Error ? submitError.message : '提交申请失败，请重试。');
    } finally {
      setBusyId(null);
    }
  };

  const cancelRequest = async (request: LeaveRequest) => {
    setError('');
    setNotice('');
    setBusyId(request.id);
    try {
      if (!onCancel) return;
      await onCancel({ requestId: request.id, employeeId: currentActor.id });
      setNotice('申请已取消。');
    } catch (cancelError) {
      setError(cancelError instanceof Error ? cancelError.message : '无法取消申请，请重试。');
    } finally {
      setBusyId(null);
    }
  };

  const decide = async (requestId: string, decision: LeaveDecision) => {
    const decisionNote = (decisionNotes[requestId] ?? '').trim();
    if (!decisionNote) {
      setError('请填写员工可见的决定说明。');
      return;
    }
    setError('');
    setNotice('');
    setBusyId(requestId);
    try {
      await onDecide({ requestId, decision, managerId: currentActor.id, decisionNote });
      setDecisionNotes((current) => ({ ...current, [requestId]: '' }));
      setNotice(decision === 'approved' ? '申请已批准。' : '申请已拒绝。');
    } catch (decisionError) {
      setError(decisionError instanceof Error ? decisionError.message : '无法保存审批决定，请重试。');
    } finally {
      setBusyId(null);
    }
  };

  const nav = [
    { id: 'request' as const, label: '新建申请', ariaLabel: 'New request', count: undefined },
    { id: 'mine' as const, label: '我的申请', ariaLabel: 'My requests', count: myRequests.length },
    ...(isManager ? [{ id: 'inbox' as const, label: '经理收件箱', ariaLabel: 'Manager inbox', count: pendingRequests.length }] : []),
    { id: 'calendar' as const, label: '团队日历', ariaLabel: 'Team calendar', count: undefined },
    { id: 'availability' as const, label: '日期可用情况', ariaLabel: 'Date range availability', count: undefined },
  ];

  const exportCalendar = () => {
    const stamp = new Date().toISOString().replace(/[-:]/g, '').replace(/\.\d{3}/, '');
    const events = approvedRequests.map((request) => {
      const employeeName = request.employeeName || memberById.get(request.employeeId)?.name || '团队成员';
      return [
        'BEGIN:VEVENT',
        `UID:${request.id}@orgflow-studio`,
        `DTSTAMP:${stamp}`,
        `DTSTART;VALUE=DATE:${request.startDate.replace(/-/g, '')}`,
        `DTEND;VALUE=DATE:${addOneDay(request.endDate).replace(/-/g, '')}`,
        `SUMMARY:${escapeICalendarText(`${employeeName} 休假`)}`,
        'END:VEVENT',
      ].filter(Boolean).join('\r\n');
    });
    const content = ['BEGIN:VCALENDAR', 'VERSION:2.0', 'PRODID:-//OrgFlow Studio//Team Leave//EN', 'CALSCALE:GREGORIAN', ...events, 'END:VCALENDAR', ''].join('\r\n');
    const file = new Blob([content], { type: 'text/calendar;charset=utf-8' });
    const url = URL.createObjectURL(file);
    const revokeObjectURL = URL.revokeObjectURL?.bind(URL);
    const link = document.createElement('a');
    link.href = url;
    link.download = 'team-leave.ics';
    link.click();
    if (revokeObjectURL) window.setTimeout(() => revokeObjectURL(url), 1000);
    onExport?.();
  };

  const exportAvailability = async () => {
    if (availabilityEndDate < availabilityStartDate) {
      setError('结束日期不能早于开始日期。');
      return;
    }
    setError('');
    setNotice('');
    setBusyId('availability-export');
    try {
      const csv = onExportAvailability
        ? await onExportAvailability(availabilityStartDate, availabilityEndDate)
        : [
          'employee_name,department_id,start_date,end_date,overlap_start_date,overlap_end_date,status',
          ...availabilityRows.map(({ request, overlapStartDate, overlapEndDate }) => [
            request.employeeName,
            request.departmentId,
            request.startDate,
            request.endDate,
            overlapStartDate,
            overlapEndDate,
            request.status,
          ].map((value) => `"${value.replace(/"/g, '""')}"`).join(',')),
        ].join('\r\n');
      const file = new Blob([`\uFEFF${csv}`], { type: 'text/csv;charset=utf-8' });
      const url = URL.createObjectURL(file);
      const link = document.createElement('a');
      link.href = url;
      link.download = `team-availability-${availabilityStartDate}-${availabilityEndDate}.csv`;
      link.click();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
      setNotice('团队可用情况 CSV 已导出。');
    } catch (exportError) {
      setError(exportError instanceof Error ? exportError.message : '无法导出 CSV，请重试。');
    } finally {
      setBusyId(null);
    }
  };

  return (
    <section className="leave-page" aria-label="请假与团队日历">
      <header className="leave-page-header">
        <div>
          <p className="leave-eyebrow">团队协作</p>
          <h2>请假与团队日历</h2>
          <p className="leave-subtitle">提交休假申请、跟进审批，并查看团队已批准的休假安排。</p>
        </div>
        <button className="btn btn-outline leave-export" type="button" aria-label="Export team calendar" onClick={exportCalendar}>
          <Download size={15} /> 导出 iCalendar
        </button>
      </header>

      <nav className="leave-tabs" aria-label="请假功能">
        {nav.map((item) => (
          <button
            key={item.id}
            type="button"
            className={tab === item.id ? 'active' : ''}
            aria-label={item.ariaLabel}
            aria-current={tab === item.id ? 'page' : undefined}
            onClick={() => changeTab(item.id)}
          >
            {item.label}
            {item.count !== undefined && <span className="leave-tab-count">{item.count}</span>}
          </button>
        ))}
      </nav>

      {error && <p className="leave-message leave-error" role="alert">{error}</p>}
      {notice && <p className="leave-message leave-success" role="status">{notice}</p>}

      {tab === 'request' && (
        <div className="leave-content leave-form-layout">
          <form className="panel leave-form-panel" onSubmit={submitRequest}>
            <div className="panel-header">
              <div>
                <h3><Plus size={17} /> 新建休假申请</h3>
                <span className="muted">申请人：{currentActor.name} · {departmentById.get(currentActor.departmentId) ?? currentActor.title}</span>
              </div>
            </div>
            <div className="leave-fields">
              <label>
                <span>开始日期</span>
                <input
                  aria-label="Start date"
                  type="date"
                  required
                  value={startDate}
                  onChange={(event) => setStartDate(event.target.value)}
                />
              </label>
              <label>
                <span>结束日期</span>
                <input
                  aria-label="End date"
                  type="date"
                  required
                  min={startDate}
                  value={endDate}
                  onChange={(event) => setEndDate(event.target.value)}
                />
              </label>
              <label className="leave-note-field">
                <span>备注 <small>（选填）</small></span>
                <textarea
                  aria-label="Note"
                  rows={4}
                  maxLength={500}
                  value={note}
                  onChange={(event) => setNote(event.target.value)}
                  placeholder="简单说明休假安排，便于经理协调工作"
                />
              </label>
            </div>
            <p className="leave-hint">共 {dayCount(startDate, endDate)} 个自然日，开始和结束日期均计入申请。</p>
            <div className="leave-form-actions">
              <button className="btn btn-primary" type="submit" disabled={busyId === 'new-request'}>
                <CalendarDays size={15} /> {busyId === 'new-request' ? '正在提交…' : '提交申请'}
              </button>
            </div>
          </form>
          <aside className="leave-side-note">
            <div className="leave-side-icon"><Clock3 size={18} /></div>
            <h3>申请流程</h3>
            <p>提交后，经理会在收件箱中审批。决定和说明会显示在你的申请记录里。</p>
            <button type="button" className="leave-inline-link" onClick={() => changeTab('mine')}>
              查看我的申请 <ChevronRight size={14} />
            </button>
          </aside>
        </div>
      )}

      {tab === 'mine' && (
        <section className="panel leave-list-panel" aria-labelledby="leave-mine-heading">
          <div className="panel-header">
            <div>
              <h3 id="leave-mine-heading">我的申请</h3>
              <span className="muted">查看状态及经理给你的决定说明。</span>
            </div>
          </div>
          {myRequests.length === 0 ? (
            <div className="leave-empty"><CalendarDays size={22} /><p>还没有休假申请。</p><button type="button" className="leave-inline-link" onClick={() => changeTab('request')}>提交第一条申请 <ChevronRight size={14} /></button></div>
          ) : (
            <div className="leave-request-list">
              {myRequests.map((request) => (
                <article className="leave-request-row" key={request.id}>
                  <div className="leave-request-date">
                    <strong>{formatDate(request.startDate)}</strong>
                    {request.endDate !== request.startDate && <span>至 {formatDate(request.endDate)}</span>}
                    <small>{dayCount(request.startDate, request.endDate)} 个自然日</small>
                  </div>
                  <div className="leave-request-detail">
                    {request.note && <p className="leave-request-note">{request.note}</p>}
                    {request.managerName && <span className="muted">审批人：{request.managerName}</span>}
                    {request.decisionNote && (
                      <p className="leave-decision-note"><strong>经理说明：</strong>{request.decisionNote}</p>
                    )}
                  </div>
                  <div className="leave-request-actions">
                    <span className={`leave-status leave-status-${request.status}`}>{statusText[request.status]}</span>
                    {onCancel && (request.status === 'pending' || request.status === 'approved') && (
                      <button
                        type="button"
                        className="btn btn-outline leave-cancel-button"
                        disabled={busyId === request.id}
                        onClick={() => void cancelRequest(request)}
                      >
                        {busyId === request.id ? '处理中…' : request.status === 'approved' ? '取消休假' : '撤回申请'}
                      </button>
                    )}
                  </div>
                </article>
              ))}
            </div>
          )}
        </section>
      )}

      {tab === 'inbox' && isManager && (
        <section className="panel leave-list-panel" aria-labelledby="leave-inbox-heading">
          <div className="panel-header">
            <div>
              <h3 id="leave-inbox-heading">经理收件箱</h3>
              <span className="muted">审批团队成员的休假申请。决定说明会展示给员工。</span>
            </div>
            <span className="leave-inbox-count">{pendingRequests.length} 条待处理</span>
          </div>
          {pendingRequests.length === 0 ? (
            <div className="leave-empty"><Check size={22} /><p>收件箱已清空，没有待处理申请。</p></div>
          ) : (
            <div className="leave-inbox-list">
              {pendingRequests.map((request) => {
                const employee = memberById.get(request.employeeId);
                const decisionNote = decisionNotes[request.id] ?? '';
                const busy = busyId === request.id;
                return (
                  <article className="leave-inbox-card" key={request.id}>
                    <div className="leave-inbox-card-header">
                      <div>
                        <h4>{request.employeeName || employee?.name || '团队成员'}</h4>
                        <span className="muted">{employee ? `${employee.title} · ${departmentById.get(employee.departmentId) ?? ''}` : ''}</span>
                      </div>
                      <span className="leave-status leave-status-pending">待审批</span>
                    </div>
                    <div className="leave-inbox-dates">
                      <CalendarDays size={15} />
                      <strong>{formatDate(request.startDate)}</strong>
                      {request.endDate !== request.startDate && <span>至 {formatDate(request.endDate)}</span>}
                      <span className="muted">· {dayCount(request.startDate, request.endDate)} 天</span>
                    </div>
                    {request.note && <p className="leave-employee-note">“{request.note}”</p>}
                    <label className="leave-decision-field">
                      <span>给员工的决定说明 <small>（必填）</small></span>
                      <textarea
                        aria-label="Decision note"
                        rows={2}
                        maxLength={500}
                        value={decisionNote}
                        onChange={(event) => setDecisionNotes((current) => ({ ...current, [request.id]: event.target.value }))}
                        placeholder="说明审批决定或需要协调的安排"
                      />
                    </label>
                    <div className="leave-decision-actions">
                      <button type="button" className="btn btn-primary" disabled={busy || !decisionNote.trim()} onClick={() => void decide(request.id, 'approved')}>
                        <Check size={14} /> 批准
                      </button>
                      <button type="button" className="btn btn-danger" disabled={busy || !decisionNote.trim()} onClick={() => void decide(request.id, 'declined')}>
                        <X size={14} /> 拒绝
                      </button>
                    </div>
                  </article>
                );
              })}
            </div>
          )}
        </section>
      )}

      {tab === 'calendar' && (
        <section className="panel leave-calendar-panel" aria-labelledby="leave-calendar-heading">
          <div className="panel-header leave-calendar-header">
            <div>
              <h3 id="leave-calendar-heading">团队日历</h3>
              <span className="muted">仅显示已批准申请；休假日期包含开始日和结束日。</span>
            </div>
            <div className="leave-month-controls">
              <button type="button" className="leave-calendar-arrow" aria-label="上个月" onClick={() => setVisibleMonth((date) => new Date(date.getFullYear(), date.getMonth() - 1, 1, 12))}><ChevronLeft size={17} /></button>
              <strong>{new Intl.DateTimeFormat('zh-CN', { year: 'numeric', month: 'long' }).format(visibleMonth)}</strong>
              <button type="button" className="leave-calendar-arrow" aria-label="下个月" onClick={() => setVisibleMonth((date) => new Date(date.getFullYear(), date.getMonth() + 1, 1, 12))}><ChevronRight size={17} /></button>
            </div>
          </div>
          <div className="leave-calendar-grid" role="grid" aria-labelledby="leave-calendar-heading">
            {['日', '一', '二', '三', '四', '五', '六'].map((label) => <div className="leave-weekday" role="columnheader" key={label}>{label}</div>)}
            {calendarDays.map((day) => (
              <div className={`leave-calendar-day ${day.inMonth ? '' : 'outside-month'} ${day.key === isoToday() ? 'today' : ''}`} role="gridcell" key={day.key} aria-label={`${formatDate(day.key)}，${day.requests.length} 条已批准休假`}>
                <span className="leave-day-number">{day.date.getDate()}</span>
                {day.requests.slice(0, 2).map((request) => (
                  <span className="leave-calendar-event" key={request.id} title={`${request.employeeName || memberById.get(request.employeeId)?.name || '团队成员'} · ${request.startDate} 至 ${request.endDate}`}>
                    {request.employeeName || memberById.get(request.employeeId)?.name || '团队成员'} · 已批准
                  </span>
                ))}
                {day.requests.length > 2 && <span className="leave-calendar-more">+{day.requests.length - 2} 更多</span>}
              </div>
            ))}
          </div>
          <div className="leave-calendar-legend"><span className="leave-calendar-dot" /> 已批准休假 <span className="muted">· 共 {approvedRequests.length} 条申请</span></div>
        </section>
      )}

      {tab === 'availability' && (
        <section className="panel leave-list-panel" aria-labelledby="leave-availability-heading">
          <div className="panel-header leave-availability-header">
            <div>
              <h3 id="leave-availability-heading">团队日期可用情况</h3>
              <span className="muted">按所选日期查看团队成员及已批准的休假安排。</span>
            </div>
            <button
              type="button"
              className="btn btn-outline leave-export"
              aria-label="Export availability CSV"
              disabled={busyId === 'availability-export' || availabilityEndDate < availabilityStartDate}
              onClick={() => void exportAvailability()}
            >
              <Download size={15} /> {busyId === 'availability-export' ? '正在导出…' : '导出可用情况 CSV'}
            </button>
          </div>
          <div className="leave-availability-controls">
            <label>
              <span>Availability start date</span>
              <input
                aria-label="Availability start date"
                type="date"
                required
                value={availabilityStartDate}
                onChange={(event) => setAvailabilityStartDate(event.target.value)}
              />
            </label>
            <label>
              <span>Availability end date</span>
              <input
                aria-label="Availability end date"
                type="date"
                required
                min={availabilityStartDate}
                value={availabilityEndDate}
                onChange={(event) => setAvailabilityEndDate(event.target.value)}
              />
            </label>
          </div>
          {availabilityLoading ? (
            <p className="leave-hint">正在加载团队安排…</p>
          ) : (
            <>
              <div className="leave-availability-days" aria-live="polite">
                {availabilityDays.map((day) => (
                  <article className="leave-availability-day" key={day.key}>
                    <div className="leave-availability-date">
                      <strong>{formatDate(day.key)}</strong>
                      <span>{day.availableCount} / {workspaceMembers.length} 人可用</span>
                    </div>
                    <p>
                      {day.awayMembers.length > 0
                        ? `已批准休假：${day.awayMembers.map((member) => member.name).join('、')}`
                        : '全部成员可用'}
                    </p>
                  </article>
                ))}
              </div>
              <div className="leave-availability-overlaps">
                <h4>所选期间内的已批准休假</h4>
                {availabilityRows.length === 0 ? (
                  <p className="leave-hint">所选日期内没有已批准的休假安排。</p>
                ) : (
                  <div className="leave-availability-table-wrap">
                    <table className="leave-availability-table">
                      <thead>
                        <tr>
                          <th>成员</th>
                          <th>申请日期</th>
                          <th>与所选期间重叠</th>
                          <th>状态</th>
                        </tr>
                      </thead>
                      <tbody>
                        {availabilityRows.map(({ request, employeeName, overlapStartDate, overlapEndDate }) => (
                          <tr key={request.id}>
                            <td>{employeeName}</td>
                            <td>{formatDate(request.startDate)} 至 {formatDate(request.endDate)}</td>
                            <td>{formatDate(overlapStartDate)} 至 {formatDate(overlapEndDate)}</td>
                            <td><span className="leave-status leave-status-approved">已批准</span></td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>
            </>
          )}
        </section>
      )}
    </section>
  );
};
