/** @vitest-environment jsdom */
import { beforeEach, afterEach, describe, expect, it, vi } from 'vitest';

const deferred = () => { let resolve, reject; const promise = new Promise((a, b) => { resolve = a; reject = b; }); return { promise, resolve, reject }; };
const response = (data, status = 200) => ({ ok: status < 400, status, json: async () => data, text: async () => JSON.stringify(data) });
const doc = (revision = 0) => ({ version: 1, revision, slots: Array.from({ length: 4 }, (_, index) => ({ index, colors: null })) });
const pos = (coin, szi = '1') => ({ position: { coin, szi } });

beforeEach(() => {
  vi.resetModules(); vi.restoreAllMocks();
  window.__PEZ_CONFIG__ = { apiBaseUrl: '' };
  document.body.innerHTML = '';
});
afterEach(() => { vi.useRealTimers(); });

describe('builder position ordering', () => {
  it('rejects a late REST poll and its compatibility alias after a newer empty close', async () => {
    const { AppState } = await import('../../state/store.js');
    const { handleBuilderPositions, handleXyzPositions } = await import('../stream-handler.js');
    AppState.account.state = { assetPositions: [pos('BTC'), pos('xyz:CL')] };
    handleBuilderPositions({ dex: 'xyz', asOf: 200, fresh: true, assetPositions: [] });
    expect(handleBuilderPositions({ dex: 'xyz', asOf: 100, assetPositions: [pos('xyz:CL')] })).toBeNull();
    expect(handleXyzPositions({ asOf: 100, assetPositions: [pos('xyz:CL')] })).toBeNull();
    expect(handleXyzPositions({ assetPositions: [pos('xyz:CL')] })).toBeNull();
    expect(AppState.account.state.assetPositions.map(p => p.position.coin)).toEqual(['BTC']);
  });
  it('retains newer per-DEX stream data through older REST account snapshots', async () => {
    const { normalizeRestAccountState, normalizeStreamAccountState } = await import('../../state/account-state.js');
    const previous = { assetPositions: [pos('BTC'), pos('abc:X', '2')], builderDexFreshness: { abc: { asOf: 200, fresh: true } } };
    const next = normalizeRestAccountState({ assetPositions: [pos('ETH'), pos('abc:X', '1')], builderDexFreshness: { abc: { asOf: 100, fresh: true } } }, previous);
    expect(next.assetPositions.map(p => [p.position.coin, p.position.szi])).toEqual([['ETH', '1'], ['abc:X', '2']]);
    const stream = normalizeStreamAccountState({ assetPositions: [] }, previous);
    expect(stream.assetPositions.map(p => p.position.coin)).toEqual(['abc:X']);
    const closed = normalizeRestAccountState({ assetPositions: [], builderDexFreshness: { abc: { asOf: 300, fresh: true } } }, previous);
    expect(closed.assetPositions).toEqual([]);
  });
});

describe('palette write ordering', () => {
  it('serializes two clicked palettes without losing the first slot', async () => {
    let stored = doc();
    global.fetch = vi.fn(async (_url, options = {}) => {
      if (options.method === 'PUT') { stored = JSON.parse(options.body); stored.revision += 1; }
      return response(structuredClone(stored));
    });
    const service = await import('../color-palette-templates.js');
    const { setPaletteColor } = await import('../color-palette.js');
    await service.loadColorTemplates();
    setPaletteColor('bullish', '#112233'); const first = service.saveColorTemplate(0);
    setPaletteColor('bullish', '#445566'); const second = service.saveColorTemplate(1);
    expect(await Promise.all([first, second])).toEqual([true, true]);
    expect(stored.slots[0].colors.bullish).toBe('#112233');
    expect(stored.slots[1].colors.bullish).toBe('#445566');
    expect(stored.revision).toBe(2);
  });
  it('rebases only the edited slot after another tab saves', async () => {
    let stored = doc(); let conflict = true;
    global.fetch = vi.fn(async (_url, options = {}) => {
      if (options.method === 'PUT') {
        if (conflict) { conflict = false; stored.revision = 1; stored.slots[1].colors = { bullish: '#aabbcc' }; return response({ error: 'conflict' }, 409); }
        const incoming = JSON.parse(options.body); expect(incoming.revision).toBe(1); stored = incoming; stored.revision++;
      }
      return response(structuredClone(stored));
    });
    const service = await import('../color-palette-templates.js');
    await service.loadColorTemplates();
    expect(await service.saveColorTemplate(0)).toBe(true);
    expect(stored.slots[1].colors.bullish).toBe('#aabbcc');
  });
  it('does not let a GET begun during a PUT rewind the saved document', async () => {
    const put = deferred(), get = deferred(); let reads = 0;
    global.fetch = vi.fn((_url, options = {}) => options.method === 'PUT' ? put.promise : ++reads === 1 ? Promise.resolve(response(doc())) : get.promise);
    const service = await import('../color-palette-templates.js');
    await service.loadColorTemplates();
    const save = service.saveColorTemplate(0); await Promise.resolve();
    const load = service.loadColorTemplates({ force: true });
    const saved = doc(1); saved.slots[0].colors = { bullish: '#aabbcc' };
    put.resolve(response(saved)); expect(await save).toBe(true);
    get.resolve(response(doc())); await load;
    expect(service.getColorTemplates()[0].colors.bullish).toBe('#aabbcc');
  });
  it('does not overwrite an unread legacy revision-zero document after GET fails', async () => {
    global.fetch = vi.fn(async (_url, options = {}) => {
      if (options.method === 'PUT') return response(doc(1));
      throw new Error('read failed');
    });
    const service = await import('../color-palette-templates.js');
    expect(await service.saveColorTemplate(0)).toBe(false);
    expect(global.fetch.mock.calls.some(([, options]) => options?.method === 'PUT')).toBe(false);
  });
  it('keeps confirmed slots intact after a failed save', async () => {
    const stored = doc(1); stored.slots[0].colors = { bullish: '#aabbcc' };
    global.fetch = vi.fn(async (_url, options = {}) => response(options.method === 'PUT' ? { error: 'disk failure' } : stored, options.method === 'PUT' ? 500 : 200));
    const service = await import('../color-palette-templates.js'); await service.loadColorTemplates();
    expect(await service.clearColorTemplate(0)).toBe(false);
    expect(service.getColorTemplates()[0].colors.bullish).toBe('#aabbcc');
  });
});

