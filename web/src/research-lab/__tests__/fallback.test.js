import { describe, expect, it } from 'vitest';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, resolve } from 'node:path';
import { project, SECTIONS } from '../fallback.js';

const here = dirname(fileURLToPath(import.meta.url));
const fx = (n) => JSON.parse(readFileSync(resolve(here, 'fixtures', n), 'utf8'));

describe('client-side projection matches the Go server projection exactly', () => {
  const paper = { api_version: 1, state: 'ok', freshness: {}, ...fx('paper_trading_published.json') };
  for (const [section, file] of [['portfolios', 'api-portfolios.json'], ['central', 'api-central.json'], ['hypothesis-engine', 'api-hypothesis-engine.json'], ['learning', 'api-learning.json']]) {
    it(section, () => {
      const local = project(paper, section).data;
      const server = fx(file).data;
      expect(local).toEqual(server);
    });
  }
  it('does not default absent paths and pins research-only execution', () => {
    const p = project({ state: 'ok', data: { equity: 1 } }, 'portfolios').data;
    expect('funding_total_usd' in p).toBe(false);
    expect(p.real_execution_enabled).toBe(false);
    expect(Object.keys(SECTIONS)).toEqual(['portfolios', 'central', 'hypothesis-engine', 'learning']);
    expect(project(null, 'portfolios')).toBeNull();
    expect(project({ data: {} }, 'nope')).toBeNull();
  });
});
