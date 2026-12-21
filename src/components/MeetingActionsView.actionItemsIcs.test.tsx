import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import '@testing-library/jest-dom/vitest';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { createDefaultSeedBundle } from '../data/seedData';
import { defaultGateway } from '../services/gateway';
import { MeetingActionsView } from './MeetingActionsView';

const originalCreateObjectURL = Object.getOwnPropertyDescriptor(URL, 'createObjectURL');
const originalRevokeObjectURL = Object.getOwnPropertyDescriptor(URL, 'revokeObjectURL');
const createObjectURL = vi.fn((_blob: Blob) => 'blob:meeting-action-items');
const revokeObjectURL = vi.fn();
let downloadedLink: HTMLAnchorElement | undefined;

beforeEach(() => {
  createObjectURL.mockClear();
  revokeObjectURL.mockClear();
  downloadedLink = undefined;
  Object.defineProperty(URL, 'createObjectURL', { configurable: true, value: createObjectURL });
  Object.defineProperty(URL, 'revokeObjectURL', { configurable: true, value: revokeObjectURL });
  vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) {
    downloadedLink = this;
  });
});

afterEach(() => {
  cleanup();
  localStorage.clear();
  if (originalCreateObjectURL) Object.defineProperty(URL, 'createObjectURL', originalCreateObjectURL);
  else Reflect.deleteProperty(URL, 'createObjectURL');
  if (originalRevokeObjectURL) Object.defineProperty(URL, 'revokeObjectURL', originalRevokeObjectURL);
  else Reflect.deleteProperty(URL, 'revokeObjectURL');
  vi.restoreAllMocks();
});

async function createMeetingFixture(action?: { title: string; dueDate: string }) {
  HTMLElement.prototype.scrollIntoView = vi.fn();
  defaultGateway.setMode('local');
  defaultGateway.resetLocalDemoData();
  const members = createDefaultSeedBundle().members.filter((member) => member.workspaceId === 'ws_nebula');
  const currentActor = members.find((member) => member.id === 'mem_lin')!;
  const meeting = await defaultGateway.createMeeting('ws_nebula', {
    title: '季度行动事项复盘会',
    meetingDate: '2099-04-08',
    notes: '确认交付计划。',
    createdBy: currentActor.id,
  });
  if (action) {
    await defaultGateway.createMeetingAction('ws_nebula', meeting.id, {
      actorId: currentActor.id,
      title: action.title,
      assigneeId: currentActor.id,
      dueDate: action.dueDate,
      sourcePassage: '确认交付计划。',
    });
  }

  render(
    <MeetingActionsView
      workspaceId="ws_nebula"
      members={members}
      currentActor={currentActor}
      canEditTaskSchedule
      initialFocusedMeetingId={meeting.id}
      timeEntries={[]}
      onStartTimeEntry={vi.fn(async () => {})}
      onStopTimeEntry={vi.fn(async () => {})}
      onCreateTimeEntry={vi.fn(async () => {})}
      onUpdateTimeEntry={vi.fn(async () => {})}
      onDeleteTimeEntry={vi.fn(async () => {})}
      onRefreshTimeEntries={vi.fn(async () => {})}
    />,
  );

  return { currentActor, meeting };
}

async function readBlob(blob: Blob): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result));
    reader.onerror = () => reject(reader.error);
    reader.readAsText(blob);
  });
}

it('downloads a calendar containing the action title, due date, and usable assignee', async () => {
  const dueDate = '2099-04-15';
  const title = '整理客户反馈清单';
  const { currentActor } = await createMeetingFixture({ title, dueDate });

  fireEvent.click(await screen.findByTestId('action-items-ics-export'));

  await waitFor(() => expect(createObjectURL).toHaveBeenCalledOnce());
  const blob = createObjectURL.mock.calls[0][0];
  expect(blob.type).toBe('text/calendar;charset=utf-8');
  expect(downloadedLink?.download).toBe('季度行动事项复盘会-action-items.ics');
  expect(downloadedLink?.href).toBe('blob:meeting-action-items');
  const calendar = await readBlob(blob);
  expect(calendar).toContain(`SUMMARY:${title}`);
  expect(calendar).toContain(`DTSTART;VALUE=DATE:${dueDate.replace(/-/g, '')}`);
  expect(calendar).toContain(`DTEND;VALUE=DATE:20990416`);
  expect(calendar).toContain(`DESCRIPTION:负责人：${currentActor.name}`);
  expect(await screen.findByRole('status')).toHaveTextContent('会议行动项日历已导出。');
  await waitFor(
    () => expect(revokeObjectURL).toHaveBeenCalledWith('blob:meeting-action-items'),
    { timeout: 2_000 },
  );
});

it('shows the Chinese explanation when there are no action items to export', async () => {
  await createMeetingFixture();

  fireEvent.click(await screen.findByTestId('action-items-ics-export'));

  expect(await screen.findByRole('alert')).toHaveTextContent('没有带截止日期的行动项可导出为日历。');
  expect(createObjectURL).not.toHaveBeenCalled();
});

it('shows the Chinese explanation when all action items lack due dates', async () => {
  await createMeetingFixture({ title: '补充行动项截止时间', dueDate: '' });

  fireEvent.click(await screen.findByTestId('action-items-ics-export'));

  expect(await screen.findByRole('alert')).toHaveTextContent('没有带截止日期的行动项可导出为日历。');
  expect(createObjectURL).not.toHaveBeenCalled();
});
