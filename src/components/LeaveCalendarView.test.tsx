import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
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
}, 30000);
