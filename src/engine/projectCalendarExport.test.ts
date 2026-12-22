import { describe, expect, it } from 'vitest';
import { Meeting, ProjectTask } from '../types/domain';
import { MilestoneCalendarFilters } from './milestoneCalendar';
import { ProjectCalendarResult, buildProjectCalendarExport, buildProjectCalendarIcs } from './projectCalendarExport';

const baseUrl = 'https://orgflow.example/app';
const now = new Date('2026-12-22T15:20:30.000Z');
const filters: MilestoneCalendarFilters = {
  projectId: 'all', assigneeId: 'all', status: 'all', startDate: '2027-01-01', endDate: '2027-01-07',
};

function project(changes: Partial<Meeting> = {}): Meeting {
  return {
    id: 'project/alpha', workspaceId: 'ws nebula', title: '星河;项目', meetingDate: '2027-01-01',
    notes: '', createdBy: 'mem_lin', createdAt: '', updatedAt: '', ...changes,
  };
}

function task(changes: Partial<ProjectTask> = {}): ProjectTask {
  return {
    id: 'task,one', workspaceId: 'ws nebula', meetingId: 'project/alpha', title: '交付\n复核',
    assigneeId: 'mem_lin', assigneeName: '林知夏', meetingTitle: '星河;项目', dueDate: '2027-01-01',
    sourcePassage: '', status: 'open', dependsOnTaskIds: [], createdAt: '', updatedAt: '', ...changes,
  };
}

function calendar(overrides: Partial<ProjectCalendarResult> = {}): ProjectCalendarResult {
  return {
    milestones: [{ project: project(), tasks: [], totalTasks: 0, completedTasks: 0 }],
    dueTasks: [task()],
    ...overrides,
  };
}

function unfold(value: string): string {
  return value.replace(/\r\n[ \t]/g, '');
}

function serializeProject(changes: Partial<Meeting>): string {
  return unfold(buildProjectCalendarIcs(calendar({
    milestones: [{ project: project(changes), tasks: [], totalTasks: 0, completedTasks: 0 }], dueTasks: [],
  }), baseUrl, now));
}

function propertyLines(value: string, name: string): string[] {
  return unfold(value).split('\r\n').filter((line) => line.startsWith(`${name}:`));
}

