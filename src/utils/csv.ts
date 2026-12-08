export function escapeCsvCell(value: string | number): string {
  const text = String(value);
  const safeText = typeof value === 'string' && /^[\u0000-\u0020]*[=+\-@]/.test(value)
    ? `'${text}`
    : text;
  return `"${safeText.replaceAll('"', '""')}"`;
}
