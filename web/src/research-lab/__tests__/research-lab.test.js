// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { createResearchLab, POLL_INTERVAL_MS } from '../research-lab.js';

const SHELL = `
<button id="researchLabBtn" aria-expanded="false"></button>
<section id="researchLab" hidden aria-hidden="true">
  <span id="rlFreshness"></span><button id="rlClose"></button>
  <nav id="rlTabs"></nav><div id="rlToolbar"></div><main id="rlPanel"></main>
</section>`;

const status = (extra = {}) => ({
  api_version: 1, state: 'ok', service: 'online', published: { active_model: 'qwen3.5:4b' },
  counts: { hypotheses_registered: 3, experiments_running: 0 }, latest_activity: null, ollama: {},
  freshness: { generated_at: '2026-12-24T11:59:50Z', age_seconds: 10, stale: false, stale_after_seconds: 300 }, ...extra,
});

function setup(handler) {
  document.body.innerHTML = SHELL;
  const calls = [];
  const apiGet = vi.fn(async (url, opts) => {
    calls.push(url);
    return handler(url, opts);
  });
  const timers = [];
  const lab = createResearchLab({
    initialTab: 'overview', doc: document, apiGet, now: () => Date.parse('2026-12-24T12:00:00Z'),
    setIntervalFn: (fn, ms) => { timers.push({ fn, ms, cleared: false }); return timers.length - 1; },
    clearIntervalFn: (id) => { if (timers[id]) timers[id].cleared = true; },
  });
  return { lab, calls, apiGet, timers };
}

const flush = () => new Promise((r) => setTimeout(r, 0));

