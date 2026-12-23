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
import { DepartmentNode, LeaveAvailability, LeaveDayPart, LeaveRequest, WorkspaceMember } from '../types/domain';
import './LeaveCalendarView.css';

type LeaveDecision = 'approved' | 'declined';
type ViewTab = 'request' | 'mine' | 'inbox' | 'calendar' | 'availability';

interface LeaveRequestInput {
  employeeId: string;
  startDate: string;
  endDate: string;
  dayPart?: LeaveDayPart;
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
  canViewAllPending?: boolean;
  initialTab?: ViewTab;
  onSubmit: (request: LeaveRequestInput) => Promise<void>;
  onDecide: (decision: LeaveDecisionInput) => Promise<void>;
  onCancel?: (cancellation: LeaveCancellationInput) => Promise<void>;
  onLoadAvailability?: (startDate: string, endDate: string) => Promise<LeaveAvailability[]>;
  onExportAvailability?: (startDate: string, endDate: string) => Promise<string>;
  onExportCalendar?: (startDate: string, endDate: string, departmentId?: string) => Promise<string>;
  onExport?: () => void;
}

const isoToday = () => {
  const now = new Date();
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')}`;
};

const isValidIsoDate = (value: string) => {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) return false;
  const [year, month, day] = value.split('-').map(Number);
  const date = new Date(0);
  date.setUTCHours(0, 0, 0, 0);
  date.setUTCFullYear(year, month - 1, day);
  return date.getUTCFullYear() === year && date.getUTCMonth() === month - 1 && date.getUTCDate() === day;
};

const monthStart = (date: Date) => new Date(date.getFullYear(), date.getMonth(), 1, 12);
const monthForDate = (isoDate: string) => {
  const [year, month] = isoDate.split('-').map(Number);
  return new Date(year, month - 1, 1, 12);
};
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

const monthEnd = (date: Date) => dateKey(new Date(date.getFullYear(), date.getMonth() + 1, 0, 12));

const dayPartText = (dayPart?: LeaveDayPart) => {
  if (dayPart === 'am') return '上午半天';
  if (dayPart === 'pm') return '下午半天';
  return '全天';
};

