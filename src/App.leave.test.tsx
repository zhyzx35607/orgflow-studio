import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { App } from './App';

afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

const today = () => {
  const date = new Date();
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(date.getDate()).padStart(2, '0')}`;
};

const tomorrow = (value: string) => {
  const [year, month, day] = value.split('-').map(Number);
  const date = new Date(year, month - 1, day + 1);
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(date.getDate()).padStart(2, '0')}`;
};

it('runs the seeded employee-to-manager flow through the app and downloads the approved event', async () => {
  vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new Error('Offline demo')));
  const existingLeaveStart = today();
  localStorage.setItem('orgflow_studio_leave_requests_v1', JSON.stringify([{
    id: 'leave_zhou_approved', workspaceId: 'ws_nebula', employeeId: 'mem_zhou',
    employeeName: '周牧野', departmentId: 'dept_nb_rd', startDate: existingLeaveStart,
    endDate: tomorrow(existingLeaveStart), dayPart: 'full', note: '', status: 'approved',
    managerId: 'mem_lin', managerName: '林知夏', decisionNote: '已安排交接。',
    createdAt: existingLeaveStart, updatedAt: existingLeaveStart,
  }]));
  render(<App />);
  await screen.findByRole('button', { name: /休假与团队日历/ });
  fireEvent.change(screen.getByLabelText('当前成员'), { target: { value: 'mem_xu' } });
  fireEvent.click(screen.getByRole('button', { name: 'Team Directory' }));
  const directory = screen.getByRole('complementary', { name: 'Search directory' });
  fireEvent.click(within(directory).getByRole('button', { name: /许星河/ }));
  await screen.findByRole('region', { name: '许星河 profile' });
  fireEvent.click(screen.getByRole('button', { name: 'Request time off' }));
  await screen.findByLabelText('Start date');

  const start = today();
  const end = tomorrow(start);
  fireEvent.change(screen.getByLabelText('Start date'), { target: { value: start } });
  fireEvent.change(screen.getByLabelText('End date'), { target: { value: end } });
  fireEvent.change(screen.getByLabelText('Note'), { target: { value: 'Team demo' } });
  fireEvent.click(screen.getByRole('button', { name: '提交申请' }));
  await screen.findByText(/申请已提交/);

  fireEvent.change(screen.getByLabelText('当前成员'), { target: { value: 'mem_zhou' } });
  fireEvent.click(await screen.findByRole('button', { name: 'Manager inbox' }));
  await screen.findByText('许星河');
  const overlapPreview = screen.getByLabelText('Approved overlapping absences');
  expect(overlapPreview.textContent).toContain('周牧野');
  expect(overlapPreview.textContent).toContain('全天');
  fireEvent.change(screen.getByLabelText('Decision note'), { target: { value: 'Coverage confirmed.' } });
  const approveButton = screen.getByRole('button', { name: '批准' }) as HTMLButtonElement;
  expect(approveButton.disabled).toBe(false);
  fireEvent.click(approveButton);
  await screen.findByText('申请已批准。');

  fireEvent.change(screen.getByLabelText('当前成员'), { target: { value: 'mem_xu' } });
  fireEvent.click(await screen.findByRole('button', { name: 'My requests' }));
  await waitFor(() => expect(screen.getByText('已批准')).toBeTruthy());
  expect(screen.getByText('审批人：周牧野')).toBeTruthy();
  expect(screen.getByText('Coverage confirmed.')).toBeTruthy();
  fireEvent.click(screen.getByRole('button', { name: 'Team calendar' }));
  expect(screen.getAllByTitle(`许星河 · ${start} 至 ${end}`)).toHaveLength(2);

  const createObjectURL = vi.fn((_blob: Blob) => 'blob:team-leave');
  vi.stubGlobal('URL', { createObjectURL, revokeObjectURL: vi.fn() });
  vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => undefined);
  fireEvent.click(screen.getByRole('button', { name: 'Export team calendar' }));
  await waitFor(() => expect(createObjectURL).toHaveBeenCalledTimes(1));
  const blob = createObjectURL.mock.calls[0][0] as Blob;
  const calendar = await new Promise<string>((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result));
    reader.onerror = () => reject(reader.error);
    reader.readAsText(blob);
  });
  expect(calendar).toContain(`DTSTART;VALUE=DATE:${start.replace(/-/g, '')}`);
  expect(calendar).toContain(`DTEND;VALUE=DATE:${tomorrow(end).replace(/-/g, '')}`);
  expect(calendar).toContain('SUMMARY:许星河 休假');

  fireEvent.click(screen.getByRole('button', { name: 'Date range availability' }));
  fireEvent.change(screen.getByLabelText('Availability start date'), { target: { value: start } });
  fireEvent.change(screen.getByLabelText('Availability end date'), { target: { value: end } });
  await screen.findByRole('row', { name: /许星河/ });
  fireEvent.click(screen.getByRole('button', { name: 'Export availability CSV' }));
  await waitFor(() => expect(createObjectURL).toHaveBeenCalledTimes(2));
  const csvBlob = createObjectURL.mock.calls[1][0] as Blob;
  const csv = await new Promise<string>((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result));
    reader.onerror = () => reject(reader.error);
    reader.readAsText(csvBlob);
  });
  expect(csv).toContain('employee,department,startDate,endDate,inclusiveDays');
  expect(csv).toContain('许星河');
  expect(csv).not.toContain('Team demo');

  fireEvent.click(screen.getByRole('button', { name: 'My requests' }));
  fireEvent.click(await screen.findByRole('button', { name: '取消休假' }));
  await screen.findByText('申请已取消。');
  expect(screen.getByText('已取消')).toBeTruthy();
  fireEvent.click(screen.getByRole('button', { name: 'Team calendar' }));
  expect(screen.queryByTitle(`许星河 · ${start} 至 ${end}`)).toBeNull();
}, 60000);