describe('项目日历 ICS 导出', () => {
  it('输出全天事件、项目标题、转义文本、真实 hash 详情链接和稳定 UID', () => {
    const first = unfold(buildProjectCalendarIcs(calendar(), baseUrl, now));
    const second = unfold(buildProjectCalendarIcs(calendar(), baseUrl, now));
    expect(first).toBe(second);
    expect(first).toContain('UID:ws%20nebula:project%2Falpha:milestone:project%2Falpha@orgflow-studio');
    expect(first).toContain('UID:ws%20nebula:project%2Falpha:task:task%2Cone@orgflow-studio');
    expect(first).toContain('DTSTART;VALUE=DATE:20270101\r\nDTEND;VALUE=DATE:20270102');
    expect(first).toContain('SUMMARY:星河\\;项目 · 里程碑');
    expect(first).toContain('SUMMARY:星河\\;项目 · 交付\\n复核');
    expect(first).toContain('URL:https://orgflow.example/app#workspace=ws+nebula&project=project%2Falpha&task=task%2Cone');
    expect(propertyLines(first, 'DTSTAMP')).toEqual(['DTSTAMP:20261222T152030Z', 'DTSTAMP:20261222T152030Z']);
    expect(first).toMatch(/^BEGIN:VCALENDAR\r\nVERSION:2\.0\r\n/);
    expect(first).toContain('END:VCALENDAR\r\n');
  });

  it('复用页面项目、负责人、日期边界筛选并排除完成、无截止日和其他工作区事项', () => {
    const projects = [project(), project({ id: 'other-project', title: '其他项目' }), project({ workspaceId: 'foreign' })];
    const tasks = [
      task({ id: 'start', title: '起点' }),
      task({ id: 'end', title: '终点', dueDate: '2027-01-07' }),
      task({ id: 'completed', title: '已完成', status: 'completed' }),
      task({ id: 'before', dueDate: '2026-12-31' }),
      task({ id: 'after', dueDate: '2027-01-08', startDate: '2027-01-02', endDate: '2027-01-06' }),
      task({ id: 'undated', dueDate: '', startDate: '2027-01-02', endDate: '2027-01-06' }),
      task({ id: 'invalid', dueDate: '2027-01-03T00:00:00Z' }),
      task({ id: 'other-assignee', assigneeId: 'mem_zhou' }),
      task({ id: 'other-project', meetingId: 'other-project' }),
      task({ id: 'foreign', workspaceId: 'foreign' }),
      task({ id: 'orphan', meetingId: 'missing' }),
    ];
    const original = structuredClone({ projects, tasks });
    const result = buildProjectCalendarExport({
      workspaceId: 'ws nebula', projects, tasks,
      filters: { ...filters, projectId: 'project/alpha', assigneeId: 'mem_lin' }, baseUrl, now,
    });
    expect(result.eventCount).toBe(3);
    expect(propertyLines(result.calendar, 'SUMMARY')).toEqual([
      'SUMMARY:星河\\;项目 · 里程碑', 'SUMMARY:星河\\;项目 · 起点', 'SUMMARY:星河\\;项目 · 终点',
    ]);
    expect({ projects, tasks }).toEqual(original);
  });

  it('项目里程碑在范围外时仍导出范围内的到期任务，不导出只有排期的任务', () => {
    const result = buildProjectCalendarExport({
      workspaceId: 'ws nebula', projects: [project({ meetingDate: '2027-02-01' })],
      tasks: [task(), task({ id: 'scheduled', dueDate: '', startDate: '2027-01-01', endDate: '2027-01-07' })],
      filters, baseUrl, now,
    });
    expect(result.eventCount).toBe(1);
    expect(result.calendar).not.toContain(':milestone:');
    expect(result.calendar).not.toContain('scheduled');
    expect(unfold(result.calendar)).toContain(':task:task%2Cone@orgflow-studio');
  });

  it('排除全部完成的里程碑，但没有关联任务的里程碑仍未完成', () => {
    const result = buildProjectCalendarExport({
      workspaceId: 'ws nebula', projects: [project(), project({ id: 'empty' })],
      tasks: [task({ status: 'completed' })], filters, baseUrl, now,
    });
    expect(result.eventCount).toBe(1);
    expect(unfold(result.calendar)).toContain(':empty:milestone:empty@orgflow-studio');
    expect(unfold(result.calendar)).not.toContain('project%2Falpha');
  });

  it('完成状态筛选沿用面板结果，但仍按项目完整进度和任务状态导出', () => {
    const result = buildProjectCalendarExport({
      workspaceId: 'ws nebula', projects: [project(), project({ id: 'completed-project', title: '已完成项目' })],
      tasks: [
        task({ status: 'completed' }), task({ id: 'still-open' }),
        task({ id: 'completed-only', meetingId: 'completed-project', status: 'completed' }),
      ],
      filters: { ...filters, status: 'completed' }, baseUrl, now,
    });
    expect(result.eventCount).toBe(1);
    expect(propertyLines(result.calendar, 'SUMMARY')).toEqual(['SUMMARY:星河\\;项目 · 里程碑']);
    expect(result.calendar).not.toContain('still-open');
    expect(result.calendar).not.toContain('已完成项目');
  });

  it('沿用负责人筛选对里程碑的既有匹配语义及项目全部任务的完成进度', () => {
    const result = buildProjectCalendarExport({
      workspaceId: 'ws nebula', projects: [project(), project({ id: 'empty' })],
      tasks: [task({ status: 'completed', dueDate: '2027-02-01' }), task({ id: 'other', assigneeId: 'mem_zhou' })],
      filters: { ...filters, assigneeId: 'mem_lin' }, baseUrl, now,
    });
    expect(result.eventCount).toBe(1);
    expect(propertyLines(result.calendar, 'SUMMARY')).toEqual(['SUMMARY:星河\\;项目 · 里程碑']);
  });

  it.each([
    ['2028-02-29', '20280301'], ['2027-02-28', '20270301'],
    ['2027-12-31', '20280101'], ['0099-12-31', '01000101'],
  ])('全天日期 %s 使用排他的次日结束 %s', (meetingDate, endDate) => {
    expect(serializeProject({ meetingDate })).toContain(`DTEND;VALUE=DATE:${endDate}\r\n`);
  });

  it('最大四位年份不生成无效的五位年份结束日期', () => {
    const result = serializeProject({ meetingDate: '9999-12-31' });
    expect(result).toContain('DTSTART;VALUE=DATE:99991231');
    expect(result).not.toContain('DTEND');
  });

  it.each([
    ['2027-01-01T09:30:00-05:00', '2027-01-01T10:15:00-05:00', '20270101T143000Z', '20270101T151500Z'],
    ['2027-01-01T09:30:00+08:00', '2027-01-01T10:15:00+08:00', '20270101T013000Z', '20270101T021500Z'],
    ['2027-03-14T01:30:00-05:00', '2027-03-14T03:30:00-04:00', '20270314T063000Z', '20270314T073000Z'],
    ['2027-01-01T09:30:00.123Z', '2027-01-01T10:15:00.456Z', '20270101T093000Z', '20270101T101500Z'],
  ])('保留明确时区的里程碑瞬间 %s', (startUtc, endUtc, start, end) => {
    const result = serializeProject({ startUtc, endUtc, organizerTimeZone: 'Asia/Shanghai' });
    expect(result).toContain(`DTSTART:${start}\r\nDTEND:${end}\r\n`);
    expect(result).not.toContain('VALUE=DATE');
  });

  it.each([undefined, '', 'invalid', '2027-01-01T09:30:00', '2027-01-01T08:00:00Z', '2027-01-01T09:30:00Z'])(
    '已有明确开始时间但结束时间 %s 缺失或无效时不捏造时长', (endUtc) => {
      const result = serializeProject({ startUtc: '2027-01-01T09:30:00Z', endUtc });
      expect(result).toContain('DTSTART:20270101T093000Z\r\n');
      expect(result).not.toContain('DTEND');
      expect(result).not.toContain('VALUE=DATE');
    },
  );

  it.each([
    '', '2027-01-01T09:30:00', '2027-02-30T09:30:00Z', '2027-01-01T24:00:00Z',
    '2027-01-01T09:60:00Z', '2027-01-01T09:30:60Z', '2027-01-01T09:30:00+25:00', '2027-01-01T09:30:00+01:60',
  ])('无明确时区或无效开始时间 %s 仅回退到已知项目日期', (startUtc) => {
    const result = serializeProject({ startUtc, endUtc: '2027-01-01T10:30:00Z' });
    expect(result).toContain('DTSTART;VALUE=DATE:20270101\r\nDTEND;VALUE=DATE:20270102');
    expect(result).not.toContain('DTSTART:');
  });

  it.each(['', 'not-a-date', '2027-02-29', '2027-02-30', '2027-13-01', '2027-1-01', '0000-01-01', '2027-01-01 ', '2027-01-01T00:00:00Z'])(
    '不输出无明确有效日期 %s 的事项', (date) => {
      const result = buildProjectCalendarIcs(calendar({
        milestones: [{ project: project({ meetingDate: date }), tasks: [], totalTasks: 0, completedTasks: 0 }],
        dueTasks: [task({ dueDate: date })],
      }), baseUrl, now);
      expect(result).not.toContain('BEGIN:VEVENT');
      expect(result).toMatch(/^BEGIN:VCALENDAR\r\n[\s\S]*END:VCALENDAR\r\n$/);
    },
  );

  it.each([
    { startDate: '2027-01-08', endDate: '2027-01-01' },
    { startDate: '2027-02-30', endDate: '' },
    { startDate: '', endDate: '2027-02-30' },
  ])('无效日期范围 $startDate 至 $endDate 返回零事件日历', (range) => {
    const result = buildProjectCalendarExport({
      workspaceId: 'ws nebula', projects: [project()], tasks: [task()], filters: { ...filters, ...range }, baseUrl, now,
    });
    expect(result.eventCount).toBe(0);
    expect(result.calendar).not.toContain('BEGIN:VEVENT');
  });

  it('UID 不随标题、日期或导出时间变化，并区分含点号标识、项目、工作区和事项类型', () => {
    const first = buildProjectCalendarIcs(calendar(), baseUrl, now);
    const changed = buildProjectCalendarIcs(calendar({
      milestones: [{ project: project({ title: '新项目', meetingDate: '2027-02-01' }), tasks: [], totalTasks: 0, completedTasks: 0 }],
      dueTasks: [task({ title: '新事项', dueDate: '2027-02-01' })],
    }), baseUrl, new Date('2027-01-01T00:00:00Z'));
    expect(propertyLines(first, 'UID')).toEqual(propertyLines(changed, 'UID'));
    const result = buildProjectCalendarIcs(calendar({
      milestones: [{ project: project({ id: 'same' }), tasks: [], totalTasks: 0, completedTasks: 0 }],
      dueTasks: [
        task({ id: 'same', meetingId: 'same' }),
        task({ id: 'same', meetingId: 'another' }),
        task({ id: 'same', workspaceId: 'another' }),
        task({ id: 'same', workspaceId: 'a.b', meetingId: 'c' }),
        task({ id: 'same', workspaceId: 'a', meetingId: 'b.c' }),
        task({ id: 'same', workspaceId: 'a:b', meetingId: 'c' }),
        task({ id: 'same', workspaceId: 'a', meetingId: 'b:c' }),
      ],
    }), baseUrl, now);
    expect(new Set(propertyLines(result, 'UID')).size).toBe(8);
  });

  it('URL 保持 URI 语义，特殊标识可还原为真实项目和任务定位参数', () => {
    const workspaceId = '工作区 /;?%#&=+:';
    const meetingId = '项目 /;?%#&=+:';
    const taskId = '任务 /;?%#&=+:';
    const result = buildProjectCalendarIcs(calendar({
      milestones: [], dueTasks: [task({ id: taskId, workspaceId, meetingId })],
    }), 'https://orgflow.example/app;view?locale=zh,en#previous', now);
    const link = propertyLines(result, 'URL')[0].slice(4);
    const url = new URL(link);
    const parameters = new URLSearchParams(url.hash.slice(1));
    expect(link).toContain('/app;view?locale=zh,en#');
    expect(link).not.toContain('\\;');
    expect(link).not.toContain('\\,');
    expect(parameters.get('workspace')).toBe(workspaceId);
    expect(parameters.get('project')).toBe(meetingId);
    expect(parameters.get('task')).toBe(taskId);
    expect(parameters.has('previous')).toBe(false);
  });

  it('中文及 emoji 文本逐码点按 UTF-8 折行，CRLF、转义与展开内容均保持准确', () => {
    const title = `交付\\路径,分号;\r\n复核\r确认\n${'任務🚀交付'.repeat(32)}`;
    const result = buildProjectCalendarIcs(calendar({ dueTasks: [task({ title })] }), baseUrl, now);
    for (const line of result.split('\r\n').filter(Boolean)) {
      expect(new TextEncoder().encode(line).length).toBeLessThanOrEqual(75);
    }
    expect(result.replace(/\r\n/g, '')).not.toMatch(/[\r\n]/);
    expect(result).toContain('\r\n ');
    expect(result).not.toContain('\uFFFD');
    expect(propertyLines(result, 'SUMMARY')[1]).toBe(
      `SUMMARY:星河\\;项目 · 交付\\\\路径\\,分号\\;\\n复核\\n确认\\n${'任務🚀交付'.repeat(32)}`,
    );
  });
});
