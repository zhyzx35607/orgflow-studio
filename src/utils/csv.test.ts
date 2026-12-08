import { describe, expect, it } from 'vitest';
import { escapeCsvCell } from './csv';

describe('escapeCsvCell', () => {
  it('keeps formula-like text inert while preserving CSV quote escaping', () => {
    expect(escapeCsvCell(' =HYPERLINK("https://example.invalid")'))
      .toBe('"\' =HYPERLINK(""https://example.invalid"")"');
    expect(escapeCsvCell('普通项目')).toBe('"普通项目"');
  });
});
