import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { LeaveCalendarView } from './LeaveCalendarView';
import { DepartmentNode, LeaveRequest, WorkspaceMember } from '../types/domain';

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
}, 30000);

const employee: WorkspaceMember = {
  id: 'mem_employee', workspaceId: 'ws_team', departmentId: 'dept_team',
  name: 'Alex Chen', title: 'Engineer', email: 'alex@example.test', roleIds: ['staff'],
};
const manager: WorkspaceMember = {
  id: 'mem_manager', workspaceId: 'ws_team', departmentId: 'dept_team',
  name: 'Morgan Lee', title: 'Manager', email: 'morgan@example.test', roleIds: ['manager'],
};
const departments: DepartmentNode[] = [
  { id: 'dept_team', workspaceId: 'ws_team', name: 'Product', code: 'PROD', parentId: null },
  { id: 'dept_other', workspaceId: 'ws_team', name: 'Finance', code: 'FIN', parentId: null },
];
const colleague: WorkspaceMember = {
  id: 'mem_colleague', workspaceId: 'ws_team', departmentId: 'dept_team',
  name: 'Sam Rivera', title: 'Designer', email: 'sam@example.test', roleIds: ['staff'],
};
const otherDepartmentMember: WorkspaceMember = {
  id: 'mem_other', workspaceId: 'ws_team', departmentId: 'dept_other',
  name: 'Taylor Kim', title: 'Analyst', email: 'taylor@example.test', roleIds: ['staff'],
};
const makeRequest = (request: Pick<LeaveRequest,
  'id' | 'employeeId' | 'employeeName' | 'departmentId' | 'startDate' | 'endDate' | 'status'> &
  Partial<LeaveRequest>): LeaveRequest => ({
  workspaceId: 'ws_team', note: '', createdAt: '2027-01-01', updatedAt: '2027-01-01',
  ...request,
});
const today = () => {
  const date = new Date();
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(date.getDate()).padStart(2, '0')}`;
};
const nextDay = (date: string) => {
  const [year, month, day] = date.split('-').map(Number);
  const next = new Date(year, month - 1, day + 1);
  return `${next.getFullYear()}-${String(next.getMonth() + 1).padStart(2, '0')}-${String(next.getDate()).padStart(2, '0')}`;
};

it('shows only same-team approved absence sources and clips a cross-month overlap to the request dates', () => {
  const pending = makeRequest({
    id: 'leave_pending', employeeId: employee.id, employeeName: employee.name,
    departmentId: employee.departmentId, startDate: '2027-01-31', endDate: '2027-02-02', status: 'pending',
  });
  const requests = [
    pending,
    makeRequest({
      id: 'leave_overlap', employeeId: colleague.id, employeeName: colleague.name,
      departmentId: colleague.departmentId, startDate: '2027-01-29', endDate: '2027-02-05', status: 'approved',
    }),
    makeRequest({
      id: 'leave_other_team', employeeId: otherDepartmentMember.id, employeeName: otherDepartmentMember.name,
      departmentId: otherDepartmentMember.departmentId, startDate: '2027-01-31', endDate: '2027-02-02', status: 'approved',
    }),
    makeRequest({
      id: 'leave_outside_dates', employeeId: otherDepartmentMember.id, employeeName: 'Outside dates',
      departmentId: employee.departmentId, startDate: '2027-02-03', endDate: '2027-02-04', status: 'approved',
    }),
    makeRequest({
      id: 'leave_pending_overlap', employeeId: otherDepartmentMember.id, employeeName: 'Pending colleague',
      departmentId: employee.departmentId, startDate: '2027-01-31', endDate: '2027-02-02', status: 'pending',
    }),
  ];

  render(
    <LeaveCalendarView workspaceId="ws_team" members={[employee, manager, colleague, otherDepartmentMember]}
      departments={departments} currentActor={manager} requests={requests} managers={[manager.id]}
      onSubmit={vi.fn().mockResolvedValue(undefined)} onDecide={vi.fn().mockResolvedValue(undefined)} />,
  );
  fireEvent.click(screen.getByRole('button', { name: 'Manager inbox' }));

  const employeeCard = screen.getByRole('heading', { name: employee.name }).closest('article');
  expect(employeeCard).not.toBeNull();
  const preview = within(employeeCard as HTMLElement).getByLabelText('Approved overlapping absences');
  expect(preview.textContent).toContain('Sam Rivera');
  expect(preview.textContent).toContain('2027年1月31日');
  expect(preview.textContent).toContain('2027年2月2日');
  expect(preview.textContent).not.toContain('Taylor Kim');
  expect(preview.textContent).not.toContain('Outside dates');
  expect(preview.textContent).not.toContain('Pending colleague');
});

it('shows an empty conflict preview with no approved history and still allows the manager to decide', async () => {
  const pending = makeRequest({
    id: 'leave_new', employeeId: employee.id, employeeName: employee.name,
    departmentId: employee.departmentId, startDate: '2027-03-10', endDate: '2027-03-11', status: 'pending',
  });
  const onDecide = vi.fn().mockResolvedValue(undefined);
  render(
    <LeaveCalendarView workspaceId="ws_team" members={[employee, manager]} departments={departments}
      currentActor={manager} requests={[pending]} managers={[manager.id]}
      onSubmit={vi.fn().mockResolvedValue(undefined)} onDecide={onDecide} />,
  );
  fireEvent.click(screen.getByRole('button', { name: 'Manager inbox' }));

  const preview = screen.getByLabelText('Approved overlapping absences');
  expect(preview.textContent).toContain('所选日期内没有同团队已批准的重叠休假。');
  fireEvent.change(screen.getByLabelText('Decision note'), { target: { value: 'Coverage is arranged.' } });
  const approveButton = screen.getByRole('button', { name: '批准' }) as HTMLButtonElement;
  expect(approveButton.disabled).toBe(false);
  fireEvent.click(approveButton);
  await waitFor(() => expect(onDecide).toHaveBeenCalledWith({
    requestId: pending.id, decision: 'approved', managerId: manager.id,
    decisionNote: 'Coverage is arranged.',
  }));
});

it('previews half-day conflicts in the request form without blocking submission', async () => {
  const requestDate = '2027-03-10';
  const requests = [
    makeRequest({
      id: 'leave_own_am', employeeId: employee.id, employeeName: employee.name,
      departmentId: employee.departmentId, startDate: requestDate, endDate: requestDate,
      dayPart: 'am', status: 'approved',
    }),
    makeRequest({
      id: 'leave_colleague_am', employeeId: colleague.id, employeeName: colleague.name,
      departmentId: colleague.departmentId, startDate: requestDate, endDate: requestDate,
      dayPart: 'am', status: 'approved',
    }),
    makeRequest({
      id: 'leave_colleague_pm', employeeId: colleague.id, employeeName: colleague.name,
      departmentId: colleague.departmentId, startDate: requestDate, endDate: requestDate,
      dayPart: 'pm', status: 'approved',
    }),
    makeRequest({
      id: 'leave_other_team_pm', employeeId: otherDepartmentMember.id, employeeName: otherDepartmentMember.name,
      departmentId: otherDepartmentMember.departmentId, startDate: requestDate, endDate: requestDate,
      dayPart: 'pm', status: 'approved',
    }),
  ];
  const onSubmit = vi.fn().mockResolvedValue(undefined);

  render(
    <LeaveCalendarView workspaceId="ws_team" members={[employee, manager, colleague, otherDepartmentMember]}
      departments={departments} currentActor={employee} requests={requests} managers={[manager.id]}
      onSubmit={onSubmit} onDecide={vi.fn().mockResolvedValue(undefined)} />,
  );
  fireEvent.change(screen.getByLabelText('Start date'), { target: { value: requestDate } });
  fireEvent.change(screen.getByLabelText('Leave duration'), { target: { value: 'pm' } });

  const personalPreview = screen.getByLabelText('Personal overlapping absences');
  expect(personalPreview.textContent).toContain('所选日期内没有你自己的待审批或已批准重叠休假。');
  const teamPreview = screen.getByLabelText('Approved overlapping absences');
  expect(teamPreview.textContent).toContain('Sam Rivera');
  expect(teamPreview.textContent).toContain('下午半天');
  expect(teamPreview.textContent).not.toContain('上午半天');
  expect(teamPreview.textContent).not.toContain('Taylor Kim');
  expect(screen.getByText('以下仅供协调参考，不影响提交或审批。')).toBeTruthy();

  const submitButton = screen.getByRole('button', { name: '提交申请' }) as HTMLButtonElement;
  expect(submitButton.disabled).toBe(false);
  fireEvent.click(submitButton);
  await waitFor(() => expect(onSubmit).toHaveBeenCalledWith({
    employeeId: employee.id,
    startDate: requestDate,
    endDate: requestDate,
    dayPart: 'pm',
    note: '',
  }));
});

it('shows the employee their own pending and approved overlapping leave', () => {
  const requests = [
    makeRequest({
      id: 'leave_own_pending', employeeId: employee.id, employeeName: employee.name,
      departmentId: employee.departmentId, startDate: '2027-03-10', endDate: '2027-03-10', status: 'pending',
    }),
    makeRequest({
      id: 'leave_own_approved', employeeId: employee.id, employeeName: employee.name,
      departmentId: employee.departmentId, startDate: '2027-03-12', endDate: '2027-03-12', status: 'approved',
    }),
  ];

  render(
    <LeaveCalendarView workspaceId="ws_team" members={[employee, manager]} departments={departments}
      currentActor={employee} requests={requests} managers={[manager.id]}
      onSubmit={vi.fn().mockResolvedValue(undefined)} onDecide={vi.fn().mockResolvedValue(undefined)} />,
  );
  fireEvent.change(screen.getByLabelText('Start date'), { target: { value: '2027-03-10' } });
  fireEvent.change(screen.getByLabelText('End date'), { target: { value: '2027-03-12' } });

  const personalPreview = screen.getByLabelText('Personal overlapping absences');
  expect(personalPreview.textContent).toContain('Alex Chen');
  expect(personalPreview.textContent).toContain('2027年3月10日');
  expect(personalPreview.textContent).toContain('2027年3月12日');
  expect(personalPreview.textContent).not.toContain('没有你自己的待审批或已批准重叠休假');
});

it('previews clipped holiday dates and explains when there is no holiday overlap', () => {
  render(
    <LeaveCalendarView workspaceId="ws_team" members={[employee, manager]} departments={departments}
      currentActor={employee} requests={[]} managers={[manager.id]}
      onSubmit={vi.fn().mockResolvedValue(undefined)} onDecide={vi.fn().mockResolvedValue(undefined)} />,
  );
  fireEvent.change(screen.getByLabelText('Start date'), { target: { value: '2026-12-31' } });
  fireEvent.change(screen.getByLabelText('End date'), { target: { value: '2027-01-02' } });

  const holidayPreview = screen.getByLabelText('Public holiday overlaps');
  expect(holidayPreview.textContent).toContain('元旦');
  expect(holidayPreview.textContent).toContain('2027年1月1日 至 2027年1月2日');
  expect(holidayPreview.textContent).toContain('仅覆盖 2026–2027 年');

  fireEvent.change(screen.getByLabelText('Start date'), { target: { value: '2027-03-10' } });
  fireEvent.change(screen.getByLabelText('End date'), { target: { value: '2027-03-12' } });
  expect(holidayPreview.textContent).toContain('所选日期内没有覆盖到节假日参考日期。');
});

it('clips employee-form approved overlap to inclusive cross-month request dates', () => {
  const requests = [makeRequest({
    id: 'leave_cross_month', employeeId: colleague.id, employeeName: colleague.name,
    departmentId: colleague.departmentId, startDate: '2027-01-29', endDate: '2027-02-05', status: 'approved',
  })];

  render(
    <LeaveCalendarView workspaceId="ws_team" members={[employee, colleague, manager]} departments={departments}
      currentActor={employee} requests={requests} managers={[manager.id]}
      onSubmit={vi.fn().mockResolvedValue(undefined)} onDecide={vi.fn().mockResolvedValue(undefined)} />,
  );
  fireEvent.change(screen.getByLabelText('Start date'), { target: { value: '2027-01-31' } });
  fireEvent.change(screen.getByLabelText('End date'), { target: { value: '2027-02-02' } });

  const teamPreview = screen.getByLabelText('Approved overlapping absences');
  expect(teamPreview.textContent).toContain('Sam Rivera');
  expect(teamPreview.textContent).toContain('2027年1月31日 至 2027年2月2日');
  expect(teamPreview.textContent).not.toContain('2027年1月29日');
  expect(teamPreview.textContent).not.toContain('2027年2月5日');
});

it('submits a request, records a manager decision, shows the employee note, and exports inclusive approved dates', async () => {
  const startDate = today();
  const endDate = nextDay(startDate);
  const pending: LeaveRequest = {
    id: 'leave_1', workspaceId: 'ws_team', employeeId: employee.id,
    employeeName: employee.name, departmentId: employee.departmentId,
    startDate, endDate, note: 'Family visit', status: 'pending',
    createdAt: startDate, updatedAt: startDate,
  };
  const approved: LeaveRequest = {
    ...pending, status: 'approved', managerId: manager.id,
    managerName: manager.name, decisionNote: 'Coverage is arranged.',
  };
  const onSubmit = vi.fn().mockResolvedValue(undefined);
  const onDecide = vi.fn().mockResolvedValue(undefined);
  const onExport = vi.fn();

  const { rerender } = render(
    <LeaveCalendarView workspaceId="ws_team" members={[employee, manager]} departments={departments}
      currentActor={employee} requests={[]} managers={[manager.id]}
      onSubmit={onSubmit} onDecide={onDecide} onExport={onExport} />,
  );
  expect(screen.queryByRole('button', { name: 'Manager inbox' })).toBeNull();
  fireEvent.change(screen.getByLabelText('Start date'), { target: { value: startDate } });
  fireEvent.change(screen.getByLabelText('End date'), { target: { value: endDate } });
  fireEvent.change(screen.getByLabelText('Note'), { target: { value: 'Family visit' } });
  fireEvent.click(screen.getByRole('button', { name: '提交申请' }));
  await waitFor(() => expect(onSubmit).toHaveBeenCalledWith({
    employeeId: employee.id, startDate, endDate, note: 'Family visit',
  }));
  expect(screen.getByText(/申请已提交/)).toBeTruthy();

  rerender(
    <LeaveCalendarView workspaceId="ws_team" members={[employee, manager]} departments={departments}
      currentActor={manager} requests={[pending]} managers={[manager.id]}
      onSubmit={onSubmit} onDecide={onDecide} onExport={onExport} />,
  );
  fireEvent.click(screen.getByRole('button', { name: 'Manager inbox' }));
  fireEvent.change(screen.getByLabelText('Decision note'), { target: { value: 'Coverage is arranged.' } });
  fireEvent.click(screen.getByRole('button', { name: '批准' }));
  await waitFor(() => expect(onDecide).toHaveBeenCalledWith({
    requestId: pending.id, decision: 'approved', managerId: manager.id,
    decisionNote: 'Coverage is arranged.',
  }));

  rerender(
    <LeaveCalendarView workspaceId="ws_team" members={[employee, manager]} departments={departments}
      currentActor={employee} requests={[approved]} managers={[manager.id]}
      onSubmit={onSubmit} onDecide={onDecide} onExport={onExport} />,
  );
  fireEvent.click(screen.getByRole('button', { name: 'My requests' }));
  expect(screen.getByText('已批准')).toBeTruthy();
  expect(screen.getByText('Coverage is arranged.')).toBeTruthy();
  fireEvent.click(screen.getByRole('button', { name: 'Team calendar' }));
  const eventTitle = `${employee.name} · ${startDate} 至 ${endDate}`;
  expect(screen.getAllByTitle(eventTitle)).toHaveLength(2);

  const createObjectURL = vi.fn((_blob: Blob) => 'blob:team-leave');
  vi.stubGlobal('URL', { createObjectURL, revokeObjectURL: vi.fn() });
  vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => undefined);
  fireEvent.click(screen.getByRole('button', { name: 'Export team calendar' }));
  expect(onExport).toHaveBeenCalledOnce();
  const blob = createObjectURL.mock.calls[0][0] as Blob;
  const calendar = await new Promise<string>((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result));
    reader.onerror = () => reject(reader.error);
    reader.readAsText(blob);
  });
  expect(calendar).toContain(`DTSTART;VALUE=DATE:${startDate.replace(/-/g, '')}`);
  expect(calendar).toContain(`DTEND;VALUE=DATE:${nextDay(endDate).replace(/-/g, '')}`);
  expect(calendar).toContain('SUMMARY:Alex Chen 休假');
  expect(calendar).not.toContain('Family visit');
});
