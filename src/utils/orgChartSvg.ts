import type { TeamDirectoryProfile } from '../data/teamDirectory';

interface ChartNode {
  key: string;
  profile: TeamDirectoryProfile;
  parentKey: string | null;
  children: ChartNode[];
  nameLines: string[];
  roleLines: string[];
  depth: number;
  height: number;
  subtreeWidth: number;
  subtreeLeft: number;
  left: number;
  top: number;
}

function escapeXml(value: string): string {
  return value
    .replace(/[\u0000-\u0008\u000B\u000C\u000E-\u001F\uD800-\uDFFF\uFFFE\uFFFF]/gu, '\uFFFD')
    .replaceAll('&', '&amp;')
    .replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;')
    .replaceAll("'", '&apos;')
    .replaceAll('\r', '&#13;')
    .replaceAll('\n', '&#10;')
    .replaceAll('\t', '&#9;');
}

function wrapText(value: string, limit: number): string[] {
  const segments = typeof Intl.Segmenter === 'function'
    ? Array.from(new Intl.Segmenter(undefined, { granularity: 'grapheme' }).segment(value), (segment) => segment.segment)
    : Array.from(value);
  const lines: string[] = [];
  let currentLine: string[] = [];

  for (const segment of segments) {
    currentLine.push(segment);
    if (currentLine.length >= limit || /[\r\n]/.test(segment)) {
      lines.push(currentLine.join(''));
      currentLine = [];
    }
  }

  if (currentLine.length > 0 || lines.length === 0) {
    lines.push(currentLine.join(''));
  }

  return lines;
}