const requestDurationText = (request: LeaveRequest) => {
  if (request.durationDays === 0.5 || (request.dayPart && request.dayPart !== 'full')) return '半天';
  if (request.durationDays !== undefined) return `${request.durationDays} 天`;
  return `${dayCount(request.startDate, request.endDate)} 个自然日`;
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
  canViewAllPending = false,
  initialTab,
  onSubmit,
  onDecide,
  onCancel,
  onLoadAvailability,
  onExportAvailability,
  onExportCalendar,
  onExport,
}) => {
  const [tab, setTab] = useState<ViewTab>(() =>
    initialTab === 'inbox' && managers.includes(currentActor.id) ? 'inbox' : 'request',
  );
  const [startDate, setStartDate] = useState(isoToday());
  const [endDate, setEndDate] = useState(isoToday());
  const [dayPart, setDayPart] = useState<LeaveDayPart>('full');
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
  const [calendarDepartmentId, setCalendarDepartmentId] = useState('all');
  const [calendarStartDate, setCalendarStartDate] = useState('');
  const [calendarEndDate, setCalendarEndDate] = useState('');
  const [inboxEmployeeId, setInboxEmployeeId] = useState('all');
  const [inboxDepartmentId, setInboxDepartmentId] = useState('all');
  const [inboxStartDate, setInboxStartDate] = useState('');
  const [inboxEndDate, setInboxEndDate] = useState('');
  const [selectedCalendarRequest, setSelectedCalendarRequest] = useState<LeaveRequest | null>(null);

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
  const calendarPendingRequests = useMemo(
    () => workspaceRequests.filter((request) => request.status === 'pending' &&
      (canViewAllPending || !request.assignedManagerId || request.assignedManagerId === currentActor.id || !isManager)),
    [canViewAllPending, workspaceRequests, currentActor.id, isManager],
  );
  const approvedRequests = useMemo(
    () => workspaceRequests.filter((request) => request.status === 'approved'),
    [workspaceRequests],
  );
  const memberById = useMemo(
    () => new Map(workspaceMembers.map((member) => [member.id, member])),
    [workspaceMembers],
  );
  const pendingRequests = useMemo(
    () => workspaceRequests
      .filter((request) => {
        if (request.status !== 'pending') return false;
        const assignedManagerId = request.assignedManagerId || memberById.get(request.employeeId)?.managerId;
        return canViewAllPending || !assignedManagerId || assignedManagerId === currentActor.id;
      })
      .sort((a, b) => a.startDate.localeCompare(b.startDate)),
    [canViewAllPending, workspaceRequests, memberById, currentActor.id],
  );
  const departmentById = useMemo(
    () => new Map(departments.map((department) => [department.id, department.name])),
    [departments],
  );
  const workspaceDepartments = useMemo(
    () => departments.filter((department) => department.workspaceId === workspaceId),
    [departments, workspaceId],
  );
  const workspaceDepartmentIds = useMemo(
    () => new Set(workspaceDepartments.map((department) => department.id)),
    [workspaceDepartments],
  );
  const effectiveDepartmentByRequestId = useMemo(
    () => new Map(workspaceRequests.map((request) => [
      request.id,
      workspaceDepartmentIds.has(request.departmentId)
        ? request.departmentId
        : memberById.get(request.employeeId)?.departmentId,
    ])),
    [memberById, workspaceDepartmentIds, workspaceRequests],
  );

  const inboxStartDateError = inboxStartDate && !isValidIsoDate(inboxStartDate)
    ? '开始日期格式无效，请使用 YYYY-MM-DD。'
    : '';
  const inboxEndDateError = inboxEndDate && !isValidIsoDate(inboxEndDate)
    ? '结束日期格式无效，请使用 YYYY-MM-DD。'
    : '';
  const inboxDateRangeError = !inboxStartDateError && !inboxEndDateError && inboxStartDate && inboxEndDate &&
    inboxEndDate < inboxStartDate
    ? '结束日期不能早于开始日期。'
    : '';
  const inboxFilterErrors = [inboxStartDateError, inboxEndDateError, inboxDateRangeError].filter(Boolean);
  const filteredPendingRequests = useMemo(() => {
    if (inboxFilterErrors.length > 0) return [];
    return pendingRequests.filter((request) => {
      const effectiveDepartmentId = effectiveDepartmentByRequestId.get(request.id);
      return (inboxEmployeeId === 'all' || request.employeeId === inboxEmployeeId) &&
        (inboxDepartmentId === 'all' || effectiveDepartmentId === inboxDepartmentId) &&
        (!inboxStartDate || request.endDate >= inboxStartDate) &&
        (!inboxEndDate || request.startDate <= inboxEndDate);
    });
  }, [
    effectiveDepartmentByRequestId,
    inboxDepartmentId,
    inboxEmployeeId,
    inboxEndDate,
    inboxFilterErrors.length,
    inboxStartDate,
    pendingRequests,
  ]);
  const inboxEmployeeOptions = useMemo(
    () => pendingRequests
      .map((request) => memberById.get(request.employeeId))
      .filter((member): member is WorkspaceMember => Boolean(member))
      .filter((member, index, members) => members.findIndex((candidate) => candidate.id === member.id) === index)
      .sort((a, b) => a.name.localeCompare(b.name, 'zh-CN')),
    [memberById, pendingRequests],
  );
  const inboxHasFilters = inboxEmployeeId !== 'all' || inboxDepartmentId !== 'all' || Boolean(inboxStartDate) || Boolean(inboxEndDate);
  const inboxEmptyMessage = inboxFilterErrors.length > 0
    ? '请先修正日期筛选条件。'
    : pendingRequests.length === 0
      ? '目前没有你有权审批的待处理申请。'
      : inboxHasFilters
        ? '没有符合当前筛选条件的待审批申请。'
        : '目前没有待审批申请。';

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
        requests: approvedRequests.filter((request) => request.startDate <= key && request.endDate >= key &&
          (!calendarStartDate || key >= calendarStartDate) && (!calendarEndDate || key <= calendarEndDate) &&
          (calendarDepartmentId === 'all' || request.departmentId === calendarDepartmentId)),
        pending: calendarPendingRequests.filter((request) => request.startDate <= key && request.endDate >= key &&
          (!calendarStartDate || key >= calendarStartDate) && (!calendarEndDate || key <= calendarEndDate) &&
          (calendarDepartmentId === 'all' || request.departmentId === calendarDepartmentId)),
      };
    });
  }, [approvedRequests, calendarPendingRequests, calendarDepartmentId, calendarEndDate, calendarStartDate, visibleMonth]);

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
      const fullDayMemberIds = new Set(requestsForDay
        .filter((request) => !request.dayPart || request.dayPart === 'full' || request.startDate !== request.endDate)
        .map((request) => request.employeeId));
      const partialAway = requestsForDay.filter((request) =>
        (request.dayPart === 'am' || request.dayPart === 'pm') && !fullDayMemberIds.has(request.employeeId),
      );
      days.push({
        key: day,
        awayRequests: requestsForDay,
        fullDayAvailableCount: Math.max(workspaceMembers.length - awayMemberIds.size, 0),
        partialAwayCount: new Set(partialAway.map((request) => request.employeeId)).size,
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

  const inboxRows = useMemo(() => filteredPendingRequests.map((request) => {
    const overlappingApproved = request.overlappingApproved ?? approvedRequests
      .filter((approved) => {
        const sameTeam = effectiveDepartmentByRequestId.get(approved.id) === effectiveDepartmentByRequestId.get(request.id);
        const dateOverlaps = approved.startDate <= request.endDate && approved.endDate >= request.startDate;
        const bothHalfDay = request.dayPart && request.dayPart !== 'full' &&
          approved.dayPart && approved.dayPart !== 'full';
        return sameTeam && dateOverlaps && (!bothHalfDay || request.dayPart === approved.dayPart);
      })
      .map((approved) => ({
        ...approved,
        overlapStartDate: approved.startDate > request.startDate ? approved.startDate : request.startDate,
        overlapEndDate: approved.endDate < request.endDate ? approved.endDate : request.endDate,
      }));
    return { request, overlappingApproved };
  }), [approvedRequests, effectiveDepartmentByRequestId, filteredPendingRequests]);

  const changeTab = (nextTab: ViewTab) => {
    setTab(nextTab);
    setSelectedCalendarRequest(null);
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
      await onSubmit({
        employeeId: currentActor.id,
        startDate,
        endDate: dayPart === 'full' ? endDate : startDate,
        ...(dayPart === 'full' ? {} : { dayPart }),
        note: note.trim(),
      });
      setNote('');
      setStartDate(isoToday());
      setEndDate(isoToday());
      setDayPart('full');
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
    ...(isManager ? [{ id: 'inbox' as const, label: '经理收件箱', ariaLabel: 'Manager inbox', count: filteredPendingRequests.length }] : []),
    { id: 'calendar' as const, label: '团队日历', ariaLabel: 'Team calendar', count: undefined },
    { id: 'availability' as const, label: '日期可用情况', ariaLabel: 'Date range availability', count: undefined },
  ];

  const exportCalendar = async () => {
    const start = dateKey(monthStart(visibleMonth));
    const end = monthEnd(visibleMonth);
    setError('');
    setNotice('');
    setBusyId('calendar-export');
    try {
      const serverCalendar = onExportCalendar
        ? await onExportCalendar(start, end, calendarDepartmentId === 'all' ? undefined : calendarDepartmentId)
        : null;
      if (serverCalendar !== null) {
        downloadCalendar(serverCalendar);
        setNotice('当前月份的已批准休假 iCalendar 已导出。');
        onExport?.();
        return;
      }
    const stamp = new Date().toISOString().replace(/[-:]/g, '').replace(/\.\d{3}/, '');
    const events = approvedRequests.filter((request) => request.startDate <= end && request.endDate >= start &&
      (calendarDepartmentId === 'all' || request.departmentId === calendarDepartmentId)).map((request) => {
      const employeeName = request.employeeName || memberById.get(request.employeeId)?.name || '团队成员';
      const startDay = request.startDate.replace(/-/g, '');
      const endDay = addOneDay(request.endDate).replace(/-/g, '');
      const partProperty = request.dayPart === 'am' ? 'X-ORGFlow-DAYPART:AM' :
        request.dayPart === 'pm' ? 'X-ORGFlow-DAYPART:PM' : null;
      const summary = request.dayPart && request.dayPart !== 'full'
        ? `${employeeName} ${dayPartText(request.dayPart)}休假`
        : `${employeeName} 休假`;
      return [
        'BEGIN:VEVENT',
        `UID:${request.id}@orgflow-studio`,
        `DTSTAMP:${stamp}`,
        `DTSTART;VALUE=DATE:${startDay}`,
        `DTEND;VALUE=DATE:${endDay}`,
        partProperty,
        `SUMMARY:${escapeICalendarText(summary)}`,
        'END:VEVENT',
      ].filter(Boolean).join('\r\n');
    });
    const content = ['BEGIN:VCALENDAR', 'VERSION:2.0', 'PRODID:-//OrgFlow Studio//Team Leave//EN', 'CALSCALE:GREGORIAN', ...events, 'END:VCALENDAR', ''].join('\r\n');
    downloadCalendar(content);
    setNotice('当前月份的已批准休假 iCalendar 已导出。');
    onExport?.();
    } catch (exportError) {
      setError(exportError instanceof Error ? exportError.message : '无法导出 iCalendar，请重试。');
    } finally {
      setBusyId(null);
    }
  };

  const downloadCalendar = (content: string) => {
    const file = new Blob([content], { type: 'text/calendar;charset=utf-8' });
    const url = URL.createObjectURL(file);
    const revokeObjectURL = URL.revokeObjectURL?.bind(URL);
    const link = document.createElement('a');
    link.href = url;
    link.download = 'team-leave.ics';
    link.click();
    if (revokeObjectURL) window.setTimeout(() => revokeObjectURL(url), 1000);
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
      const revokeObjectURL = URL.revokeObjectURL?.bind(URL);
      const link = document.createElement('a');
      link.href = url;
      link.download = `team-availability-${availabilityStartDate}-${availabilityEndDate}.csv`;
      link.click();
      if (revokeObjectURL) window.setTimeout(() => revokeObjectURL(url), 1000);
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
        <button className="btn btn-outline leave-export" type="button" aria-label="Export team calendar" disabled={busyId === 'calendar-export'} onClick={() => void exportCalendar()}>
          <Download size={15} /> {busyId === 'calendar-export' ? '正在导出…' : '导出 iCalendar'}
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
                <span>{dayPart === 'full' ? '开始日期' : '日期'}</span>
                <input
                  aria-label="Start date"
                  type="date"
                  required
                  value={startDate}
                  onChange={(event) => {
                    setStartDate(event.target.value);
                    if (dayPart !== 'full') setEndDate(event.target.value);
                    else if (event.target.value > endDate) setEndDate(event.target.value);
                  }}
                />
              </label>
              <label>
                <span>休假时段</span>
                <select
                  aria-label="Leave duration"
                  value={dayPart}
                  onChange={(event) => {
                    const nextDayPart = event.target.value as LeaveDayPart;
                    setDayPart(nextDayPart);
                    if (nextDayPart !== 'full') setEndDate(startDate);
                  }}
                >
                  <option value="full">Full day</option>
                  <option value="am">Morning half-day</option>
                  <option value="pm">Afternoon half-day</option>
                </select>
              </label>
              {dayPart === 'full' && (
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
              )}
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
            <p className="leave-hint">
              {dayPart === 'full'
                ? `共 ${dayCount(startDate, endDate)} 个自然日，开始和结束日期均计入申请。`
                : `${dayPartText(dayPart)}，申请日期为 ${formatDate(startDate)}。`}
            </p>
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
                    <small>{requestDurationText(request)} · {dayPartText(request.dayPart)}</small>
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
            <span className="leave-inbox-count">{filteredPendingRequests.length} 条待处理</span>
          </div>
          <div className="leave-inbox-filters">
            <label className="leave-inbox-filter">
              <span>员工</span>
              <select
                aria-label="Filter inbox employee"
                value={inboxEmployeeId}
                onChange={(event) => setInboxEmployeeId(event.target.value)}
              >
                <option value="all">所有员工</option>
                {inboxEmployeeOptions.map((member) => (
                  <option value={member.id} key={member.id} aria-label={member.name}>
                    {member.name} · {member.title}
                  </option>
                ))}
              </select>
            </label>
            <label className="leave-inbox-filter">
              <span>团队</span>
              <select
                aria-label="Filter inbox team"
                value={inboxDepartmentId}
                onChange={(event) => setInboxDepartmentId(event.target.value)}
              >
                <option value="all">所有团队</option>
                {workspaceDepartments.map((department) => (
                  <option value={department.id} key={department.id}>{department.name}</option>
                ))}
              </select>
            </label>
            <label className="leave-inbox-filter">
              <span>从</span>
              <input
                aria-label="收件箱开始日期"
                type="date"
                value={inboxStartDate}
                onChange={(event) => setInboxStartDate(event.target.value)}
              />
            </label>
            <label className="leave-inbox-filter">
              <span>至</span>
              <input
                aria-label="收件箱结束日期"
                type="date"
                value={inboxEndDate}
                onChange={(event) => setInboxEndDate(event.target.value)}
              />
            </label>
            <button
              type="button"
              className="leave-inbox-clear-filter"
              aria-label="清除收件箱筛选"
              disabled={inboxEmployeeId === 'all' && inboxDepartmentId === 'all' && !inboxStartDate && !inboxEndDate}
              onClick={() => {
                setInboxEmployeeId('all');
                setInboxDepartmentId('all');
                setInboxStartDate('');
                setInboxEndDate('');
              }}
            >
              清除筛选
            </button>
          </div>
          {inboxFilterErrors.length > 0 && (
            <div className="leave-inbox-filter-error" role="alert">
              {inboxFilterErrors.map((filterError) => <p key={filterError}>{filterError}</p>)}
            </div>
          )}
          {filteredPendingRequests.length === 0 ? (
            <div className="leave-empty"><Check size={22} /><p>{inboxEmptyMessage}</p></div>
          ) : (
            <div className="leave-inbox-list">
              {inboxRows.map(({ request, overlappingApproved }) => {
                const employee = memberById.get(request.employeeId);
                const decisionNote = decisionNotes[request.id] ?? '';
                const busy = busyId === request.id;
                return (
                  <article className="leave-inbox-card" key={request.id}>
                    <div className="leave-inbox-card-header">
                      <div>
                        <h4>{request.employeeName || employee?.name || '团队成员'}</h4>
                        <span className="muted">{employee ? `${employee.title} · ${departmentById.get(effectiveDepartmentByRequestId.get(request.id) ?? '') ?? ''}` : ''}</span>
                      </div>
                      <span className={`leave-status leave-status-${request.status}`}>{statusText[request.status]}</span>
                    </div>
                    <div className="leave-inbox-dates">
                      <CalendarDays size={15} />
                      <strong>{formatDate(request.startDate)}</strong>
                      {request.endDate !== request.startDate && <span>至 {formatDate(request.endDate)}</span>}
                      <span className="muted">· {requestDurationText(request)} · {dayPartText(request.dayPart)}</span>
                    </div>
                    {request.note && <p className="leave-employee-note">“{request.note}”</p>}
                    <div className="leave-overlap-preview" aria-label="Approved overlapping absences">
                      <strong>同团队已批准的重叠休假</strong>
                      {overlappingApproved.length === 0 ? (
                        <p>所选日期内没有同团队已批准的重叠休假。</p>
                      ) : (
                        <ul>
                          {overlappingApproved.map((overlap) => (
                            <li key={overlap.id}>
                              <span>{overlap.employeeName || memberById.get(overlap.employeeId)?.name || '团队成员'}</span>
                              <span>
                                {formatDate(overlap.overlapStartDate)}
                                {overlap.overlapEndDate !== overlap.overlapStartDate && ` 至 ${formatDate(overlap.overlapEndDate)}`}
                                {' · '}{dayPartText(overlap.dayPart)}
                              </span>
                            </li>
                          ))}
                        </ul>
                      )}
                    </div>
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
              <span className="muted">已批准休假与待审批申请会分别标记；待审批申请不计入可用人数。</span>
            </div>
            <div className="leave-calendar-filters">
              <label className="leave-calendar-filter">
                <span>团队</span>
                <select
                  aria-label="Filter team calendar"
                  value={calendarDepartmentId}
                  onChange={(event) => setCalendarDepartmentId(event.target.value)}
                >
                  <option value="all">所有团队</option>
                  {workspaceDepartments.map((department) => (
                    <option value={department.id} key={department.id}>{department.name}</option>
                  ))}
                </select>
              </label>
              <fieldset className="leave-calendar-date-filter">
                <legend>日期范围（可选）</legend>
                <label>
                  <span>从</span>
                  <input
                    aria-label="日历开始日期"
                    type="date"
                    value={calendarStartDate}
                    onChange={(event) => {
                      const nextStartDate = event.target.value;
                      setCalendarStartDate(nextStartDate);
                      const focusDate = nextStartDate || calendarEndDate;
                      if (focusDate) setVisibleMonth(monthForDate(focusDate));
                    }}
                  />
                </label>
                <label>
                  <span>至</span>
                  <input
                    aria-label="日历结束日期"
                    type="date"
                    value={calendarEndDate}
                    onChange={(event) => {
                      const nextEndDate = event.target.value;
                      setCalendarEndDate(nextEndDate);
                      const focusDate = nextEndDate || calendarStartDate;
                      if (focusDate) setVisibleMonth(monthForDate(focusDate));
                    }}
                  />
                </label>
                <button
                  type="button"
                  className="leave-calendar-clear-filter"
                  aria-label="清除日期范围"
                  disabled={!calendarStartDate && !calendarEndDate}
                  onClick={() => {
                    setCalendarStartDate('');
                    setCalendarEndDate('');
                  }}
                >
                  清除
                </button>
              </fieldset>
            </div>
            <div className="leave-month-controls">
              <button type="button" className="leave-calendar-arrow" aria-label="上个月" onClick={() => setVisibleMonth((date) => new Date(date.getFullYear(), date.getMonth() - 1, 1, 12))}><ChevronLeft size={17} /></button>
              <strong>{new Intl.DateTimeFormat('zh-CN', { year: 'numeric', month: 'long' }).format(visibleMonth)}</strong>
              <button type="button" className="leave-calendar-arrow" aria-label="下个月" onClick={() => setVisibleMonth((date) => new Date(date.getFullYear(), date.getMonth() + 1, 1, 12))}><ChevronRight size={17} /></button>
            </div>
          </div>
          {calendarStartDate && calendarEndDate && calendarEndDate < calendarStartDate && (
            <p className="leave-calendar-range-error" role="status">结束日期不能早于开始日期，日历暂不显示休假事件。</p>
          )}
          <div className="leave-calendar-grid" role="grid" aria-labelledby="leave-calendar-heading">
            {['日', '一', '二', '三', '四', '五', '六'].map((label) => <div className="leave-weekday" role="columnheader" key={label}>{label}</div>)}
            {calendarDays.map((day) => {
              const events = [
                ...day.requests.map((request) => ({ request, status: 'approved' as const })),
                ...day.pending.map((request) => ({ request, status: 'pending' as const })),
              ];
              return (
                <div className={`leave-calendar-day ${day.inMonth ? '' : 'outside-month'} ${day.key === isoToday() ? 'today' : ''}`} role="gridcell" key={day.key} aria-label={`${formatDate(day.key)}，${day.requests.length} 条已批准休假，${day.pending.length} 条待审批申请`}>
                  <span className="leave-day-number">{day.date.getDate()}</span>
                  {events.map(({ request, status }) => {
                    const employeeName = request.employeeName || memberById.get(request.employeeId)?.name || '团队成员';
                    const requestTitle = `${employeeName} · ${request.startDate} 至 ${request.endDate}`;
                    return (
                      <button
                        type="button"
                        className={`leave-calendar-event ${status === 'pending' ? 'leave-calendar-event-pending' : ''}`}
                        key={`${status}:${request.id}`}
                        title={requestTitle}
                        aria-label={`打开休假记录：${employeeName}，${statusText[status]}，${request.startDate} 至 ${request.endDate}`}
                        onClick={() => setSelectedCalendarRequest(request)}
                      >
                        <span className="leave-calendar-event-person">{employeeName} · {statusText[status]}</span>
                        <span className="leave-calendar-event-date">{request.startDate} 至 {request.endDate}</span>
                      </button>
                    );
                  })}
                </div>
              );
            })}
          </div>
          <div className="leave-calendar-legend">
            <span className="leave-calendar-dot" /> 已批准休假
            <span className="leave-calendar-dot leave-calendar-dot-pending" /> 待审批申请
            <span className="muted">· 当前团队已批准 {approvedRequests.filter((request) => calendarDepartmentId === 'all' || request.departmentId === calendarDepartmentId).length} 条</span>
          </div>
        </section>
      )}

      {tab === 'calendar' && selectedCalendarRequest && (
        <div className="leave-record-backdrop" onClick={(event) => {
          if (event.target === event.currentTarget) setSelectedCalendarRequest(null);
        }}>
          <section className="leave-record-dialog" role="dialog" aria-modal="true" aria-labelledby="leave-record-heading">
            <header className="leave-record-header">
              <div>
                <p className="leave-eyebrow">休假记录</p>
                <h3 id="leave-record-heading">{selectedCalendarRequest.employeeName || memberById.get(selectedCalendarRequest.employeeId)?.name || '团队成员'}</h3>
              </div>
              <button type="button" className="leave-calendar-arrow" aria-label="关闭休假记录" onClick={() => setSelectedCalendarRequest(null)}>
                <X size={17} />
              </button>
            </header>
            <dl className="leave-record-details">
              <div><dt>申请编号</dt><dd>{selectedCalendarRequest.id}</dd></div>
              <div><dt>所属团队</dt><dd>{departmentById.get(selectedCalendarRequest.departmentId) ?? '未设置'}</dd></div>
              <div><dt>休假日期</dt><dd>{formatDate(selectedCalendarRequest.startDate)} 至 {formatDate(selectedCalendarRequest.endDate)}</dd></div>
              <div><dt>休假时段</dt><dd>{dayPartText(selectedCalendarRequest.dayPart)}</dd></div>
              <div>
                <dt>审批状态</dt>
                <dd><span className={`leave-status leave-status-${selectedCalendarRequest.status}`}>{statusText[selectedCalendarRequest.status]}</span></dd>
              </div>
              {selectedCalendarRequest.note && <div><dt>申请备注</dt><dd>{selectedCalendarRequest.note}</dd></div>}
              {selectedCalendarRequest.decisionNote && <div><dt>审批说明</dt><dd>{selectedCalendarRequest.decisionNote}</dd></div>}
            </dl>
          </section>
        </div>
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
                      <span>{day.fullDayAvailableCount} / {workspaceMembers.length} 人全天可用{day.partialAwayCount > 0 ? ` · ${day.partialAwayCount} 人半天休假` : ''}</span>
                    </div>
                    <p>
                      {day.awayRequests.length > 0
                        ? `已批准休假：${day.awayRequests.map((request) => `${request.employeeName || memberById.get(request.employeeId)?.name || '团队成员'}（${dayPartText(request.dayPart)}）`).join('、')}`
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
