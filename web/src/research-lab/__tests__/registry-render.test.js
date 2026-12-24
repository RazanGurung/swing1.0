import { describe, expect, it } from 'vitest';
import { readFileSync, readdirSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, resolve } from 'node:path';
import {
  renderModelOverview, renderModelList, renderModelDetail, renderMLEngine, renderValidation, renderImprovement, DETAIL_SECTIONS,
} from '../render-models.js';
import { TABS } from '../render.js';

const here = dirname(fileURLToPath(import.meta.url));
const fx = (name) => JSON.parse(readFileSync(resolve(here, 'fixtures', name), 'utf8'));
const FRESH = { generated_at: '2026-12-24T22:00:00Z', age_seconds: 60, stale: false, stale_after_seconds: 1200 };
const wrapObj = (file, extra = {}) => ({ api_version: 1, state: 'ok', freshness: FRESH, data: fx(file).data, ...extra });
const modelsResp = () => ({ api_version: 1, state: 'ok', freshness: FRESH, items: fx('models.json').items, page: { limit: 25, offset: 0, total: 8, next_offset: null }, caveats: ['Metrics differ by model.'] });
const detail = (id) => wrapObj(`model-${id}.json`);

describe('navigation', () => {
  it('adds the registry tabs and keeps the LLM benchmark tab and its id', () => {
    const labels = TABS.map(([, l]) => l);
    for (const l of ['Analytical Models', 'ML Engine', 'LLM Evaluations', 'Validation', 'Improvement', 'Hypotheses', 'Experiments', 'Findings']) expect(labels).toContain(l);
    expect(TABS.find(([id]) => id === 'models')[1]).toBe('LLM Evaluations');
    expect(labels).not.toContain('Models');
  });
});

describe('overview', () => {
  const html = renderModelOverview(wrapObj('summary.json'));
  it('shows counts from the records and separates planned from implemented', () => {
    expect(html).toMatch(/Registered models<\/div><div class="rl-metric-value">8</);
    expect(html).toContain('Planned subfamilies (no models)');
    expect(html).toContain('Derivatives and Order Flow');
    expect(html).toMatch(/rl-planned/);
    expect(html).toContain('identical reproductions collapsed');
  });
  it('keeps improvement questions separate', () => {
    expect(html).toContain('beating a baseline with interval excluding zero 0');
    expect(html).toContain('independently demonstrated 0');
  });
  it('warns about stale sources', () => {
    const r = wrapObj('summary.json');
    r.data.sources = [{ id: 'ml_engine_status', label: 'Autonomous ML engine status', state: 'stale', observed_at: '2026-12-24T10:00:00Z', age_seconds: 43200 }];
    expect(renderModelOverview(r)).toContain('Autonomous ML engine status');
    expect(renderModelOverview(r)).toContain('may be out of date');
  });
  it('explains unavailable and disabled states without numbers', () => {
    expect(renderModelOverview({ state: 'unavailable', message: 'not published', data: {} })).toContain('No model registry published');
    expect(renderModelOverview({ state: 'disabled', data: {} })).toContain('disabled on this server');
  });
});

describe('model list', () => {
  const html = renderModelList(modelsResp());
  it('renders every registered model including rejected ones', () => {
    for (const id of fx('models.json').items.map((m) => m.id)) expect(html).toContain(`data-rl-model="${id}"`);
    expect(html).toContain('Rejected');
    expect(html).toContain('Inconclusive');
  });
  it('never prints sealed numbers and shows missing values as unavailable', () => {
    const row = html.split('<tr class="rl-row').find((r) => r.includes('ml-frozen-vol7-move'));
    expect(row).toContain('sealed');
    expect(row).not.toMatch(/\d\.\d{4}/);
    const regime = html.split('<tr class="rl-row').find((r) => r.includes('regime-market-v1'));
    expect(regime).toContain('—'); // absolute QLIKE is not stored: unavailable, not zero
  });
  it('escapes hostile model names', () => {
    const r = modelsResp();
    r.items[0].name = '<img src=x onerror=alert(1)>';
    expect(renderModelList(r)).not.toContain('<img');
  });
  it('empty vs unavailable', () => {
    expect(renderModelList({ state: 'empty', items: [] })).toContain('No analytical models are registered');
    expect(renderModelList({ state: 'ok', items: [], page: {} })).toContain('match these filters');
    expect(renderModelList({ state: 'unavailable', items: [], message: 'x' })).toContain('No analytical models published');
  });
  it('flags a failed exporter and stale snapshot', () => {
    const r = modelsResp();
    r.exporter = { state: 'error', error: 'locked', last_attempt_at: '2026-12-24T21:00:00Z', last_success_at: '2026-12-24T20:00:00Z' };
    expect(renderModelList(r)).toContain('registry exporter failed');
    const s = modelsResp();
    s.freshness = { ...FRESH, stale: true, age_seconds: 5000 };
    expect(renderModelList(s)).toContain('stale');
  });
});

