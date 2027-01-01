import { describe, expect, it } from 'vitest';
import {
  renderOverview, renderHypotheses, renderModels, renderPerformance, renderPaper, renderFindings,
  renderSystem, PERFORMANCE_METRICS, stateBanner,
} from '../render.js';
import { fmtPct, fmtBytes, fmtAge, NA } from '../format.js';

const NOW = Date.parse('2026-12-24T12:00:00Z');

describe('overview', () => {
  it('shows unavailable metrics as an em dash, never as zero', () => {
    const html = renderOverview({
      state: 'ok', service: 'online', published: {}, counts: { hypotheses_registered: null, experiments_running: 0 }, ollama: {},
    }, NOW);
    expect(html).toMatch(/Registered hypotheses<\/div><div class="rl-metric-value">—</);
    expect(html).toMatch(/Running experiments<\/div><div class="rl-metric-value">0</);
    expect(html).toContain('rl-na');
  });

  it('explains how to enable a disabled lab', () => {
    const html = renderOverview({ state: 'disabled', service: 'disabled', message: 'not enabled', published: {}, counts: {} }, NOW);
    expect(html).toContain('disabled on this server');
  });
});

describe('escaping of published research text', () => {
  it('never renders published strings as markup', () => {
    const payload = '<img src=x onerror=alert(1)>';
    const html = renderHypotheses({
      state: 'ok', page: { offset: 0, limit: 25, total: 1, next_offset: null },
      items: [{ id: 'H-1"><script>', title: payload, claim: payload, status: 'proposed', evidence_refs: [payload], integrity_warnings: [payload] }],
    }, new Set());
    expect(html).not.toContain('<img');
    expect(html).not.toContain('<script>');
    expect(html).toContain('&lt;img');
  });

  it('labels a hypothesis as unvalidated and supports persisted open state', () => {
    const resp = { state: 'ok', page: { offset: 0, limit: 25, total: 1, next_offset: null }, items: [{ id: 'H-1', title: 't', status: 'testing' }] };
    expect(renderHypotheses(resp, new Set())).toContain('not a validated finding');
    expect(renderHypotheses(resp, new Set(['H-1']))).toMatch(/<details[^>]*data-rid="H-1"[^>]* open/);
  });
});

describe('registries', () => {
  it('distinguishes an empty registry from unavailable data', () => {
    expect(renderHypotheses({ state: 'empty', items: [] }, new Set())).toContain('No hypotheses registered yet');
    expect(renderHypotheses({ state: 'unavailable', items: [], message: 'x' }, new Set())).toContain('No hypotheses published');
    expect(renderHypotheses({ state: 'invalid', items: [], message: 'bad file' }, new Set())).toContain('rejected');
  });

  it('flags findings without a trace', () => {
    const html = renderFindings({ state: 'ok', page: { offset: 0, limit: 25, total: 1, next_offset: null }, items: [{ id: 'F-1', kind: 'limitation', validation: 'unverified' }] }, new Set());
    expect(html).toContain('No hypothesis/experiment trace');
  });
});

describe('model evaluations', () => {
  it('never reports unscored responses as 0% accuracy and keeps errors separate', () => {
    const html = renderModels({
      state: 'ok', page: { offset: 0, limit: 25, total: 2, next_offset: null }, caveats: ['Benchmark accuracy does not imply financial profitability.'],
      items: [
        { id: 'a', model: 'm', benchmark: 'reasoning_v1', total: 18, passed: 0, failed: 0, errors: 0, unscored: 18, scored: 0, accuracy_scored: null, technical_error_rate: 0 },
        { id: 'b', model: 'm', benchmark: 'evidence_v1', total: 16, passed: 12, failed: 0, errors: 4, unscored: 0, scored: 12, accuracy_scored: 1, technical_error_rate: 0.25 },
      ],
    });
    expect(html).toContain('no scored');
    // The accuracy cell of an all-unscored row must be "no scored", never "0.0%".
    expect(html).not.toContain('(passed + failed)">0.0%');
    expect(html).toContain('100.0%');
    expect(html).toContain('25.0%');
    expect(html).toContain('does not imply financial profitability');
  });
});

describe('performance and paper trading', () => {
  it('does not fabricate any value for unimplemented metrics', () => {
    const html = renderPerformance({ state: 'unavailable', data: {} });
    expect((html.match(/Not computed/g) || []).length).toBe(PERFORMANCE_METRICS.length);
    expect(html).not.toMatch(/rl-metric-value">[\d.]/);
  });

  it('renders published metrics with confidence intervals', () => {
    const html = renderPerformance({ state: 'ok', data: { metrics: { precision: { value: 0.61, ci_low: 0.5, ci_high: 0.7, n: 120 }, sample_size: 120 } } });
    expect(html).toContain('61.0%');
    expect(html).toContain('CI 50.0% – 70.0%');
    expect(html).toContain('>120<');
  });

  it('always states that paper trading cannot execute orders', () => {
    for (const resp of [null, { state: 'disabled', data: {} }, { state: 'ok', data: { equity: 1000 } }]) {
      expect(renderPaper(resp)).toContain('Real order execution is disabled');
    }
    expect(renderPaper({ state: 'ok', data: {} })).toContain('No simulated trades yet');
  });
});

describe('system health', () => {
  it('does not assume planned data sources are connected', () => {
    const html = renderSystem({ backend: { status: 'ok' }, published: {}, ollama: { configured: false, loaded_models: [] } }, { state: 'unavailable', data: {} }, { service: 'unavailable', published: {} });
    expect(html).toContain('No data-source status published');
  });

  it('reports ollama reachability and GPU memory use when published', () => {
    const html = renderSystem({
      backend: { status: 'ok' },
      published: { cpu_percent: 41.5, memory: { used_bytes: 2 * 1024 ** 3, total_bytes: 8 * 1024 ** 3 }, gpu: { available: true, memory_used_bytes: 1024 ** 3, memory_total_bytes: 2 * 1024 ** 3 } },
      ollama: { configured: true, reachable: true, loaded_models: [{ name: 'qwen3.5:4b', size_bytes: 3e9, size_vram_bytes: 1e9 }] },
    }, { state: 'ok', data: { sources: [{ id: 'hl', name: 'Hyperliquid', status: 'connected' }] } }, { service: 'online', published: { active_model: 'qwen3.5:4b', queue: { running: 1, pending: 2 } } });
    expect(html).toContain('Reachable');
    expect(html).toContain('2.0 GiB');
    expect(html).toContain('1 running · 2 pending');
    expect(html).toContain('Hyperliquid');
  });
});

describe('format helpers', () => {
  it('treat missing values as unavailable', () => {
    expect(fmtPct(null)).toBe(NA);
    expect(fmtPct(undefined)).toBe(NA);
    expect(fmtPct(0)).toBe('0.0%');
    expect(fmtBytes(null)).toBe(NA);
    expect(fmtAge(null)).toBe(NA);
    expect(fmtAge(75)).toBe('1m 15s');
    expect(stateBanner({ state: 'ok' })).toBe('');
  });
});
