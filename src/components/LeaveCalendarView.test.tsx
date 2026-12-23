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
];
const today = () => {
  const date = new Date();
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(date.getDate()).padStart(2, '0')}`;
};
const nextDay = (date: string) => {
  const [year, month, day] = date.split('-').map(Number);
  const next = new Date(year, month - 1, day + 1);
  return `${next.getFullYear()}-${String(next.getMonth() + 1).padStart(2, '0')}-${String(next.getDate()).padStart(2, '0')}`;
};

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

it('filters the manager inbox by assignment and retains the approval status and note for the employee', async () => {
  const otherManager: WorkspaceMember = {
    id: 'mem_other_manager', workspaceId: 'ws_team', departmentId: 'dept_team',
    name: 'Taylor Kim', title: 'Engineering Manager', email: 'taylor@example.test', roleIds: ['manager'],
  };
  const unassignedEmployee: WorkspaceMember = {
    id: 'mem_unassigned', workspaceId: 'ws_team', departmentId: 'dept_team',
    name: 'Riley Wong', title: 'Designer', email: 'riley@example.test', roleIds: ['staff'],
  };
  const otherManagerEmployee: WorkspaceMember = {
    id: 'mem_other_employee', workspaceId: 'ws_team', departmentId: 'dept_team',
    name: 'Jordan Smith', title: 'Engineer', email: 'jordan@example.test', roleIds: ['staff'],
  };
  const requestBase: LeaveRequest = {
    id: 'leave_assigned', workspaceId: 'ws_team', employeeId: employee.id,
    employeeName: employee.name, departmentId: employee.departmentId,
    startDate: '2027-01-05', endDate: '2027-01-06', note: 'Assigned request', status: 'pending',
    assignedManagerId: manager.id, createdAt: '2026-12-22', updatedAt: '2026-12-22',
  };
  const unassignedPending: LeaveRequest = {
    ...requestBase, id: 'leave_unassigned', employeeId: unassignedEmployee.id,
    employeeName: unassignedEmployee.name, note: 'Unassigned request', assignedManagerId: undefined,
  };
  const otherManagerPending: LeaveRequest = {
    ...requestBase, id: 'leave_other_manager', employeeId: otherManagerEmployee.id,
    employeeName: otherManagerEmployee.name, note: 'Other manager request', assignedManagerId: otherManager.id,
  };
  const approved: LeaveRequest = {
    ...requestBase, id: 'leave_approved', status: 'approved', managerId: manager.id,
    managerName: manager.name, decisionNote: 'Coverage is arranged.',
  };
  const declined: LeaveRequest = { ...requestBase, id: 'leave_declined', status: 'declined' };
  const cancelled: LeaveRequest = { ...requestBase, id: 'leave_cancelled', status: 'cancelled' };
  const onDecide = vi.fn().mockResolvedValue(undefined);

  const { rerender } = render(
    <LeaveCalendarView workspaceId="ws_team"
      members={[employee, manager, otherManager, unassignedEmployee, otherManagerEmployee]}
      departments={departments} currentActor={manager}
      requests={[requestBase, unassignedPending, otherManagerPending, approved, declined, cancelled]}
      managers={[manager.id, otherManager.id]} onSubmit={vi.fn().mockResolvedValue(undefined)}
      onDecide={onDecide} />,
  );

  fireEvent.click(screen.getByRole('button', { name: 'Manager inbox' }));
  expect(screen.getByText('2 条待处理')).toBeTruthy();
  const employeeFilter = screen.getByLabelText('Filter inbox employee') as HTMLSelectElement;
  expect(Array.from(employeeFilter.options).map((option) => option.value)).toEqual(['all', employee.id, unassignedEmployee.id]);
  expect(screen.queryByRole('option', { name: /Jordan Smith/ })).toBeNull();
  expect(screen.getByRole('heading', { name: employee.name, level: 4 })).toBeTruthy();
  expect(screen.getByText(unassignedEmployee.name)).toBeTruthy();
  expect(screen.queryByText(otherManagerEmployee.name)).toBeNull();
  expect(screen.queryByText('Coverage is arranged.')).toBeNull();
  expect(screen.getAllByRole('button', { name: '拒绝' })).toHaveLength(2);

  const assignedCard = screen.getByRole('heading', { name: employee.name, level: 4 }).closest('article');
  expect(assignedCard).toBeTruthy();
  fireEvent.change(within(assignedCard as HTMLElement).getByLabelText('Decision note'), {
    target: { value: 'Coverage is arranged.' },
  });
  fireEvent.click(within(assignedCard as HTMLElement).getByRole('button', { name: '批准' }));
  await waitFor(() => expect(onDecide).toHaveBeenCalledWith({
    requestId: requestBase.id, decision: 'approved', managerId: manager.id,
    decisionNote: 'Coverage is arranged.',
  }));

  rerender(
    <LeaveCalendarView workspaceId="ws_team"
      members={[employee, manager, otherManager, unassignedEmployee, otherManagerEmployee]}
      departments={departments} currentActor={employee} requests={[approved]}
      managers={[manager.id]} onSubmit={vi.fn().mockResolvedValue(undefined)} onDecide={onDecide} />,
  );
  fireEvent.click(screen.getByRole('button', { name: 'My requests' }));
  expect(screen.getByText('已批准')).toBeTruthy();
  expect(screen.getByText('Coverage is arranged.')).toBeTruthy();
});

it('lists each employee only once in the manager inbox filter when they have multiple requests', () => {
  const secondRequest: LeaveRequest = {
    id: 'leave_assigned_second', workspaceId: 'ws_team', employeeId: employee.id,
    employeeName: employee.name, departmentId: employee.departmentId,
    startDate: '2027-01-08', endDate: '2027-01-08', note: 'Second request', status: 'pending',
    assignedManagerId: manager.id, createdAt: '2026-12-23', updatedAt: '2026-12-23',
  };

  render(
    <LeaveCalendarView workspaceId="ws_team" members={[employee, manager]} departments={departments}
      currentActor={manager} requests={[{
        id: 'leave_assigned', workspaceId: 'ws_team', employeeId: employee.id,
        employeeName: employee.name, departmentId: employee.departmentId,
        startDate: '2027-01-05', endDate: '2027-01-06', note: 'First request', status: 'pending',
        assignedManagerId: manager.id, createdAt: '2026-12-22', updatedAt: '2026-12-22',
      }, secondRequest]}
      managers={[manager.id]} onSubmit={vi.fn().mockResolvedValue(undefined)} onDecide={vi.fn().mockResolvedValue(undefined)} />,
  );

  fireEvent.click(screen.getByRole('button', { name: 'Manager inbox' }));
  expect(Array.from((screen.getByLabelText('Filter inbox employee') as HTMLSelectElement).options)
    .map((option) => option.value)).toEqual(['all', employee.id]);
});

it('explains empty inbox results and invalid date filters', () => {
  render(
    <LeaveCalendarView workspaceId="ws_team" members={[employee, manager]} departments={departments}
      currentActor={manager} requests={[]} managers={[manager.id]}
      onSubmit={vi.fn().mockResolvedValue(undefined)} onDecide={vi.fn().mockResolvedValue(undefined)} />,
  );

  fireEvent.click(screen.getByRole('button', { name: 'Manager inbox' }));
  expect(screen.getByText('目前没有你有权审批的待处理申请。')).toBeTruthy();

  fireEvent.change(screen.getByLabelText('收件箱开始日期'), { target: { value: '2027-03-01' } });
  fireEvent.change(screen.getByLabelText('收件箱结束日期'), { target: { value: '2027-02-01' } });
  expect(screen.getByRole('alert').textContent).toContain('结束日期不能早于开始日期。');
  expect(screen.getByText('请先修正日期筛选条件。')).toBeTruthy();
});

it('filters the manager inbox by employee, team, and overlapping date range', () => {
  const productTeammate: WorkspaceMember = {
    id: 'mem_product_teammate', workspaceId: 'ws_team', departmentId: 'dept_operations',
    name: 'Casey Nguyen', title: 'Designer', email: 'casey@example.test', roleIds: ['staff'],
  };
  const operationsTeammate: WorkspaceMember = {
    id: 'mem_operations_teammate', workspaceId: 'ws_team', departmentId: 'dept_operations',
    name: 'Jamie Park', title: 'Analyst', email: 'jamie@example.test', roleIds: ['staff'],
  };
  const operations: DepartmentNode = {
    id: 'dept_operations', workspaceId: 'ws_team', name: 'Operations', code: 'OPS', parentId: null,
  };
  const requestBase: LeaveRequest = {
    id: 'leave_alex', workspaceId: 'ws_team', employeeId: employee.id,
    employeeName: employee.name, departmentId: employee.departmentId,
    startDate: '2027-01-05', endDate: '2027-01-06', note: 'Alex request', status: 'pending',
    assignedManagerId: manager.id, createdAt: '2026-12-22', updatedAt: '2026-12-22',
  };
  const productRequest: LeaveRequest = {
    ...requestBase, id: 'leave_casey', employeeId: productTeammate.id,
    employeeName: productTeammate.name, startDate: '2027-01-10', endDate: '2027-01-12',
  };
  const operationsRequest: LeaveRequest = {
    ...requestBase, id: 'leave_jamie', employeeId: operationsTeammate.id,
    employeeName: operationsTeammate.name, departmentId: operationsTeammate.departmentId,
    startDate: '2027-01-12', endDate: '2027-01-14',
  };
  render(
    <LeaveCalendarView workspaceId="ws_team"
      members={[employee, manager, productTeammate, operationsTeammate]}
      departments={[...departments, operations]} currentActor={manager}
      requests={[requestBase, productRequest, operationsRequest]} managers={[manager.id]}
      onSubmit={vi.fn().mockResolvedValue(undefined)} onDecide={vi.fn().mockResolvedValue(undefined)} />,
  );

  fireEvent.click(screen.getByRole('button', { name: 'Manager inbox' }));
  const expectInboxEmployees = (names: string[]) => {
    expect(screen.getAllByRole('heading', { level: 4 }).map((heading) => heading.textContent)).toEqual(names);
  };
  expectInboxEmployees([employee.name, productTeammate.name, operationsTeammate.name]);

  fireEvent.change(screen.getByLabelText('Filter inbox employee'), { target: { value: employee.id } });
  expectInboxEmployees([employee.name]);

  fireEvent.change(screen.getByLabelText('Filter inbox employee'), { target: { value: 'all' } });
  fireEvent.change(screen.getByLabelText('Filter inbox team'), { target: { value: employee.departmentId } });
  expectInboxEmployees([employee.name, productTeammate.name]);
  expect(screen.getByText('Designer · Product')).toBeTruthy();

  fireEvent.change(screen.getByLabelText('Filter inbox team'), { target: { value: 'all' } });
  fireEvent.change(screen.getByLabelText('收件箱开始日期'), { target: { value: '2027-01-11' } });
  fireEvent.change(screen.getByLabelText('收件箱结束日期'), { target: { value: '2027-01-13' } });
  expectInboxEmployees([productTeammate.name, operationsTeammate.name]);
  expect(screen.getByText('2 条待处理')).toBeTruthy();

  fireEvent.click(screen.getByRole('button', { name: '清除收件箱筛选' }));
  expectInboxEmployees([employee.name, productTeammate.name, operationsTeammate.name]);
  expect((screen.getByLabelText('收件箱开始日期') as HTMLInputElement).value).toBe('');
  expect((screen.getByLabelText('收件箱结束日期') as HTMLInputElement).value).toBe('');
});

it('shows future date-range matches immediately while retaining team and status filters and record details', () => {
  const futureYear = new Date().getFullYear() + 1;
  const startDate = `${futureYear}-04-15`;
  let laterDate = startDate;
  for (let dayIndex = 0; dayIndex < 5; dayIndex += 1) laterDate = nextDay(laterDate);
  const pending: LeaveRequest = {
    id: 'leave_pending', workspaceId: 'ws_team', employeeId: employee.id,
    employeeName: employee.name, departmentId: employee.departmentId,
    startDate, endDate: startDate, note: 'Waiting for review', status: 'pending',
    createdAt: startDate, updatedAt: startDate,
  };
  const approved: LeaveRequest = {
    ...pending, id: 'leave_approved', employeeId: manager.id, employeeName: manager.name,
    startDate: laterDate, endDate: laterDate, note: 'Coverage arranged', status: 'approved',
  };
  const otherTeamMember: WorkspaceMember = {
    ...employee, id: 'mem_operations', departmentId: 'dept_operations', name: 'Jamie Park',
  };
  const otherTeamRequest: LeaveRequest = {
    ...approved, id: 'leave_operations', employeeId: otherTeamMember.id,
    employeeName: otherTeamMember.name, departmentId: otherTeamMember.departmentId,
  };
  const otherDepartment: DepartmentNode = {
    id: 'dept_operations', workspaceId: 'ws_team', name: 'Operations', code: 'OPS', parentId: null,
  };
  const declined: LeaveRequest = { ...pending, id: 'leave_declined', status: 'declined' };
  const cancelled: LeaveRequest = { ...pending, id: 'leave_cancelled', status: 'cancelled' };
  render(
    <LeaveCalendarView workspaceId="ws_team" members={[employee, manager, otherTeamMember]} departments={[...departments, otherDepartment]}
      currentActor={employee} requests={[pending, approved, otherTeamRequest, declined, cancelled]} managers={[manager.id]}
      onSubmit={vi.fn().mockResolvedValue(undefined)} onDecide={vi.fn().mockResolvedValue(undefined)} />,
  );

  fireEvent.click(screen.getByRole('button', { name: 'Team calendar' }));
  fireEvent.change(screen.getByLabelText('Filter team calendar'), { target: { value: employee.departmentId } });
  fireEvent.change(screen.getByLabelText('日历开始日期'), { target: { value: startDate } });
  fireEvent.change(screen.getByLabelText('日历结束日期'), { target: { value: startDate } });
  expect(screen.getByText(`${futureYear}年4月`)).toBeTruthy();
  const pendingEvent = `打开休假记录：${employee.name}，待审批，${startDate} 至 ${startDate}`;
  const approvedEvent = `打开休假记录：${manager.name}，已批准，${laterDate} 至 ${laterDate}`;
  expect(screen.getByRole('button', { name: pendingEvent })).toBeTruthy();
  expect(screen.queryByRole('button', { name: approvedEvent })).toBeNull();

  fireEvent.click(screen.getByRole('button', { name: pendingEvent }));
  expect(screen.getByRole('dialog')).toBeTruthy();
  expect(screen.getByText(pending.id)).toBeTruthy();
  expect(screen.getByText('Waiting for review')).toBeTruthy();
  fireEvent.click(screen.getByRole('button', { name: '关闭休假记录' }));
  expect(screen.queryByRole('dialog')).toBeNull();

  fireEvent.change(screen.getByLabelText('日历结束日期'), { target: { value: laterDate } });
  expect(screen.getByRole('button', { name: approvedEvent })).toBeTruthy();
  fireEvent.change(screen.getByLabelText('日历开始日期'), { target: { value: laterDate } });
  expect(screen.queryByRole('button', { name: pendingEvent })).toBeNull();
  expect(screen.getByRole('button', { name: approvedEvent })).toBeTruthy();
  expect((screen.getByLabelText('Filter team calendar') as HTMLSelectElement).value).toBe(employee.departmentId);
  expect(screen.queryByRole('button', { name: new RegExp(otherTeamMember.name) })).toBeNull();
  expect(screen.queryByRole('button', { name: /已拒绝|已取消/ })).toBeNull();
});

it('locates an end-only date range and retains manual month navigation and range clearing', () => {
  const futureYear = new Date().getFullYear() + 1;
  const requestDate = `${futureYear}-06-15`;
  const approved: LeaveRequest = {
    id: 'leave_future', workspaceId: 'ws_team', employeeId: employee.id,
    employeeName: employee.name, departmentId: employee.departmentId,
    startDate: requestDate, endDate: requestDate, note: '', status: 'approved',
    createdAt: requestDate, updatedAt: requestDate,
  };
  render(
    <LeaveCalendarView workspaceId="ws_team" members={[employee, manager]} departments={departments}
      currentActor={employee} requests={[approved]} managers={[manager.id]}
      onSubmit={vi.fn().mockResolvedValue(undefined)} onDecide={vi.fn().mockResolvedValue(undefined)} />,
  );

  fireEvent.click(screen.getByRole('button', { name: 'Team calendar' }));
  const approvedEvent = `打开休假记录：${employee.name}，已批准，${requestDate} 至 ${requestDate}`;
  expect(screen.queryByRole('button', { name: approvedEvent })).toBeNull();
  fireEvent.change(screen.getByLabelText('日历结束日期'), { target: { value: requestDate } });
  expect(screen.getByText(`${futureYear}年6月`)).toBeTruthy();
  expect(screen.getByRole('button', { name: approvedEvent })).toBeTruthy();

  fireEvent.click(screen.getByRole('button', { name: '下个月' }));
  expect(screen.getByText(`${futureYear}年7月`)).toBeTruthy();
  expect(screen.queryByRole('button', { name: approvedEvent })).toBeNull();
  fireEvent.click(screen.getByRole('button', { name: '上个月' }));
  expect(screen.getByRole('button', { name: approvedEvent })).toBeTruthy();

  fireEvent.change(screen.getByLabelText('日历开始日期'), { target: { value: nextDay(requestDate) } });
  expect(screen.getByText('结束日期不能早于开始日期，日历暂不显示休假事件。')).toBeTruthy();
  expect(screen.queryByRole('button', { name: approvedEvent })).toBeNull();
  fireEvent.click(screen.getByRole('button', { name: '清除日期范围' }));
  expect((screen.getByLabelText('日历开始日期') as HTMLInputElement).value).toBe('');
  expect((screen.getByLabelText('日历结束日期') as HTMLInputElement).value).toBe('');
  expect(screen.getByRole('button', { name: approvedEvent })).toBeTruthy();
});