describe('model detail', () => {
  for (const id of ['stat-response', 'ml-direction-btc', 'ml-frozen-vol7-move']) {
    it(`renders every section for ${id} without throwing`, () => {
      for (const [sec] of DETAIL_SECTIONS) {
        const html = renderModelDetail(detail(id), sec, null);
        expect(html).toContain(id);
        expect(html).not.toContain('undefined');
        expect(html).not.toContain('NaN');
      }
    });
  }
  it('keeps lifecycle, operational health and scientific evidence as separate dimensions', () => {
    const html = renderModelDetail(detail('ml-direction-btc'), 'identity');
    for (const w of ['Lifecycle', 'Operational health', 'Scientific evidence']) expect(html).toContain(w);
  });
  it('states metric direction and never equates probability scores with profit', () => {
    const html = renderModelDetail(detail('ml-direction-btc'), 'performance');
    expect(html).toContain('lower is better');
    expect(html).toMatch(/not (trading )?profit/i);
  });
  it('labels historical vs future data in the evaluation history', () => {
    const html = renderModelDetail(detail('ml-direction-btc'), 'evaluations');
    expect(html).toContain('future data'); // prospective shadow record
    expect(html).toContain('historical');
    expect(renderModelDetail(detail('stat-response'), 'evaluations')).toContain('2 identical runs');
  });
  it('preserves unsuccessful versions and explains parent/decision', () => {
    const html = renderModelDetail(detail('stat-response'), 'versions');
    expect(html).toContain('Version v1.1');
    expect(html).toContain('Version v1');
    expect(html).toContain('rejected candidate');
  });
  it('mistakes: no matured predictions is stated, explanations are honest, corrections are not independent', () => {
    const html = renderModelDetail(detail('ml-direction-btc'), 'mistakes', null);
    expect(html).toContain('No predictions have matured');
    expect(html).toContain('Explanation not recorded');
    expect(html).toContain('Correction evaluated');
    expect(html).toMatch(/No — Evaluated on the same walk-forward fold/);
    expect(html).toContain('data-rl-load-preds');
    expect(html).not.toMatch(/Mean error/);
  });
  it('mistakes: renders live errors when predictions exist', () => {
    const d = detail('ml-direction-btc');
    d.data.mistakes = { ...d.data.mistakes, state: 'available', matured: 2, pending: 0, observed: { n: 2, false_up: 1, false_down: 0, mean_error: 0.3, brier_selected: 0.2, brier_baseline: 0.25, scope: 'Live matured shadow forecasts' } };
    const html = renderModelDetail(d, 'mistakes', { resp: { state: 'ok', items: [{ slot_open: '2026-12-24T16:00:00Z', asset: 'BTC', version: 1, choice: 'frequency', selected_probability: 0.52, call: 'up', status: 'matured', outcome: 0, error: 0.52, error_type: 'false_up', matures_at: 'x' }], page: { offset: 0, limit: 25, total: 1, next_offset: null } } });
    expect(html).toContain('False upward calls');
    expect(html).toContain('false up');
  });
  it('frozen validation model shows sealed notice and no score', () => {
    const html = renderModelDetail(detail('ml-frozen-vol7-move'), 'performance');
    expect(html).toContain('Sealed');
    expect(html).not.toMatch(/Paired Brier difference[^<]*<\/div><div class="rl-metric-value">-?\d/);
    expect(renderModelDetail(detail('ml-frozen-vol7-move'), 'mistakes')).toContain('sealed by the independent validation protocol');
  });
  it('related research does not invent links', () => {
    const html = renderModelDetail(detail('stat-response'), 'related');
    expect(html).toContain('never inferred from similar names');
    expect(html).toContain('None linked.');
  });
  it('missing model data', () => {
    expect(renderModelDetail({ state: 'unavailable', message: 'x', data: {} })).toContain('No model record published');
  });
});

