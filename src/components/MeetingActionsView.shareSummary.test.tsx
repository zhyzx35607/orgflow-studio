import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { createDefaultSeedBundle } from '../data/seedData';
import { defaultGateway } from '../services/gateway';
import { MeetingAction } from '../types/domain';
import { MeetingActionsView } from './MeetingActionsView';

let clipboardDescriptor: PropertyDescriptor | undefined;

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  localStorage.clear();
  if (clipboardDescriptor) {
    Object.defineProperty(navigator, 'clipboard', clipboardDescriptor);
    clipboardDescriptor = undefined;
  } else {
    Reflect.deleteProperty(navigator, 'clipboard');
  }
});

async function createShareSummaryFixture(notes: string, extraActions: Partial<MeetingAction>[] = []) {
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
  if (extraActions.length) {
    const savedMeetings = await defaultGateway.listMeetings('ws_nebula');
    const savedMeeting = savedMeetings.find((candidate) => candidate.id === meeting.id)!;
    const originalAction = savedMeeting.actions![0];
    vi.spyOn(defaultGateway, 'listMeetings').mockResolvedValue(savedMeetings.map((candidate) =>
      candidate.id === meeting.id ? {
        ...candidate,
        actions: [originalAction, ...extraActions.map((action, index) => ({
          ...originalAction,
          id: `followup_action_${index}`,
          ...action,
        }))],
      } : candidate,
    ));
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

  return { currentActor, meeting, members };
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

it('groups selected Markdown checklist items with explicit confirmation and source details', async () => {
  const notes = '整理客户反馈清单。梳理下一阶段计划。';
  const { currentActor, meeting } = await createShareSummaryFixture(notes, [{
    title: '梳理下一阶段计划',
    assigneeId: 'mem_zhou',
    assigneeName: '周牧野',
    dueDate: null as unknown as string,
    sourcePassage: '梳理下一阶段计划。',
  }, {
    title: '核对已有决策',
    sourcePassage: '整理客户反馈清单。',
  }]);

  const preview = await openShareSummaryPreview() as HTMLTextAreaElement;
  const groups = screen.getByRole('region', { name: '按负责人分组的行动项预览' });
  expect(within(groups).getAllByTestId('share-action-group')).toHaveLength(2);
  expect(preview.value).toContain(`## 负责人：${currentActor.name}`);
  expect(preview.value).toContain('- [ ] 梳理下一阶段计划（负责人：周牧野，截止时间：待确认）');
  expect(preview.value).toContain('来源原句：梳理下一阶段计划。');
  expect(preview.value).toContain('来源定位：已保存纪要原句');
  expect(preview.value).toContain(`来源会议：季度计划同步会（会议 ID：${meeting.id}）`);
  expect(preview.value).toContain('行动项 ID：followup_action_0');

  fireEvent.click(screen.getByRole('checkbox', { name: '加入分享摘要：梳理下一阶段计划' }));
  expect(preview.value.split('## 跟进清单\n')[1]).not.toContain('- [ ] 梳理下一阶段计划');
  expect(preview.value).toContain(notes);
  expect(within(groups).getAllByTestId('share-action-group')).toHaveLength(1);

  fireEvent.click(screen.getByRole('button', { name: '全选行动项' }));
  expect(within(groups).getAllByTestId('share-action-group')).toHaveLength(2);
  fireEvent.change(screen.getByRole('combobox', { name: '分享摘要中 梳理下一阶段计划 的负责人' }), {
    target: { value: '' },
  });
  expect(preview.value).toContain('## 负责人：未分配（待确认）');
  expect(preview.value).toContain('- [ ] 梳理下一阶段计划（负责人：未分配（待确认），截止时间：待确认）');

  fireEvent.click(screen.getByRole('button', { name: '清空选择' }));
  expect(preview.value).toContain('尚未选择行动项。');
  expect(preview.value.split('## 跟进清单\n')[1]).not.toContain('- [ ]');
  fireEvent.click(screen.getByRole('button', { name: '全选行动项' }));
  expect(preview.value.match(/^- \[ \]/gm)).toHaveLength(3);
});

it('copies local owner and date edits while preserving saved data and resets them when switching meetings', async () => {
  const { meeting, members } = await createShareSummaryFixture('确认本周完成客户反馈整理。');
  const savedMeeting = await defaultGateway.getMeeting('ws_nebula', meeting.id);
  const savedActions = await defaultGateway.listMeetingActions('ws_nebula');
  const writeText = vi.fn().mockResolvedValue(undefined);
  clipboardDescriptor = Object.getOwnPropertyDescriptor(navigator, 'clipboard');
  Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText } });

  const preview = await openShareSummaryPreview() as HTMLTextAreaElement;
  const otherMember = members.find((member) => member.id !== savedMeeting.actions![0].assigneeId)!;
  fireEvent.change(screen.getByRole('combobox', { name: '分享摘要中 整理客户反馈清单 的负责人' }), {
    target: { value: otherMember.id },
  });
  fireEvent.change(screen.getByLabelText('分享摘要中 整理客户反馈清单 的截止日期'), {
    target: { value: '2099-05-01' },
  });
  fireEvent.click(screen.getByRole('button', { name: '复制摘要' }));
  await waitFor(() => expect(writeText).toHaveBeenCalledWith(preview.value));
  expect(await screen.findByText('摘要已复制，可直接粘贴分享。')).toBeTruthy();
  expect(preview.value).toContain(`负责人：${otherMember.name}`);
  expect(preview.value).toContain('截止时间：2099-05-01');
  expect(await defaultGateway.getMeeting('ws_nebula', meeting.id)).toEqual(savedMeeting);
  expect(await defaultGateway.listMeetingActions('ws_nebula')).toEqual(savedActions);

  await act(async () => {
    fireEvent.click(screen.getByRole('button', { name: /平台上线准备会/ }));
  });
  await waitFor(() => {
    expect(screen.queryByRole('combobox', { name: '分享摘要中 整理客户反馈清单 的负责人' })).toBeNull();
  });
  await act(async () => {
    fireEvent.click(screen.getByRole('button', { name: /季度计划同步会/ }));
  });
  await screen.findByRole('combobox', { name: '分享摘要中 整理客户反馈清单 的负责人' });
  expect((screen.getByRole('combobox', { name: '分享摘要中 整理客户反馈清单 的负责人' }) as HTMLSelectElement).value)
    .toBe(savedMeeting.actions![0].assigneeId);
  expect((screen.getByLabelText('分享摘要中 整理客户反馈清单 的截止日期') as HTMLInputElement).value)
    .toBe('2099-04-15');
});

it('keeps multiline Markdown fields inside their checklist item and marks unavailable source locations', async () => {
  await createShareSummaryFixture('已保存的会议纪要。', [{
    title: '核对 [范围]\n## 注入标题',
    assigneeId: 'former_member',
    assigneeName: '历史成员\n## 附加分组',
    sourcePassage: '原纪要中未找到的 `引用`\n- [ ] 附加事项',
  }]);

  const preview = await openShareSummaryPreview() as HTMLTextAreaElement;
  const checklist = preview.value.split('## 跟进清单\n')[1];
  expect(checklist.match(/^- \[ \]/gm)).toHaveLength(2);
  expect(checklist.match(/^## 负责人：/gm)).toHaveLength(2);
  expect(checklist).toContain('核对 \\[范围\\] ## 注入标题');
  expect(checklist).toContain('来源定位：待确认');
  expect(checklist).toContain('来源原句：原纪要中未找到的 \\`引用\\` - \\[ \\] 附加事项');
});
