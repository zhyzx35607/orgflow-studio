import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { TeamDirectoryProfile } from '../data/teamDirectory';
import { TeamDirectoryView } from './TeamDirectoryView';

const originalCreateObjectURL = Object.getOwnPropertyDescriptor(URL, 'createObjectURL');
const originalRevokeObjectURL = Object.getOwnPropertyDescriptor(URL, 'revokeObjectURL');
const createObjectURL = vi.fn((_blob: Blob) => 'blob:team-roster-export');
const revokeObjectURL = vi.fn();
let downloadedLink: HTMLAnchorElement | undefined;

function makeProfile(id: string, name: string, changes: Partial<TeamDirectoryProfile> = {}): TeamDirectoryProfile {
  return {
    id, name, workspaceId: 'ws_export', role: 'Platform engineer', team: 'Platform',
    location: 'Shanghai', skills: ['TypeScript'], contactPreferences: ['Email'],
    email: `${id}@example.test`, managerId: 'manager', timezone: 'Asia/Shanghai', workingHours: [],
    ...changes,
  };
}

const profiles = [
  makeProfile('manager', 'Morgan Lee', { role: 'Engineering manager', managerId: null }),
  makeProfile('target', 'Alex Chen'),
  makeProfile('query_mismatch', 'Sam Blake'),
  makeProfile('location_mismatch', 'Alex Singh', { location: 'Shenzhen' }),
  makeProfile('skill_mismatch', 'Alex Taylor', { skills: ['Python'] }),
  makeProfile('team_mismatch', 'Alex Wong', { team: 'Design' }),
  makeProfile('foreign', 'Alex Foreign', { workspaceId: 'ws_other' }),
];

const emptyWorkloadProps = {
  workloadMembers: [],
  workloadTasks: [],
  workloadSelectedProjectId: 'all',
  onWorkloadSelectProject: vi.fn(),
  workloadSelectedMemberId: 'all',
  onWorkloadSelectMember: vi.fn(),
  workloadLoading: false,
  workloadError: '',
  onWorkloadRefresh: vi.fn(),
  onOpenWorkloadTask: vi.fn(),
};

beforeEach(() => {
  window.history.replaceState(null, '', '#directory/ws_export/profile/manager');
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
  window.history.replaceState(null, '', '/');
  if (originalCreateObjectURL) Object.defineProperty(URL, 'createObjectURL', originalCreateObjectURL);
  else Reflect.deleteProperty(URL, 'createObjectURL');
  if (originalRevokeObjectURL) Object.defineProperty(URL, 'revokeObjectURL', originalRevokeObjectURL);
  else Reflect.deleteProperty(URL, 'revokeObjectURL');
  vi.restoreAllMocks();
});

it.each([
  {
    filterName: 'search',
    selectedProfile: true,
    query: 'alex',
    team: '',
    location: '',
    skill: '',
    expectedNames: ['Alex Chen', 'Alex Singh', 'Alex Taylor', 'Alex Wong'],
  },
  {
    filterName: 'combined search, location, and skill',
    selectedProfile: true,
    query: 'alex',
    team: '',
    location: 'Shanghai',
    skill: 'TypeScript',
    expectedNames: ['Alex Chen', 'Alex Wong'],
  },
  {
    filterName: 'combined search, team, location, and skill',
    selectedProfile: true,
    query: 'alex',
    team: 'Platform',
    location: 'Shanghai',
    skill: 'TypeScript',
    expectedNames: ['Alex Chen'],
  },
  {
    filterName: 'unselected directory home',
    selectedProfile: false,
    query: '',
    team: '',
    location: '',
    skill: '',
    expectedNames: ['Morgan Lee', 'Alex Chen', 'Sam Blake', 'Alex Singh', 'Alex Taylor', 'Alex Wong'],
  },
])('exports only the active workspace $filterName results as a downloadable SVG', async ({ selectedProfile, query, team, location, skill, expectedNames }) => {
  if (!selectedProfile) window.history.replaceState(null, '', '#directory/ws_export');
  render(<TeamDirectoryView workspaceId="ws_export" profiles={profiles} {...emptyWorkloadProps} />);
  if (!selectedProfile) expect(screen.queryByText('Employee profile')).toBeNull();
  if (query) fireEvent.change(screen.getByLabelText('Search teammates'), { target: { value: query } });
  if (team) fireEvent.change(screen.getByLabelText('Filter by team'), { target: { value: team } });
  if (location) fireEvent.change(screen.getByLabelText('Filter by location'), { target: { value: location } });
  if (skill) fireEvent.change(screen.getByLabelText('Filter by skill'), { target: { value: skill } });
  if (team) await waitFor(() => expect(screen.queryByText('Employee profile')).toBeNull());
  await waitFor(() => expect(screen.getAllByRole('listitem')).toHaveLength(expectedNames.length));

  fireEvent.click(screen.getByRole('button', { name: '导出 SVG' }));

  expect(createObjectURL).toHaveBeenCalledOnce();
  const blob = createObjectURL.mock.calls[0][0];
  expect(blob).toBeInstanceOf(Blob);
  expect(blob.type).toMatch(/^image\/svg\+xml(?:;|$)/);
  expect(downloadedLink?.download).toMatch(/^orgflow-team-\d{4}-\d{2}-\d{2}\.svg$/);
  expect(downloadedLink?.href).toBe('blob:team-roster-export');
  expect(downloadedLink?.isConnected).toBe(false);
  const source = await new Promise<string>((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result));
    reader.onerror = () => reject(reader.error);
    reader.readAsText(blob);
  });
  const svgDocument = new DOMParser().parseFromString(source, 'image/svg+xml');
  expect(svgDocument.querySelector('parsererror')).toBeNull();
  expect(svgDocument.documentElement.localName).toBe('svg');
  expect(svgDocument.documentElement.namespaceURI).toBe('http://www.w3.org/2000/svg');
  for (const profile of profiles) {
    if (expectedNames.includes(profile.name)) expect(svgDocument.documentElement.textContent).toContain(profile.name);
    else expect(svgDocument.documentElement.textContent).not.toContain(profile.name);
  }
  await waitFor(() => expect(revokeObjectURL).toHaveBeenCalledOnce());
  expect(revokeObjectURL).toHaveBeenCalledWith('blob:team-roster-export');
});

it('disables SVG export when the filters have no results', () => {
  render(<TeamDirectoryView workspaceId="ws_export" profiles={profiles} {...emptyWorkloadProps} />);
  fireEvent.change(screen.getByLabelText('Search teammates'), { target: { value: 'no matching teammate' } });
  expect(screen.getByText('No teammates match these filters.')).toBeTruthy();
  const exportButton = screen.getByRole<HTMLButtonElement>('button', { name: '导出 SVG' });
  expect(exportButton.disabled).toBe(true);

  fireEvent.click(exportButton);

  expect(createObjectURL).not.toHaveBeenCalled();
  expect(downloadedLink).toBeUndefined();
  expect(revokeObjectURL).not.toHaveBeenCalled();
});