export function generateOrgChartSvg(
  profiles: TeamDirectoryProfile[],
  title = '团队成员与汇报关系图',
): string {
  const nodeWidth = 272;
  const siblingGap = 32;
  const rootGap = 56;
  const levelGap = 72;
  const padding = 32;
  const nodesByKey = new Map<string, ChartNode>();

  for (const profile of profiles) {
    const key = JSON.stringify([profile.workspaceId, profile.id]);
    if (nodesByKey.has(key)) continue;
    const nameLines = wrapText(profile.name, 14);
    const roleLines = wrapText(profile.role, 17);

    nodesByKey.set(key, {
      key,
      profile,
      parentKey: null,
      children: [],
      nameLines,
      roleLines,
      depth: 0,
      height: Math.max(100, 40 + nameLines.length * 22 + 8 + roleLines.length * 18),
      subtreeWidth: nodeWidth,
      subtreeLeft: 0,
      left: 0,
      top: 0,
    });
  }

  const nodes = [...nodesByKey.values()];
  const relationships: { manager: ChartNode; member: ChartNode }[] = [];

  for (const node of nodes) {
    if (node.profile.managerId === null) continue;
    const manager = nodesByKey.get(JSON.stringify([node.profile.workspaceId, node.profile.managerId]));
    if (!manager || manager === node) continue;
    node.parentKey = manager.key;
    relationships.push({ manager, member: node });
  }

  const settledKeys = new Set<string>();
  for (const node of nodes) {
    const chainKeys = new Set<string>();
    let currentNode: ChartNode | undefined = node;

    while (currentNode && !settledKeys.has(currentNode.key)) {
      if (chainKeys.has(currentNode.key)) {
        currentNode.parentKey = null;
        break;
      }
      chainKeys.add(currentNode.key);
      currentNode = currentNode.parentKey === null ? undefined : nodesByKey.get(currentNode.parentKey);
    }

    chainKeys.forEach((key) => settledKeys.add(key));
  }

  const roots: ChartNode[] = [];
  for (const node of nodes) {
    const parent = node.parentKey === null ? undefined : nodesByKey.get(node.parentKey);
    if (parent) parent.children.push(node);
    else roots.push(node);
  }

  const orderedNodes = [...roots];
  const levelHeights: number[] = [];
  for (let position = 0; position < orderedNodes.length; position += 1) {
    const node = orderedNodes[position];
    levelHeights[node.depth] = Math.max(levelHeights[node.depth] ?? 0, node.height);
    for (const child of node.children) {
      child.depth = node.depth + 1;
      orderedNodes.push(child);
    }
  }

  for (let position = orderedNodes.length - 1; position >= 0; position -= 1) {
    const node = orderedNodes[position];
    const childrenWidth = node.children.reduce((total, child) => total + child.subtreeWidth, 0)
      + Math.max(0, node.children.length - 1) * siblingGap;
    node.subtreeWidth = Math.max(nodeWidth, childrenWidth);
  }

  const forestWidth = roots.reduce((total, root) => total + root.subtreeWidth, 0)
    + Math.max(0, roots.length - 1) * rootGap;
  const returnRelationships = relationships.filter(({ manager, member }) => member.parentKey !== manager.key);
  const returnWidth = returnRelationships.length > 0 ? 32 + returnRelationships.length * 20 : 0;
  const width = Math.max(720, forestWidth + padding * 2 + returnWidth);
  const titleLines = wrapText(title, Math.max(1, Math.floor((width - padding * 2) / 26)));
  const descriptionTop = padding + titleLines.length * 34 + 12;
  const chartTop = descriptionTop + 60;
  const levelTops: number[] = [];
  let nextTop = chartTop;

  for (const levelHeight of levelHeights) {
    levelTops.push(nextTop);
    nextTop += levelHeight + levelGap;
  }

  let nextRootLeft = padding + Math.max(0, (width - padding * 2 - returnWidth - forestWidth) / 2);
  for (const root of roots) {
    root.subtreeLeft = nextRootLeft;
    nextRootLeft += root.subtreeWidth + rootGap;
  }

  for (const node of orderedNodes) {
    node.left = node.subtreeLeft + (node.subtreeWidth - nodeWidth) / 2;
    node.top = levelTops[node.depth];
    const childrenWidth = node.children.reduce((total, child) => total + child.subtreeWidth, 0)
      + Math.max(0, node.children.length - 1) * siblingGap;
    let childLeft = node.subtreeLeft + (node.subtreeWidth - childrenWidth) / 2;

    for (const child of node.children) {
      child.subtreeLeft = childLeft;
      childLeft += child.subtreeWidth + siblingGap;
    }
  }

  const chartBottom = levelHeights.length > 0 ? nextTop - levelGap : chartTop + 60;
  const height = chartBottom + padding + (returnRelationships.length > 0 ? levelGap / 3 : 0);
  const description = `${nodes.length} 位成员，${relationships.length} 条直接汇报关系；仅包含当前筛选成员，箭头由直属经理指向下属。`;
  let returnPosition = 0;

  const connections = relationships.map(({ manager, member }) => {
    const startHorizontal = manager.left + nodeWidth / 2;
    const startVertical = manager.top + manager.height;
    const endHorizontal = member.left + nodeWidth / 2;
    let path: string;

    if (member.parentKey === manager.key) {
      const bendVertical = manager.top + levelHeights[manager.depth] + levelGap / 2;
      path = `M ${startHorizontal} ${startVertical} V ${bendVertical} H ${endHorizontal} V ${member.top}`;
    } else {
      const laneHorizontal = width - padding - returnWidth + 32 + returnPosition * 20;
      const exitVertical = manager.top + levelHeights[manager.depth] + levelGap / 3;
      const entryVertical = member.top - levelGap / 3;
      path = `M ${startHorizontal} ${startVertical} V ${exitVertical} H ${laneHorizontal} V ${entryVertical} H ${endHorizontal} V ${member.top}`;
      returnPosition += 1;
    }

    return `<path class="reporting-line" data-reporting-from="${escapeXml(manager.profile.id)}" data-reporting-to="${escapeXml(member.profile.id)}" data-workspace-id="${escapeXml(member.profile.workspaceId)}" d="${path}" marker-end="url(#reporting-arrow)"/>`;
  }).join('\n');

  const cards = nodes.map((node) => {
    const textTop = node.top + (node.height - (node.nameLines.length * 22 + 8 + node.roleLines.length * 18)) / 2 + 16;
    const textLeft = node.left + 24;
    const name = node.nameLines.map((line, index) => `<tspan x="${textLeft}" y="${textTop + index * 22}">${escapeXml(line)}</tspan>`).join('');
    const role = node.roleLines.map((line, index) => `<tspan x="${textLeft}" y="${textTop + node.nameLines.length * 22 + 8 + index * 18}">${escapeXml(line)}</tspan>`).join('');

    return `<g data-member-id="${escapeXml(node.profile.id)}" data-workspace-id="${escapeXml(node.profile.workspaceId)}">
  <rect class="member-card" x="${node.left}" y="${node.top}" width="${nodeWidth}" height="${node.height}" rx="12"/>
  <text class="member-name" xml:space="preserve">${name}</text>
  <text class="member-role" xml:space="preserve">${role}</text>
</g>`;
  }).join('\n');

  const heading = titleLines.map((line, index) => `<tspan x="${padding}" y="${padding + 26 + index * 34}">${escapeXml(line)}</tspan>`).join('');
  const emptyState = nodes.length === 0
    ? `<text class="empty-state" x="${width / 2}" y="${chartTop + 24}" text-anchor="middle">当前筛选条件下暂无团队成员</text>`
    : '';

  return `<?xml version="1.0" encoding="UTF-8"?>
<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="${height}" viewBox="0 0 ${width} ${height}" role="img" aria-labelledby="org-chart-title org-chart-description">
  <title id="org-chart-title">${escapeXml(title)}</title>
  <desc id="org-chart-description">${escapeXml(description)}</desc>
  <style>
    text { font-family: system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif; }
    .chart-heading { fill: #172b4d; font-size: 26px; font-weight: 700; }
    .chart-description, .empty-state { fill: #526581; font-size: 14px; }
    .member-card { fill: #ffffff; stroke: #cbd5e1; stroke-width: 1.5; }
    .member-name { fill: #172b4d; font-size: 16px; font-weight: 600; }
    .member-role { fill: #526581; font-size: 13px; }
    .reporting-line { fill: none; stroke: #7086a5; stroke-width: 1.75; stroke-linejoin: round; }
  </style>
  <defs>
    <marker id="reporting-arrow" viewBox="0 0 8 8" refX="8" refY="4" markerWidth="7" markerHeight="7" orient="auto-start-reverse" markerUnits="userSpaceOnUse">
      <path d="M 0 0 L 8 4 L 0 8 Z" fill="#7086a5"/>
    </marker>
  </defs>
  <rect width="${width}" height="${height}" fill="#f4f7fb"/>
  <text class="chart-heading" xml:space="preserve">${heading}</text>
  <text class="chart-description" x="${padding}" y="${descriptionTop}">${nodes.length} 位成员 · ${relationships.length} 条直接汇报关系</text>
  <g aria-label="直接汇报关系">${connections}</g>
  <g aria-label="团队成员">${cards}</g>
  ${emptyState}
</svg>`;
}
