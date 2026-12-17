import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { createDefaultSeedBundle } from '../data/seedData';
import { defaultGateway } from '../services/gateway';
import { MeetingActionsView } from './MeetingActionsView';

let clipboardDescriptor: PropertyDescriptor | undefined;

afterEach(() => {
  cleanup();
  localStorage.clear();
  if (clipboardDescriptor) {
    Object.defineProperty(navigator, 'clipboard', clipboardDescriptor);
    clipboardDescriptor = undefined;
  } else {
    Reflect.deleteProperty(navigator, 'clipboard');
  }
});

async function createShareSummaryFixture(notes: string) {
  HTMLElement.prototype.scrollIntoView = vi.fn();
  defaultGateway.setMode('local');
  defaultGateway.resetLocalDemoData();
  const members = createDefaultSeedBundle().members.filter((member) => member.workspaceId === 'ws_nebula');
  const currentActor = members.find((member) => member.id === 'mem_lin')!;
  const meeting = await defaultGateway.createMeeting('ws_nebula', {
    title: '季度计划同步会',
    meetingDate: '2099-04-08',
    notes,
    createdBy: currentActor.id,
  });
  if (notes) {
    await defaultGateway.createMeetingAction('ws_nebula', meeting.id, {
      actorId: currentActor.id,
      title: '整理客户反馈清单',
      assigneeId: currentActor.id,
      dueDate: '2099-04-15',
      sourcePassage: notes,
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

async function openShareSummaryPreview() {
  fireEvent.click(await screen.findByRole('button', { name: '预览分享摘要' }));
  return screen.findByRole('textbox', { name: '分享摘要预览' });
}

it('previews saved meeting details and action owner and due date, not unsaved edits', async () => {
  const notes = '讨论本季度客户反馈，并明确后续跟进安排。';
  const { currentActor, meeting } = await createShareSummaryFixture(notes);
  fireEvent.change(await screen.findByRole('textbox', { name: '会议纪要正文' }), {
    target: { value: '尚未保存的纪要草稿。' },
  });

  const preview = await openShareSummaryPreview();
  expect((preview as HTMLTextAreaElement).readOnly).toBe(true);
  expect((preview as HTMLTextAreaElement).value).toContain('季度计划同步会');
  expect((preview as HTMLTextAreaElement).value).toContain('2099-04-08');
  expect((preview as HTMLTextAreaElement).value).toContain(notes);
  expect((preview as HTMLTextAreaElement).value).toContain('整理客户反馈清单');
  expect((preview as HTMLTextAreaElement).value).toContain(currentActor.name);
  expect((preview as HTMLTextAreaElement).value).toContain('2099-04-15');
  expect((preview as HTMLTextAreaElement).value).not.toContain('尚未保存的纪要草稿。');
  expect((await defaultGateway.getMeeting('ws_nebula', meeting.id)).notes).toBe(notes);
});

it('clearly explains when the meeting has no notes or action items to share', async () => {
  await createShareSummaryFixture('');

  await openShareSummaryPreview();
  expect(await screen.findByText(/(暂无|尚无|没有).*(纪要|内容|行动项)/)).toBeTruthy();
});

it('keeps the preview available and prompts manual copying when clipboard writing fails', async () => {
  const notes = '确认本周完成客户反馈整理。';
  await createShareSummaryFixture(notes);
  const writeText = vi.fn().mockRejectedValue(new Error('Clipboard unavailable'));
  clipboardDescriptor = Object.getOwnPropertyDescriptor(navigator, 'clipboard');
  Object.defineProperty(navigator, 'clipboard', {
    configurable: true,
    value: { writeText },
  });

  const preview = await openShareSummaryPreview();
  fireEvent.click(screen.getByRole('button', { name: '复制摘要' }));

  await waitFor(() => expect(writeText).toHaveBeenCalled());
  expect(await screen.findByText('当前浏览器无法直接复制，请手动选择下方摘要并复制。')).toBeTruthy();
  expect(screen.getByRole('textbox', { name: '分享摘要预览' })).toBe(preview);
  expect(writeText).toHaveBeenCalledWith((preview as HTMLTextAreaElement).value);
  expect((preview as HTMLTextAreaElement).readOnly).toBe(true);
});

it('confirms successful copying without changing the saved meeting or actions', async () => {
  const notes = '确认本周完成客户反馈整理。';
  const { meeting } = await createShareSummaryFixture(notes);
  const writeText = vi.fn().mockResolvedValue(undefined);
  clipboardDescriptor = Object.getOwnPropertyDescriptor(navigator, 'clipboard');
  Object.defineProperty(navigator, 'clipboard', {
    configurable: true,
    value: { writeText },
  });

  const preview = await openShareSummaryPreview();
  fireEvent.click(screen.getByRole('button', { name: '复制摘要' }));

  await waitFor(() => expect(writeText).toHaveBeenCalled());
  expect(await screen.findByText('摘要已复制，可直接粘贴分享。')).toBeTruthy();
  expect(writeText).toHaveBeenCalledWith((preview as HTMLTextAreaElement).value);
  expect((await defaultGateway.getMeeting('ws_nebula', meeting.id)).notes).toBe(notes);
  expect((await defaultGateway.listMeetingActions('ws_nebula')).filter((action) => action.meetingId === meeting.id)).toHaveLength(1);
});