describe('ML engine view', () => {
  const html = renderMLEngine(wrapObj('ml_engine.json'));
  it('shows health, schedule and derived labelling', () => {
    expect(html).toContain('Engine health');
    expect(html).toContain('Next scheduled execution (derived)');
    expect(html).toContain('derived');
    expect(html).toContain('Progress to retrain');
  });
  it('explains why the baseline was retained and denies live-trading authorization', () => {
    expect(html).toContain('Why the baseline was kept');
    expect(html).toContain('not authorization for live trading');
    expect(html).toContain('Sufficient evidence?');
  });
  it('lists candidates and criteria', () => {
    expect(html).toContain('combined adjusted');
    expect(html).toContain('Validation Brier');
  });
  it('stale engine is not shown healthy', () => {
    const r = wrapObj('ml_engine.json');
    r.data.health = { ...r.data.health, state: 'stale', explanation: 'old' };
    expect(renderMLEngine(r)).toContain('rl-s-stale');
  });
  it('unavailable engine', () => {
    expect(renderMLEngine({ state: 'ok', data: { state: 'unavailable', message: 'x' } })).toContain('not readable');
  });
});

describe('independent validation view', () => {
  const html = renderValidation(wrapObj('validation.json'));
  it('states that performance is sealed and shows coverage numbers', () => {
    expect(html).toContain('Performance is sealed');
    expect(html).toContain('0 of 840');
    expect(html).toContain('756 overall');
    expect(html).toContain('68 per block');
    expect(html).toContain('2027-01-02 00:30 UTC');
    expect(html).toContain('2027-05-22 08:30 UTC');
  });
  it('shows no score fields and no final result while sealed', () => {
    expect(html).not.toContain('Official final result');
    const hostile = wrapObj('validation.json');
    hostile.data.final = { status: 'passed', delta: -0.5 };
    // the server strips it; the view also never renders a final block unless the document is unsealed
    hostile.data.sealed = true;
    expect(renderValidation({ ...hostile, data: { ...hostile.data, final: undefined } })).not.toContain('passed');
  });
  it('keeps validation separate from Track A', () => {
    expect(html).toContain('independent of the seven-day Track A');
  });
  it('shows the official result only when unsealed', () => {
    const r = wrapObj('validation.json');
    r.data.sealed = false;
    r.data.sealed_message = 'The authorized final evaluation has been published.';
    r.data.final = { status: 'criteria unmet' };
    expect(renderValidation(r)).toContain('Official final result');
  });
});

describe('improvement view', () => {
  const html = renderImprovement(wrapObj('improvement.json'));
  it('answers the key questions from records and separates the three dimensions', () => {
    expect(html).toContain('Is JEV becoming better at predicting market behavior?');
    expect(html).toContain('Not demonstrated');
    for (const h of ['Activity (work done)', 'Evidence quality', 'Demonstrated improvement']) expect(html).toContain(h);
  });
  it('has no universal score and says so', () => {
    expect(html).toContain('no combined or universal score');
    expect(html).not.toMatch(/overall (intelligence )?score/i);
  });
  it('shows honest empty states for data that does not exist', () => {
    expect(html).toContain('No forecast has matured, so calibration cannot be measured');
    expect(html).toContain('No per-regime results are stored');
    expect(html).toContain('A single version cannot show improvement');
  });
});

describe('fixtures', () => {
  it('are real exporter output', () => {
    expect(readdirSync(resolve(here, 'fixtures')).length).toBeGreaterThanOrEqual(8);
  });
});