describe('Research Lab controller', () => {
  beforeEach(() => { Object.defineProperty(document, 'hidden', { value: false, configurable: true }); });
  afterEach(() => { document.body.innerHTML = ''; });

  it('does nothing until opened, then fetches status once and renders it', async () => {
    const { lab, calls } = setup(() => status());
    expect(calls).toHaveLength(0);
    lab.open();
    await flush();
    expect(calls).toEqual(['/api/research/status']);
    expect(document.getElementById('researchLab').hidden).toBe(false);
    expect(document.getElementById('rlPanel').textContent).toContain('qwen3.5:4b');
    expect(document.getElementById('researchLabBtn').getAttribute('aria-expanded')).toBe('true');
  });

  it('never overlaps polling requests', async () => {
    let release;
    const gate = new Promise((r) => { release = r; });
    const { lab, apiGet } = setup(async () => { await gate; return status(); });
    lab.open();
    await flush();
    await lab.refresh();
    await lab.refresh();
    expect(apiGet).toHaveBeenCalledTimes(1);
    release();
    await flush();
  });

  it('polls only while open and visible, and stops timers on close', async () => {
    const { lab, calls, timers } = setup(() => status());
    lab.open();
    await flush();
    expect(timers.some((t) => t.ms === POLL_INTERVAL_MS && !t.cleared)).toBe(true);
    const poll = timers.find((t) => t.ms === POLL_INTERVAL_MS);
    Object.defineProperty(document, 'hidden', { value: true, configurable: true });
    poll.fn();
    await flush();
    expect(calls).toHaveLength(1); // hidden page: tick skipped
    Object.defineProperty(document, 'hidden', { value: false, configurable: true });
    poll.fn();
    await flush();
    expect(calls).toHaveLength(2);
    lab.close();
    expect(timers.every((t) => t.cleared)).toBe(true);
    expect(document.getElementById('researchLab').hidden).toBe(true);
  });

  it('fetches only the active tab alongside status', async () => {
    const { lab, calls } = setup((url) => (url.startsWith('/api/research/hypotheses')
      ? { state: 'empty', items: [], page: { offset: 0, limit: 25, total: 0, next_offset: null } } : status()));
    lab.open();
    await flush();
    calls.length = 0;
    lab._setTab('hypotheses');
    await flush();
    expect(calls).toEqual(['/api/research/status', '/api/research/hypotheses?limit=25&offset=0', '/api/research/hypothesis-engine']);
    expect(document.getElementById('rlPanel').textContent).toContain('Independent test progress unavailable');
    expect(document.getElementById('rlPanel').textContent).toContain('No hypotheses registered yet');
  });

  it('requests activity incrementally with after_seq after the first load', async () => {
    const ev = (seq) => ({ seq, ts: '2026-12-24T11:59:00Z', type: 'inference.started', component: 'agent', status: 'started', message: `m${seq}` });
    let round = 0;
    const { lab, calls } = setup((url) => {
      if (!url.startsWith('/api/research/activity')) return status();
      round += 1;
      return round === 1
        ? { state: 'ok', items: [ev(2), ev(1)], latest_seq: 2, next_before_seq: null, freshness: {} }
        : { state: 'ok', items: [ev(3)], latest_seq: 3, next_before_seq: null, freshness: {} };
    });
    lab.open();
    await flush();
    lab._setTab('activity');
    await flush();
    await lab.refresh({ force: true });
    expect(calls.filter((c) => c.startsWith('/api/research/activity'))).toEqual([
      '/api/research/activity?limit=50', '/api/research/activity?limit=50&after_seq=2']);
    const text = document.getElementById('rlPanel').textContent;
    expect(text).toContain('m3');
    expect(text).toContain('m1');
    expect(lab.state.activity.items.map((e) => e.seq)).toEqual([3, 2, 1]);
  });

  it('keeps the last data and reports a stale backend when a request fails', async () => {
    let fail = false;
    const { lab } = setup(() => { if (fail) { const e = new Error('x'); e.status = 502; throw e; } return status(); });
    lab.open();
    await flush();
    fail = true;
    await lab.refresh({ force: true });
    const panel = document.getElementById('rlPanel').textContent;
    expect(panel).toContain('Cannot reach the JEV backend');
    expect(panel).toContain('qwen3.5:4b');
    expect(document.getElementById('rlFreshness').textContent).toContain('stale');
  });

  it('explains authorization failures', async () => {
    const { lab } = setup(() => { const e = new Error('401'); e.status = 401; throw e; });
    lab.open();
    await flush();
    expect(document.getElementById('rlPanel').textContent).toContain('Not authorized');
  });

  it('does not rebuild the DOM when published data is unchanged', async () => {
    const { lab } = setup(() => status());
    lab.open();
    await flush();
    const panel = document.getElementById('rlPanel');
    const marker = document.createElement('i');
    marker.id = 'marker';
    panel.appendChild(marker);
    await lab.refresh({ force: true });
    expect(document.getElementById('marker')).not.toBeNull();
  });

  it('closes on Escape and returns focus to the launcher', async () => {
    const { lab } = setup(() => status());
    lab.open();
    await flush();
    document.getElementById('researchLab').dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
    expect(lab.state.open).toBe(false);
    expect(document.activeElement.id).toBe('researchLabBtn');
  });

  it('debounces text filters and resets paging', async () => {
    vi.useFakeTimers();
    try {
      const { lab, calls } = setup((url) => (url.startsWith('/api/research/hypotheses')
        ? { state: 'ok', items: [], page: { offset: 0, limit: 25, total: 0, next_offset: null } } : status()));
      lab.open();
      await vi.advanceTimersByTimeAsync(0);
      lab._setTab('hypotheses');
      await vi.advanceTimersByTimeAsync(0);
      calls.length = 0;
      const input = document.querySelector('[data-rl-filter="q"]');
      for (const v of ['f', 'fu', 'fund']) { input.value = v; input.dispatchEvent(new Event('input', { bubbles: true })); }
      await vi.advanceTimersByTimeAsync(100);
      expect(calls).toHaveLength(0);
      await vi.advanceTimersByTimeAsync(300);
      expect(calls.filter((c) => c.includes('hypotheses'))).toEqual(['/api/research/hypotheses?limit=25&offset=0&q=fund']);
    } finally { vi.useRealTimers(); }
  });
});