describe('funding history display', () => {
  it('shows newest hourly entries and a correctly scaled simple APR', async () => {
    document.body.innerHTML = '<div id="fundingTable"></div>';
    const { AppState } = await import('../../state/store.js'); AppState.trading.currentCoin = 'BTC';
    global.fetch = vi.fn(async () => response(Array.from({ length: 25 }, (_, index) => ({ time: 1700000000000 + index * 3600000, fundingRate: '0.0001' }))));
    const { renderFundingTable } = await import('../../render/funding.js'); await renderFundingTable();
    const rows = [...document.querySelectorAll('tbody tr')];
    expect(rows).toHaveLength(20); expect(rows[0].textContent).toContain('87.60%');
    expect(rows[0].textContent).toContain(new Date(1700000000000 + 24 * 3600000).toLocaleString());
    expect(document.querySelector('thead').textContent).toContain('APR');
  });
  it('cannot paint the previous coin after navigation', async () => {
    document.body.innerHTML = '<div id="fundingTable">new coin</div>';
    const { AppState } = await import('../../state/store.js'); AppState.trading.currentCoin = 'BTC';
    const pending = deferred(); global.fetch = vi.fn(() => pending.promise);
    const { renderFundingTable } = await import('../../render/funding.js'); const work = renderFundingTable();
    AppState.trading.currentCoin = 'ETH'; pending.resolve(response([])); await work;
    expect(document.getElementById('fundingTable').textContent).toBe('new coin');
  });
});

it('does not return BTC journal entries when an ETH filter fails', async () => {
  global.fetch = vi.fn().mockResolvedValueOnce(response({ entries: [{ coin: 'BTC' }] })).mockRejectedValueOnce(new Error('offline'));
  vi.spyOn(console, 'warn').mockImplementation(() => {});
  const { fetchJournalExecutions } = await import('../execution-journal-service.js');
  await fetchJournalExecutions({ coin: 'BTC' }); expect(await fetchJournalExecutions({ coin: 'ETH' })).toEqual([]);
});

it('preserves running state when stop and status requests fail', async () => {
  document.body.innerHTML = '<button id="botToggleBtn"></button><div id="botRuntimeStatus"></div>';
  const { applyBotStatus, botStop } = await import('../bot.js');
  applyBotStatus({ running: true }); global.fetch = vi.fn(async () => response({ error: 'offline' }, 503));
  await botStop(); expect(document.getElementById('botToggleBtn').textContent).toBe('STOP');
});

it('disables start while canonical bot cleanup is pending', async () => {
  document.body.innerHTML = '<button id="botToggleBtn"></button><div id="botRuntimeStatus"></div>';
  global.fetch = vi.fn(async () => response({ running: false, stopping: true, orderIds: [1] }, 202));
  const { botStop } = await import('../bot.js'); await botStop();
  expect(document.getElementById('botToggleBtn').textContent).toBe('STOPPING');
  expect(document.getElementById('botToggleBtn').disabled).toBe(true);
  expect(document.getElementById('botRuntimeStatus').textContent).toContain('cleanup pending');
});
